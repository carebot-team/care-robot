"""Forward the PC entry point to the shared Whisper server."""
from pathlib import Path
import runpy


if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().parents[1] / "stt_server.py"), run_name="__main__")
