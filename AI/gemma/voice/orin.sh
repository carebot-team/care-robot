#!/bin/sh
# Install as ~/mobi-gemma-trial/orin.sh only on a separate trial device with no existing launcher.
set -eu
cd "$HOME/mobi-gemma-trial"
if [ -f ./voice.local.env ]; then . ./voice.local.env; fi
case "${1:-check}" in
  check) exec "$HOME/pyvenv/bin/python" -Bu orin_peer.py --check ;;
  voice) exec "$HOME/pyvenv/bin/python" -Bu orin_peer.py ;;
  *) exit 2 ;;
esac
