"""Select an explicit PulseAudio output without changing the system default.

The passive speaker on the XVF3800 JST connector is driven by its USB playback
sink. Sending audio there also provides the board's acoustic echo reference.
"""

import json
import os
import re
import subprocess
from dataclasses import dataclass


_DISCOVERY = ["pactl", "-f", "json", "list", "sinks"]
_INSPECT = "pactl -f json list sinks"


@dataclass(frozen=True)
class Speaker:
    """Playback target; volume uses PulseAudio units (65536 means 100%)."""

    name: str
    bluetooth: bool
    volume: int

    def describe(self):
        return dict(
            name=self.name,
            bluetooth=self.bluetooth,
            volume=self.volume,
            volume_percent=round(self.volume * 100 / 65536),
        )


def _sinks():
    try:
        raw = subprocess.check_output(_DISCOVERY, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise RuntimeError(
            "Cannot inspect playback sinks. Check that pactl and the user's "
            f"PulseAudio/PipeWire-Pulse server are available; run `{_INSPECT}`."
        ) from exc
    try:
        sinks = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Invalid pactl JSON; inspect `{_INSPECT}`.") from exc
    if not isinstance(sinks, list) or any(
        not isinstance(sink, dict)
        or not isinstance(sink.get("name"), str)
        or not sink["name"].strip()
        or not isinstance(sink.get("description", ""), str)
        or not isinstance(sink.get("properties", {}), dict)
        for sink in sinks
    ):
        raise RuntimeError(f"Malformed playback sink metadata; inspect `{_INSPECT}`.")
    names = [sink["name"] for sink in sinks]
    if len(names) != len(set(names)):
        raise RuntimeError(f"Duplicate playback sink names; inspect `{_INSPECT}`.")
    return sinks


def _bluetooth(sink):
    properties = sink.get("properties", {})
    return (
        sink["name"].lower().startswith(("bluez_output.", "bluez_sink."))
        or properties.get("device.bus") == "bluetooth"
        or properties.get("device.api") in ("bluez", "bluez5")
        or any(
            key.startswith(("bluez.", "bluez5.", "api.bluez5.", "device.bluetooth."))
            for key in properties
        )
    )


def _respeaker_usb(sink):
    properties = sink.get("properties", {})
    metadata = " ".join(
        [sink["name"], sink.get("description", "")]
        + [value for value in properties.values() if isinstance(value, str)]
    )
    identity = re.sub(r"[^a-z0-9]", "", metadata.lower())
    return (
        not _bluetooth(sink)
        and properties.get("device.class") != "filter"
        and (
            properties.get("device.bus") == "usb"
            or sink["name"].lower().startswith("alsa_output.usb-")
        )
        and "respeaker" in identity
        and ("xvf3800" in identity or "respeaker3800" in identity)
    )


def playback_device(environ=None):
    """Resolve an exact MOBI_SINK or the only identifiable USB XVF3800 sink.

    MOBI_SPEAKER_VOLUME accepts an integer percent from 0 through 100. The
    default is 30% for wired outputs and 100% for existing Bluetooth setups.
    No system default, mixer setting, audio stream, or device profile is changed.
    """
    env = os.environ if environ is None else environ
    requested = env.get("MOBI_SINK", "").strip()
    percent = env.get("MOBI_SPEAKER_VOLUME")
    if percent is not None:
        if not isinstance(percent, str) or not re.fullmatch(r"[0-9]+", percent.strip()):
            raise RuntimeError("MOBI_SPEAKER_VOLUME must be an integer from 0 to 100.")
        percent = int(percent.strip())
        if not 0 <= percent <= 100:
            raise RuntimeError("MOBI_SPEAKER_VOLUME must be an integer from 0 to 100.")

    sinks = _sinks()
    if requested:
        selected = [sink for sink in sinks if sink["name"] == requested]
    else:
        selected = [sink for sink in sinks if _respeaker_usb(sink)]
    if len(selected) != 1:
        available = ", ".join(sink["name"] for sink in sinks) or "(none)"
        if requested:
            reason = f"MOBI_SINK {requested!r} is unavailable"
        elif selected:
            reason = "Multiple USB ReSpeaker XVF3800 playback sinks found"
        else:
            reason = "No USB ReSpeaker XVF3800 playback sink found"
        raise RuntimeError(
            f"{reason}. Connect the intended output and set MOBI_SINK to its exact "
            f"name from `{_INSPECT}`. Available sinks: {available}."
        )
    sink = selected[0]
    bluetooth = _bluetooth(sink)
    if percent is None:
        percent = 100 if bluetooth else 30
    return Speaker(sink["name"], bluetooth, round(65536 * percent / 100))
