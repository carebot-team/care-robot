"""Keep the Gemma server on a fixed loopback port for the ROS 2 path.

python -m gemma.inference.serve            start on 127.0.0.1:8081 and wait (Ctrl+C stops it)
python -m gemma.inference.serve --probe    only report what is on the port (exit code below)

Model, adapter and options are those of server.session(); only the port is fixed.
"""

import argparse
import sys
import time

from . import server

# Not 1: an unexpected Python error also exits with 1.
PROBE_EXIT = {"gemma": 0, "free": 10, "other": 11, "loading": 12}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m gemma.inference.serve")
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument("--probe", action="store_true")
    args = parser.parse_args(argv)
    if not 0 < args.port < 65536:
        parser.error("port must be 1-65535")
    state = server.probe(args.port)
    if args.probe:
        print(state)
        return PROBE_EXIT[state]
    if state == "gemma":
        print(f"Gemma is already serving on 127.0.0.1:{args.port}")
        return 0
    if state != "free":
        print(f"127.0.0.1:{args.port} is used by a server that is not this Gemma ({state}). "
              "Close it and retry.", file=sys.stderr)
        return 2
    with server.session(args.port):
        print(f"Gemma serving on 127.0.0.1:{args.port} · Ctrl+C stops it", flush=True)
        while server.alive():
            time.sleep(1)
    print("llama-server exited", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nGemma server stopped.")
