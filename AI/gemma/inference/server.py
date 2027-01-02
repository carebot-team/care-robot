"""Local Q4 server. Verify weights and adapter before inference."""

import base64
import hashlib
from http.client import HTTPException  # http()가 모듈 이름을 가려서 이름으로 가져옴
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gemma-4-E4B-it-Q4_K_M.gguf"
MMPROJ = "mmproj-F16.gguf"
VISION_SPARE_MB = 1024   # 가중치 말고도 대화 기억과 계산에 쓸 GPU 메모리


def weights():
    """Return the weight folder after checking every file against configs/weights.json."""
    base = Path(os.environ["MOBI_WEIGHTS"])
    for name, digest in json.loads(
        (ROOT / "configs/weights.json").read_text("utf8")
    ).items():
        with (base / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError("Wrong weight: " + name)
    return base


def adapter_ok(active, p):
    """Exactly one LoRA, the Q adapter, at scale 1."""
    return (
        len(active) == 1
        and active[0]["scale"] == 1
        and Path(active[0]["path"]).resolve() == p.resolve()
    )


def probe(at):
    """State of 127.0.0.1:at: free, loading, gemma (this model and adapter) or other.

    Weights are not hashed here; session() hashes them before it starts a server.
    """
    with socket.socket() as sock:
        sock.settimeout(1)
        if sock.connect_ex(("127.0.0.1", at)):
            return "free"
    base = Path(os.environ["MOBI_WEIGHTS"])
    try:
        if http("/health", at=at, timeout=3).get("status") != "ok":
            return "other"
    except urllib.error.HTTPError as e:
        return "loading" if e.code == 503 else "other"
    # HTTP가 아닌 프로그램(BadStatusLine 등)이나 JSON이 객체가 아닌 응답도 "다른 서버"로 본다
    except (OSError, ValueError, HTTPException, AttributeError):
        return "other"
    try:
        props = http("/props", at=at, timeout=3)
        models = http("/v1/models", at=at, timeout=3).get("data", [])
        names = [props.get("model_path"), *(m.get("id") for m in models)]
        if not any(n and Path(n).name == MODEL for n in names):
            return "other"
        if not adapter_ok(http("/lora-adapters", at=at, timeout=3), base / "Q.gguf"):
            return "other"
    except (OSError, ValueError, KeyError, TypeError, AttributeError, HTTPException):
        return "other"
    return "gemma"


def vision_on_gpu(base):
    """사진 인코더도 GPU에 올릴지 정한다. CPU에서 돌리면 장면 판단마다 사진을 읽느라 느리다.

    남은 GPU 메모리가 가중치 전체 + VISION_SPARE_MB보다 적으면 CPU에 둔다. 모자란 채로 올리면 Windows가
    느린 공유 메모리를 써서 오히려 더 느려질 수 있다. MOBI_VISION=gpu 또는 cpu로 직접 정할 수 있다.
    """
    choice = os.environ.get("MOBI_VISION", "auto").lower()
    if choice not in ("auto", "gpu", "cpu"):
        raise ValueError("MOBI_VISION must be auto, gpu or cpu")
    if choice != "auto":
        return choice == "gpu"
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout
        free = int(out.split()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return False
    need = sum((base / n).stat().st_size for n in (MODEL, MMPROJ, "Q.gguf")) / 2**20
    return free >= need + VISION_SPARE_MB


def alive():
    return server.poll() is None


@contextmanager
def session(fixed=0):
    """Start llama-server on 127.0.0.1. fixed=0 picks a free temporary port."""
    global server, port
    base = weights()
    exe = os.environ.get("MOBI_SERVER") or shutil.which("llama-server")
    if not exe:
        raise RuntimeError("Set MOBI_SERVER")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", fixed))
        port = sock.getsockname()[1]
    p = base / "Q.gguf"
    cmd = [
        exe,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "-m",
        str(base / MODEL),
        "--mmproj",
        str(base / MMPROJ),
        "--lora",
        str(p),
        "-ngl",
        "43",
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
    vision = vision_on_gpu(base)
    if not vision:
        cmd.append("--no-mmproj-offload")
    print("Image encoder: " + ("GPU" if vision else "CPU"))
    server = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(150):
            if server.poll() is not None:
                raise RuntimeError(
                    "llama-server exited: " + str(server.returncode)
                    + (". GPU memory may be short; retry with MOBI_VISION=cpu" if vision else "")
                )
            try:
                if http("/health")["status"] == "ok":
                    break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise TimeoutError("llama-server")
        if not adapter_ok(http("/lora-adapters"), p):
            raise RuntimeError("Adapter not active")
        infer.port = port
        print("Q4 + Q LoRA ready")
        yield infer
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=15)


def http(path, obj=None, at=None, timeout=360):
    req = urllib.request.Request(
        "http://127.0.0.1:" + str(at or port) + path,
        None if obj is None else json.dumps(obj).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
        req, timeout=timeout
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
