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

import numpy as np

if __package__:
    from .devices import capture_device
    from .direction import Direction
    from .speaker import playback_device
else:  # The isolated Orin launcher runs this file directly.
    from devices import capture_device
    from direction import Direction
    from speaker import playback_device


def send(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def encode_pcm(audio):
    import base64

    return base64.b64encode(audio).decode("ascii")


os.environ["HF_HUB_OFFLINE"] = "1"
clock = time.monotonic
speaker = None
microphone = None
link = None
last = None


def output():
    # Keep the selected sink pinned; never fall back to the system default.
    return speaker if speaker is not None else playback_device()


def keep_awake():
    from threading import Thread

    dev = output()
    if not dev.bluetooth:
        return None
    proc = sp.Popen(
        [
            "pacat",
            "--playback",
            "--device=" + dev.name,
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

    try:
        Thread(target=pump, daemon=True).start()
        time.sleep(1.5)
    except BaseException:
        release(proc)
        raise
    if proc.poll() is not None:
        raise RuntimeError("Bluetooth link failed")
    return proc


def release(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=4)
        except sp.TimeoutExpired:
            proc.kill()
            proc.wait()


def synth(text, tempo=1.12, *, warm=False, is_cue=False):
    bluetooth = speaker is None or speaker.bluetooth
    lead_pad = (0.18 if warm else 1.1) if bluetooth else 0.05
    tail_pad = 0.06 if is_cue else 0.6 if bluetooth else 0.08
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
                str(lead_pad),
                str(tail_pad),
            ],
            input=data,
            check=True,
            timeout=8,
        )
        with wave.open(f.name) as w:
            minimum = lead_pad + tail_pad
            if not minimum < w.getnframes() / w.getframerate() < 180:
                raise RuntimeError("Invalid synthesized audio duration")
        return f.read()


def playback_args(device):
    # Avoid restoring the silent keep-alive stream's application volume.
    return [
        "--client-name=MobiVoiceCheck",
        "--stream-name=MobiVoiceCheck",
        "--device=" + device.name,
        "--volume=" + str(device.volume),
    ]


def speaker_pcm(samples, device):
    if device.bluetooth:
        return 1, samples
    # XVF3800 takes its AEC reference from the left playback channel.
    # Send mono speech to both L/R rather than relying on a host remixer.
    mono = np.frombuffer(samples, dtype="<i2")
    return 2, np.repeat(mono[:, None], 2, axis=1).tobytes()


def playback_wav(data, device):
    if device.bluetooth:
        return data
    with wave.open(io.BytesIO(data)) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (48000, 1, 2):
            raise RuntimeError("Expected 48 kHz mono 16-bit PCM")
        channels, samples = speaker_pcm(w.readframes(w.getnframes()), device)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setparams((channels, 2, 48000, 0, "NONE", "not compressed"))
        w.writeframes(samples)
    return buf.getvalue()


def play(data, expires=None):
    device = output()
    data = playback_wav(data, device)
    with tempfile.NamedTemporaryFile(dir=".", suffix=".wav") as f:
        f.write(data)
        f.flush()
        with wave.open(f.name) as w:
            duration = w.getnframes() / w.getframerate()
        t = clock()
        if expires is not None and t + (1.1 if device.bluetooth else 0.05) >= expires:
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


def write_part(stream, samples):
    # Keep the final buffered bytes inside the same timeout as the write.
    stream.write(samples)
    stream.flush()


def play_pair(head):
    samples, seconds = pcm_part(head, True)
    dev = output()
    duration = len(samples) / 96000
    channels, samples = speaker_pcm(samples, dev)
    start = clock()
    player = sp.Popen(
        [
            "pacat",
            "--playback",
            "--raw",
            *playback_args(dev),
            "--rate=48000",
            "--channels=" + str(channels),
            "--channel-map=" + ("mono" if channels == 1 else "front-left,front-right"),
            "--format=s16le",
        ],
        stdin=sp.PIPE,
    )
    try:
        write = pool.submit(write_part, player.stdin, samples)
    except BaseException:
        release(player)
        raise
    return (
        player,
        write,
        dict(
            first_synthesis_s=seconds,
            voice_end_to_play_request_s=start - last if last else None,
            started=start,
            duration_first=duration,
        ),
        dev,
    )


def complete(pair, text):
    player, write, log, dev = pair
    failed = False
    try:
        if text:
            samples, log["tail_synthesis_s"] = pcm_part(text, False)
            log["duration_second"] = len(samples) / 96000
            _, samples = speaker_pcm(samples, dev)
            log["tail_ready_margin_s"] = (
                log["started"] + log["duration_first"] - clock()
            )
            write.result(timeout=45)
            pool.submit(write_part, player.stdin, samples).result(timeout=45)
        else:
            write.result(timeout=45)
    except BaseException:
        failed = True
        # Unblock a pending pipe write before closing its buffered stream.
        release(player)
        raise
    finally:
        # A disconnected sink can fail both the write and the buffered close.
        # Reap the player and preserve the first playback/cleanup failure.
        close_error = None
        try:
            player.stdin.close()
        except OSError as exc:
            close_error = exc
        try:
            log["exit"] = player.wait(timeout=30)
        except BaseException:
            release(player)
            if not failed and close_error is None:
                raise
        finally:
            log["play_s"] = clock() - log["started"]
        if not failed and close_error is not None:
            raise close_error
    return log


def pcm_for_stt(samples, rate):
    if rate == 16000:
        return samples
    # Convert the samples, not just their rate label. SoX is already required.
    return sp.run(
        [
            "sox", "-t", "raw", "-r", str(rate), "-c", "1",
            "-e", "signed-integer", "-b", "16", "-L", "-",
            "-t", "raw", "-r", "16000", "-c", "1",
            "-e", "signed-integer", "-b", "16", "-L", "-",
        ],
        input=samples, stdout=sp.PIPE, check=True, timeout=8,
    ).stdout


def capture(direction=None):
    dev = capture_device()
    if microphone is not None and dev != microphone:
        raise RuntimeError("Microphone changed; restart the audio device check")
    reader = Direction(dev) if direction is not None else None
    p = sp.Popen(
        [
            "arecord",
            "-q",
            "-D",
            dev.alsa,
            "-f",
            "S16_LE",
            "-r",
            str(dev.rate),
            "-c",
            str(dev.channels),
            "-t",
            "raw",
        ],
        stdout=sp.PIPE,
        bufsize=0,
    )
    frames = []
    end = None
    chunk_bytes = dev.rate // 20 * dev.channels * 2  # 50 ms of native USB PCM
    try:
        for i in range(300):
            # A stalled or unplugged recorder must not block SSH shutdown.
            b = bytearray()
            deadline = time.monotonic() + 3
            while len(b) < chunk_bytes:
                ready, _, _ = select.select(
                    [sys.stdin, p.stdout], [], [], max(0, deadline - time.monotonic())
                )
                if sys.stdin in ready:
                    raise SystemExit(0)
                if not ready:
                    raise TimeoutError("capture stalled")
                part = p.stdout.read(chunk_bytes - len(b))
                if not part:
                    raise RuntimeError("capture stopped")
                b.extend(part)
            # Keep the selected processed channel; never average in raw mics.
            a = np.frombuffer(b, dtype="<i2").reshape(-1, dev.channels)[:, dev.channel]
            a = a.astype("float32") / 32768
            frames.append(a)
            if np.mean(a * a) > 0.000035:
                end = clock()
                if reader is not None and i % 2 == 0:
                    reader.sample()
            # Keep pre-roll for initial consonants, avoid transporting long idle audio.
            if end is None and len(frames) > 12:
                frames.pop(0)
            if end and clock() - end > 0.50:
                break
    finally:
        try:
            release(p)
            p.stdout.close()
        finally:
            if reader is not None:
                reader.close()
    if reader is not None and end:
        direction.update(reader.result())
    samples = (np.concatenate(frames) * 32768).astype("<i2").tobytes() if end else b""
    return encode_pcm(pcm_for_stt(samples, dev.rate)) if end else "", end


if __name__ == "__main__":
    try:
        microphone = capture_device()
        speaker = playback_device()
    except (RuntimeError, ValueError, OSError, sp.SubprocessError) as e:
        raise SystemExit("Audio device check failed: " + str(e)) from None
    if "--check" in sys.argv:
        print(json.dumps(dict(mic=microphone.describe(), speaker=speaker.describe())))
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
    # The original PC launcher also consumes device details and this timing key.
    # STT runs on the PC, so there is no Orin warm-up measurement.
    send(ready=True, pcm=encode_pcm(pcm), mic=microphone.describe(),
         speaker=speaker.describe(), warm_stt_s=None)
    pool = ThreadPoolExecutor(max_workers=1)
    pair = None
    link = None
    try:
        for line in sys.stdin:
            try:
                req = json.loads(line)
                if pair is not None and req["op"] != "tail":
                    send(error="split playback pending; send tail before another operation")
                    continue
                if req["op"] == "lead" and pair is None:
                    pair = play_pair(req["text"])
                    send(**pair[2])
                elif req["op"] == "tail" and pair is not None:
                    text = req["text"]
                    current, pair = pair, None
                    send(**complete(current, text))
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
                    direction = {}
                    pcm, last = capture(direction)
                    send(pcm=pcm, stt_after_voice_s=clock() - last if last else None,
                         **({"direction": direction} if direction else {}))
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
    finally:
        try:
            if pair:
                complete(pair, "")
        finally:
            try:
                release(link)
            finally:
                pool.shutdown()
