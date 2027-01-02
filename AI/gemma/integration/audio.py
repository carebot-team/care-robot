"""Use a trusted OpenSSH alias. No recording or shell command supplied by the model."""

import json
import os
import re
import subprocess as sp
import sys
from contextlib import ExitStack, contextmanager


def ssh():
    alias = os.environ["MOBI_SSH"]
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", alias):
        raise ValueError("Use a configured SSH alias")
    return [
        "ssh",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "UpdateHostKeys=no",
        "-o",
        "ConnectTimeout=7",
        alias,
    ]


def peer_command(mode):
    if os.environ.get("MOBI_AUDIO") == "pc":  # PC 마이크·스피커로 시험 (Orin 불필요)
        return [sys.executable, "-X", "utf8", "-Bu", "-m", "gemma.voice.pc_peer", mode]
    launcher = {
        "trial": "~/mobi-gemma-trial/orin.sh",
        "mobi": "~/mobi/mobi",
    }.get(os.environ.get("MOBI_ORIN_LAYOUT", "trial"))
    if not launcher or mode not in ("check", "voice"):
        raise ValueError("Invalid Orin launcher or mode")
    return ssh() + [f"{launcher} {mode}"]


def check():
    try:
        sp.run(
            peer_command("check"),
            check=True,
            timeout=25,
            stdin=sp.DEVNULL,
        )
    except sp.CalledProcessError as e:
        # 1은 pc_peer가 원인을 이미 안내하고 끝난 경우다. 비정상 종료 코드는 그대로 드러낸다
        if os.environ.get("MOBI_AUDIO") != "pc" or e.returncode != 1:
            raise
        raise SystemExit(1) from None


def close(process):
    try:
        process.stdin.close()
    except BrokenPipeError:
        pass
    try:
        process.wait(timeout=15)
    except sp.TimeoutExpired:
        process.terminate()
        process.wait(timeout=5)


@contextmanager
def connect():
    with ExitStack() as stack:

        def start(cmd):
            p = sp.Popen(cmd, stdin=sp.PIPE, stdout=sp.PIPE)
            stack.callback(close, p)
            return p

        worker = start([sys.executable, "-Bu", "-m", "gemma.voice.stt"])
        peer = start(peer_command("voice"))

        def exchange(**req):
            if req:
                peer.stdin.write(json.dumps(req).encode() + b"\n")
                peer.stdin.flush()
            response = json.loads(peer.stdout.readline())
            if "error" in response:
                raise RuntimeError(response["error"])
            if "pcm" in response:
                pcm = response.pop("pcm")
                if pcm:
                    worker.stdin.write(pcm.encode("ascii") + b"\n")
                    worker.stdin.flush()
                    response.update(json.loads(worker.stdout.readline()))
                else:
                    response["text"] = ""
            return response

        ready = exchange()
        if not ready.get("ready") and not (ready.get("mic") and ready.get("speaker")):
            raise RuntimeError("Orin audio unavailable")
        yield exchange
