"""Local PCM input via private pipe only. Never log audio."""

import base64
import json
import os
import sys
import time
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
if os.name == "nt":
    paths = os.getenv("MOBI_CUDA_DIRS", "").split(os.pathsep)
    dlls = [os.add_dll_directory(p) for p in paths if p]
import numpy as np  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402

revision = "536b0662742c02347bc0e980a01041f333bce120"
path = (
    Path.home()
    / ".cache/huggingface/hub/models--Systran--faster-whisper-small/snapshots"
    / revision
)
path = Path(os.getenv("MOBI_WHISPER", str(path)))
model = WhisperModel(
    str(path),
    device="cuda",
    compute_type="int8_float16",
    cpu_threads=6,
    local_files_only=True,
)


def recognize(audio, beam):
    start = time.perf_counter()
    segments, _ = model.transcribe(
        audio,
        language="ko",
        beam_size=beam,
        temperature=0,
        condition_on_previous_text=False,
        vad_filter=True,
        without_timestamps=True,
    )
    segs = list(segments)
    return dict(
        text="".join(s.text for s in segs).strip(),
        decode_s=time.perf_counter() - start,
        beam=beam,
        avg_logprob=[s.avg_logprob for s in segs],
    )


for line in sys.stdin.buffer:
    audio = (
        np.frombuffer(
            base64.b64decode(line.strip(), validate=True), dtype="<i2"
        ).astype("float32")
        / 32768
    )
    result = recognize(audio, 4)
    print(json.dumps(result), flush=True)
    del audio, line
