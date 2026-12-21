"""Local Q4 server. Verify weights and adapter before inference."""

import base64
import hashlib
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def session():
    global server, port
    base = Path(os.environ["MOBI_WEIGHTS"])
    for name, digest in json.loads(
        (ROOT / "configs/weights.json").read_text("utf8")
    ).items():
        with (base / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError("Wrong weight: " + name)
    exe = os.environ.get("MOBI_SERVER") or shutil.which("llama-server")
    if not exe:
        raise RuntimeError("Set MOBI_SERVER")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    p = base / "Q.gguf"
    cmd = [
        exe,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-m",
        str(base / "gemma-4-E4B-it-Q4_K_M.gguf"),
        "--mmproj",
        str(base / "mmproj-F16.gguf"),
        "--lora",
        str(p),
        "-ngl",
        "43",
        "--no-mmproj-offload",
        "-np",
        "1",
        "-c",
        "2048",
        "-b",
        "256",
        "-ub",
        "128",
        "--image-max-tokens",
        "140",
        "--threads",
        "4",
        "--cache-ram",
        "0",
        "--fit",
        "off",
    ]
    server = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(150):
            if server.poll() is not None:
                raise RuntimeError("llama-server exited: " + str(server.returncode))
            try:
                if http("/health")["status"] == "ok":
                    break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise TimeoutError("llama-server")
        active = http("/lora-adapters")
        if (
            len(active) != 1
            or active[0]["scale"] != 1
            or Path(active[0]["path"]).resolve() != p.resolve()
        ):
            raise RuntimeError("Adapter not active")
        infer.port = port
        print("Q4 + Q LoRA ready")
        yield infer
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=15)


def http(path, obj=None):
    req = urllib.request.Request(
        "http://127.0.0.1:" + str(port) + path,
        None if obj is None else json.dumps(obj).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        req, timeout=360
    ) as r:
        return json.load(r)


timer = time.perf_counter


def infer(q, files=(), grammar=None, limit=96, reuse=False, detail=None, history=()):
    t = timer()
    parts = []
    for j, f in enumerate(files):
        if len(files) > 1:
            parts.append(dict(type="text", text=f"[{j + 1}/{len(files)}]"))
        parts.append(
            dict(
                type="image_url",
                image_url=dict(
                    url="data:image/"
                    + ("jpeg" if Path(f).suffix.lower() in (".jpg", ".jpeg") else "png")
                    + ";base64,"
                    + base64.b64encode(Path(f).read_bytes()).decode()
                ),
            )
        )
    messages = [*history, dict(role="user", content=parts)]
    if getattr(infer, "system", None) and not files and not reuse and not grammar:
        messages.insert(0, dict(role="system", content=infer.system))
    if reuse:
        if reuse.get("text") != "Y":
            raise RuntimeError("Image reuse requires a confirmed person")
        parts.append(dict(type="text", text=reuse["prompt"]))
        if detail:
            parts.append(
                dict(
                    type="image_url",
                    image_url=dict(
                        url="data:image/png;base64," + base64.b64encode(detail).decode()
                    ),
                )
            )
        messages.extend(
            [
                dict(role="assistant", content=reuse["text"]),
                dict(role="user", content=q),
            ]
        )
    else:
        parts.append(dict(type="text", text=q))
    opts = dict(
        temperature=0,
        max_tokens=limit,
        cache_prompt=bool(reuse),
        chat_template_kwargs=dict(enable_thinking=False),
    )
    if grammar:
        opts["grammar"] = grammar
    start = timer()
    z = http("/v1/chat/completions", dict(**opts, messages=messages))
    return dict(
        text=z["choices"][0]["message"]["content"].strip(),
        s=timer() - start,
        prep=start - t,
        prompt=q,
        opts=opts,
        raw=z,
    )
