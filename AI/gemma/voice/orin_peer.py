"""Orin peer. Only capture on explicit listen, after the playback cue."""

import io
import json
import os
import select
import subprocess as sp
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np


def send(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def mic():
    for path in Path("/proc/asound").glob("card*/stream0"):
        info = path.read_text()
        if (
            os.getenv("MOBI_MIC_NAME", "USB PnP Sound Device") in info
            and "Capture:" in info
        ):
            return "plughw:" + path.parent.name[4:] + ",0"


def encode_pcm(audio):
    import base64

    return base64.b64encode(audio).decode("ascii")


os.environ["HF_HUB_OFFLINE"] = "1"
clock = time.monotonic
sink = os.getenv("MOBI_SINK", "").strip()


def output():
    sinks = sp.check_output(["pactl", "list", "short", "sinks"], text=True)
    return next(
        (
            row[1]
            for row in map(str.split, sinks.splitlines())
            if len(row) > 1 and row[1] == sink
        ),
        None,
    )


def keep_awake():
    from threading import Thread

    dev = output()
    if not dev:
        raise RuntimeError("WILLEN unavailable")
    proc = sp.Popen(
        [
            "pacat",
            "--playback",
            "--device=" + dev,
            "--client-name=MobiLink",
            "--stream-name=MobiSilence",
            "--format=s16le",
            "--channels=1",
            "--rate=8000",
            "--raw",
            "--volume=0",
        ],
        stdin=sp.PIPE,
        bufsize=0,
    )

    def pump():
        try:
            while proc.poll() is None:
                proc.stdin.write(bytes(3200))
        except BrokenPipeError:
            pass
        finally:
            proc.stdin.close()

    Thread(target=pump, daemon=True).start()
    time.sleep(1.5)
    if proc.poll() is not None:
        raise RuntimeError("Bluetooth link failed")
    return proc


def release(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        proc.wait(timeout=4)


def synth(text, tempo=1.12, *, warm=False, is_cue=False):
    body = dict(
        voice_id=os.environ["MOBI_TYPECAST_VOICE"],
        model="ssfm-v30",
        language="kor",
        text=text,
        prompt=dict(
            emotion_type="preset", emotion_preset="normal", emotion_intensity=1
        ),
        output=dict(audio_tempo=tempo, audio_format="wav"),
    )
    req = urllib.request.Request(
        "https://api.typecast.ai/v1/text-to-speech",
        data=json.dumps(body).encode(),
        headers={"X-API-KEY": key, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=8) as r:
        data = r.read()
    with tempfile.NamedTemporaryFile(dir=".", suffix=".wav") as f:
        sp.run(
            [
                "sox",
                "-t",
                "wav",
                "-",
                "-r",
                "48000",
                "-c",
                "1",
                "-b",
                "16",
                f.name,
                "pad",
                "0.18" if warm else "1.1",
                "0.06" if is_cue else "0.6",
            ],
            input=data,
            check=True,
            timeout=8,
        )
        with wave.open(f.name) as w:
            minimum = 1.16 if is_cue else 0.78 if warm else 1.7
            if not minimum < w.getnframes() / w.getframerate() < 180:
                raise RuntimeError("Invalid synthesized audio duration")
        return f.read()


def playback_args(device):
    # Avoid restoring the silent keep-alive stream's application volume.
    return [
        "--client-name=MobiVoiceCheck",
        "--stream-name=MobiVoiceCheck",
        "--device=" + device,
        "--volume=65536",
    ]


def play(data, expires=None):
    device = output()
    if not device:
        raise RuntimeError("WILLEN unavailable")
    with tempfile.NamedTemporaryFile(dir=".", suffix=".wav") as f:
        f.write(data)
        f.flush()
        with wave.open(f.name) as w:
            duration = w.getnframes() / w.getframerate()
        t = clock()
        if expires is not None and t + 1.1 >= expires:
            return dict(expired=True)
        p = sp.run(["paplay", *playback_args(device), f.name], timeout=duration + 8)
        return dict(
            exit=p.returncode,
            play_s=clock() - t,
            duration=duration,
            voice_end_to_play_request_s=t - last if last else None,
        )


def tighten(samples, lead, final):
    # 48 kHz mono, 10 ms frames. Keep quiet consonants and all non-silent samples.
    a = np.frombuffer(samples, dtype="<i2")
    frames = a[: len(a) // 480 * 480].reshape(-1, 480)
    active = np.flatnonzero(np.max(np.abs(frames.astype(np.int32)), axis=1) > 32)
    if not len(active):
        raise ValueError("silent speech")
    left = 0 if lead else max(0, (active[0] - 5) * 480)
    right = len(a) if final else min(len(a), (active[-1] + 7) * 480)
    pieces = []
    for i in np.flatnonzero(np.diff(active) > 19):
        pieces.append(a[left : (active[i] + 9) * 480])
        left = (active[i + 1] - 8) * 480
    pieces.append(a[left:right])
    return np.concatenate(pieces).tobytes()


def pcm_part(text, lead):
    start = clock()
    with wave.open(
        io.BytesIO(synth(text, warm=link is not None and link.poll() is None))
    ) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (48000, 1, 2):
            raise RuntimeError("Expected 48 kHz mono 16-bit PCM")
        samples = w.readframes(w.getnframes())
    # Keep Bluetooth wake-up padding only at the start, drain padding only at the end.
    return tighten(samples, lead, not lead), clock() - start


def play_pair(head):
    samples, seconds = pcm_part(head, True)
    dev = output()
    if not dev:
        raise RuntimeError("speaker offline")
    start = clock()
    player = sp.Popen(
        [
            "pacat",
            "--playback",
            "--raw",
            *playback_args(dev),
            "--rate=48000",
            "--channels=1",
            "--format=s16le",
        ],
        stdin=sp.PIPE,
    )
    return (
        player,
        pool.submit(player.stdin.write, samples),
        dict(
            first_synthesis_s=seconds,
            voice_end_to_play_request_s=start - last if last else None,
            started=start,
            duration_first=len(samples) / 96000,
        ),
    )


def complete(pair, text):
    player, write, log = pair
    try:
        if text:
            samples, log["tail_synthesis_s"] = pcm_part(text, False)
            log["tail_ready_margin_s"] = (
                log["started"] + log["duration_first"] - clock()
            )
            write.result(timeout=45)
            player.stdin.write(samples)
            log["duration_second"] = len(samples) / 96000
        else:
            write.result(timeout=45)
    finally:
        player.stdin.close()
        log["exit"] = player.wait(timeout=30)
        log["play_s"] = clock() - log["started"]
    return log


def capture():
    dev = mic()
    if not dev:
        raise RuntimeError("mic absent")
    p = sp.Popen(
        [
            "arecord",
            "-q",
            "-D",
            dev,
            "-f",
            "S16_LE",
            "-r",
            "16000",
            "-c",
            "1",
            "-t",
            "raw",
        ],
        stdout=sp.PIPE,
    )
    frames = []
    end = None
    try:
        for i in range(300):
            if select.select([sys.stdin], [], [], 0)[0]:
                raise SystemExit(0)  # PC disconnected during capture
            b = p.stdout.read(1600)
            if len(b) != 1600:
                raise RuntimeError("capture stopped")
            a = np.frombuffer(b, dtype="<i2").astype("float32") / 32768
            frames.append(a)
            if np.mean(a * a) > 0.000035:
                end = clock()
            # Keep pre-roll for initial consonants, avoid transporting long idle audio.
            if end is None and len(frames) > 12:
                frames.pop(0)
            if end and clock() - end > 0.50:
                break
    finally:
        if p.poll() is None:
            p.terminate()
        p.wait(timeout=3)
    return encode_pcm(
        (np.concatenate(frames) * 32768).astype("<i2")
    ) if end else "", end


if __name__ == "__main__":
    if not sink or not mic() or not output():
        raise SystemExit("Check MOBI_MIC_NAME and MOBI_SINK")
    if "--check" in sys.argv:
        print("Audio devices found")
        sys.exit(0)
    key = os.environ["TYPECAST_API_KEY"]
    last = None
    cue = synth("준비됐어요. 지금 말씀하세요.", is_cue=True)
    pcm = sp.run(
        ["sox", "-t", "wav", "-", "-r", "16000", "-c", "1", "-t", "s16", "-"],
        input=cue,
        stdout=sp.PIPE,
        check=True,
        timeout=8,
    ).stdout
    send(ready=True, pcm=encode_pcm(pcm))
    pool = ThreadPoolExecutor(max_workers=1)
    pair = None
    link = None
    for line in sys.stdin:
        req = json.loads(line)
        try:
            if req["op"] == "lead" and pair is None:
                pair = play_pair(req["text"])
                send(**pair[2])
            elif req["op"] == "tail" and pair is not None:
                current, pair = pair, None
                send(**complete(current, req["text"]))
                last = None
            elif req["op"] == "idle":
                release(link)
                link = None
                send(idle=True)
            elif req["op"] == "listen":
                if link is None or link.poll() is not None:
                    link = keep_awake()
                last = None
                if req.get("cue", True) and play(cue)["exit"]:
                    raise RuntimeError("cue failed")
                pcm, last = capture()
                send(pcm=pcm, stt_after_voice_s=clock() - last if last else None)
            elif req["op"] == "say":
                t = clock()
                data = synth(req["text"], warm=link is not None and link.poll() is None)
                elapsed = clock() - t
                send(
                    synthesis_s=elapsed,
                    **play(
                        data,
                        t + req["remaining"]
                        if req.get("remaining") is not None
                        else None,
                    ),
                )
                last = None
            else:
                send(error="invalid operation")
        except Exception as e:
            send(error=type(e).__name__ + " " + str(getattr(e, "code", "")))
    if pair:
        complete(pair, "")
    release(link)
    pool.shutdown()
