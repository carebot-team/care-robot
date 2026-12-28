"""PC microphone and speaker peer. Same line protocol as orin_peer.py, without the Orin."""

import base64
import io
import json
import os
import subprocess as sp
import sys
import time
import urllib.request
import wave
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import sounddevice as sd

RATE = 16000
BLOCK = RATE // 20  # 50 ms
FLOOR = 0.000035  # orin_peer와 같은 최소 음량 기준
clock = time.monotonic

# 읽을 문장은 명령줄이 아니라 환경 변수(base64)로 넘겨, 따옴표나 명령으로 해석되지 않게 한다
WINDOWS_TTS = "; ".join(
    [
        "$ErrorActionPreference = 'Stop'",
        "Add-Type -AssemblyName System.Speech",
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        "$v = $s.GetInstalledVoices() | Where-Object { $_.Enabled -and $_.VoiceInfo.Culture.Name -eq 'ko-KR' } | Select-Object -First 1",
        "if (-not $v) { exit 3 }",
        "$s.SelectVoice($v.VoiceInfo.Name)",
        "$m = New-Object System.IO.MemoryStream",
        "$s.SetOutputToWaveStream($m)",
        "$s.Speak([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:MOBI_SAY)))",
        "$s.Dispose()",
        "[Console]::Out.Write([Convert]::ToBase64String($m.ToArray()))",
    ]
)


def send(**kw):
    print(json.dumps(kw), flush=True)


def pick(kind, wanted):
    """Device index and name. wanted: None (Windows default), a number or part of the name."""
    if not wanted:
        info = sd.query_devices(kind=kind)
        return info["index"], info["name"]
    devices = [d for d in sd.query_devices() if d[f"max_{kind}_channels"] > 0]
    for d in devices:
        if wanted == str(d["index"]) or (
            not wanted.isdigit() and wanted.casefold() in d["name"].casefold()
        ):
            return d["index"], d["name"]
    names = "\n".join(f"  {d['index']}: {d['name']}" for d in devices)
    raise RuntimeError(f"No {kind} device matches {wanted!r}. Available:\n{names}")


def use_typecast():
    return bool(os.getenv("TYPECAST_API_KEY") and os.getenv("MOBI_TYPECAST_VOICE"))


def typecast(text):
    body = dict(
        voice_id=os.environ["MOBI_TYPECAST_VOICE"],
        model="ssfm-v30",
        language="kor",
        text=text,
        prompt=dict(emotion_type="preset", emotion_preset="normal", emotion_intensity=1),
        output=dict(audio_tempo=1.12, audio_format="wav"),
    )
    req = urllib.request.Request(
        "https://api.typecast.ai/v1/text-to-speech",
        data=json.dumps(body).encode(),
        headers={
            "X-API-KEY": os.environ["TYPECAST_API_KEY"],
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=8) as r:
        return r.read()


def windows_tts(text):
    done = sp.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", WINDOWS_TTS],
        env=dict(os.environ, MOBI_SAY=base64.b64encode(text.encode()).decode()),
        stdin=sp.DEVNULL,
        stdout=sp.PIPE,
        timeout=20,
    )
    if done.returncode == 3:
        raise RuntimeError("Install the Windows Korean voice or set the Typecast key")
    if done.returncode:
        raise RuntimeError(f"Windows voice failed: {done.returncode}")
    return base64.b64decode(done.stdout)


def synth(text):
    """(samples as int16 mono, rate)"""
    data = typecast(text) if use_typecast() else windows_tts(text)
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise RuntimeError("Expected 16-bit PCM")
        a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        a, rate = a.reshape(-1, w.getnchannels())[:, 0], w.getframerate()
    if not len(a):
        raise RuntimeError("Empty synthesized audio")
    return a, rate


def play(audio, device):
    samples, rate = audio
    # with를 나갈 때 stop()이 남은 소리까지 재생하고 돌아온다. 그래서 자기 목소리를 듣지 않는다
    with sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16", device=device) as out:
        out.write(samples.tobytes())


def level(block):
    a = np.frombuffer(block, dtype="<i2").astype("float32") / 32768
    return float(np.mean(a * a))


def microphone(device):
    return sd.RawInputStream(
        samplerate=RATE, blocksize=BLOCK, channels=1, dtype="int16", device=device
    )


def room_level(device):
    """Speech threshold from one second of room noise; a noisy PC mic must still find the end."""
    with microphone(device) as mic:
        levels = [level(bytes(mic.read(BLOCK)[0])) for _ in range(20)]
    return max(FLOOR, 4 * float(np.percentile(levels, 20)))


def capture(device, threshold):
    """Same endpoint rule as orin_peer: 0.5 s of silence after speech, 15 s at most."""
    frames, end = [], None
    with microphone(device) as mic:
        for _ in range(300):
            block = bytes(mic.read(BLOCK)[0])
            frames.append(block)
            if level(block) > threshold:
                end = clock()
            if end is None and len(frames) > 12:
                frames.pop(0)
            if end and clock() - end > 0.50:
                break
    return (base64.b64encode(b"".join(frames)).decode() if end else ""), end


def serve(mic, speaker, threshold):
    cue = synth("준비됐어요. 지금 말씀하세요.")
    a, rate = cue
    warm = np.interp(np.arange(0, len(a), rate / RATE), np.arange(len(a)), a)
    send(ready=True, pcm=base64.b64encode(warm.astype("<i2").tobytes()).decode())
    lead = None
    with ThreadPoolExecutor(max_workers=1) as pool:
        for line in sys.stdin:
            try:
                req = json.loads(line)
                op = req["op"]
                if lead is not None and op != "tail":
                    send(error="split playback pending; send tail before another operation")
                elif op == "lead":
                    lead = pool.submit(play, synth(req["text"]), speaker)
                    send(started=True)
                elif op == "tail" and lead is not None:
                    first, lead = lead, None
                    try:
                        rest = synth(req["text"]) if req["text"] else None
                    finally:
                        first.result()
                    if rest:
                        play(rest, speaker)
                    send(exit=0)
                elif op == "say":
                    play(synth(req["text"]), speaker)
                    send(exit=0)
                elif op == "listen":
                    if req.get("cue", True):
                        play(cue, speaker)
                    pcm, end = capture(mic, threshold)
                    send(pcm=pcm, stt_after_voice_s=clock() - end if end else None)
                else:
                    send(error="invalid operation")
            except Exception as e:
                send(error=f"{type(e).__name__}: {e}")


def main(mode):
    try:
        mic, mic_name = pick("input", os.getenv("MOBI_PC_MIC"))
        speaker, speaker_name = pick("output", os.getenv("MOBI_PC_SPEAKER"))
        threshold = room_level(mic)
    except (RuntimeError, ValueError, sd.PortAudioError) as e:
        raise SystemExit(f"PC audio device check failed: {e}") from None
    if mode == "check":
        print(f"마이크: {mic_name}", file=sys.stderr)
        print(f"스피커: {speaker_name}", file=sys.stderr)
        print("목소리:", "Typecast" if use_typecast() else "Windows 한국어 음성", file=sys.stderr)
        return
    serve(mic, speaker, threshold)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
