#!/usr/bin/env bash
set -e

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
venv="${ROBOT_VENV:-$HOME/pyvenv}"
if [[ ! -r "$venv/bin/activate" ]]; then
    printf 'Python virtual environment not found: %s\n' "$venv" >&2
    exit 1
fi
source "$venv/bin/activate"

config="${XDG_CONFIG_HOME:-$HOME/.config}/care-robot/env"
if [[ -r "$config" ]]; then
    source "$config"
fi

exec python orin/voice_vision_chat_whisper.py "$@"
