"""PC side of a private saved-image replay. Use the same SSH host as audio."""

import hashlib
import json
import os
import shlex
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

from .audio import close, ssh
from ..vision.observe import observe


@contextmanager
def world_link(command=None):
    directory = os.getenv("MOBI_WORLD_DIR") or "~/mobi/world-input-01/AI"
    if directory.startswith("~/"):
        remote = '"$HOME"/' + shlex.quote(directory[2:])
    elif directory.startswith("/"):
        remote = shlex.quote(directory)
    else:
        raise ValueError("MOBI_WORLD_DIR must start with / or ~/")
    cmd = (command or ssh()) + [
        f'cd {remote} && exec "$HOME/pyvenv/bin/python" -Bu -m gemma.integration.world_input'
    ]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def read():
        line = p.stdout.readline()
        if not line:
            raise RuntimeError("Orin input bridge closed")
        return json.loads(line)

    def rpc(op, **args):
        begin = time.monotonic()
        p.stdin.write(json.dumps(dict(op=op, **args), allow_nan=False).encode() + b"\n")
        p.stdin.flush()
        packet = read()
        packet["roundtrip_ms"] = (time.monotonic() - begin) * 1000
        return packet

    try:
        if not read().get("ready"):
            raise RuntimeError("Orin input bridge unavailable")
        yield rpc
    finally:
        close(p)


def load_scene(rpc, infer, image, target):
    path = Path(image)
    if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        raise ValueError("saved image required")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    start = rpc("start", source=digest, targets=[target])
    if "error" in start:
        return dict(
            start=start,
            accepted=dict(error=start["error"], result=dict(reason="start_failed")),
        )
    meta = start["result"][target]
    begin = time.monotonic()
    calls, facts = observe(
        infer,
        target,
        [str(path)],
        ["어디에 있어?", "무엇을 하고 있어?", "자세가 어때?"],
    )
    seconds = time.monotonic() - begin
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise RuntimeError("saved image changed during inference")
    accepted = rpc("accept", meta=meta, data=facts)
    if "error" in accepted:
        accepted["result"] = dict(reason="accept_failed")
    return dict(
        start=start,
        calls=calls,
        pc_seconds=seconds,
        facts=facts,
        accepted=accepted,
    )


def route(rpc, question, exchange):
    packet = rpc("query", text=question)
    if "error" in packet:
        # Do not let a failed lookup turn into a guessed visual answer.
        packet["result"] = dict(
            status="scene_error", answer="장면을 확인하지 못했어요."
        )
    result = packet["result"]
    if result["status"] == "dialogue":
        return packet
    text = result["answer"]
    options = {}
    if "remaining" in result:
        budget = result["remaining"] - packet["roundtrip_ms"] / 1000
        if budget <= 0:
            packet["playback"] = {"expired": True}
            return packet
        options["remaining"] = budget
    packet["playback"] = exchange(op="say", text=text, **options)
    if packet["playback"].get("exit", 0) != 0:
        raise RuntimeError("Orin playback failed")
    return packet
