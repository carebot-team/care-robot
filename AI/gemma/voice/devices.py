"""Discover native USB capture layouts without opening an audio device.

Only descriptors under /proc/asound are read. ALSA plughw may convert the sample
format to S16_LE; callers must keep this device's native rate and channel count,
then select channel from the interleaved samples before resampling.
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping


_RATES = (16000, 48000)
_RESPEAKER_PROFILES = {(16000, 2), (16000, 6), (48000, 2)}
_SECTION = re.compile(r"^[ \t]*(Playback|Capture):[ \t]*$", re.IGNORECASE)
_ALTSET = re.compile(r"^[ \t]*(?:Interface|Altset)[ \t]+\d+[ \t]*$")


@dataclass(frozen=True)
class CaptureDevice:
    name: str
    alsa: str
    rate: int
    channels: int
    channel: int
    respeaker: bool

    def describe(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class _Stream:
    name: str
    alsa: str
    path: Path
    text: str

    @property
    def respeaker(self) -> bool:
        name = self.name.casefold()
        return "respeaker" in name and "3800" in name


def _streams(root: Path) -> list[_Stream]:
    streams = []
    try:
        paths = sorted(root.glob("card*/stream*"))
        for path in paths:
            card = re.fullmatch(r"card(\d+)", path.parent.name)
            device = re.fullmatch(r"stream(\d+)", path.name)
            if not card or not device:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except FileNotFoundError:
                # A USB device may disappear after glob() enumerates its file.
                continue
            lines = text.splitlines()
            if not any(
                (match := _SECTION.fullmatch(line))
                and match.group(1).casefold() == "capture"
                for line in lines
            ):
                continue
            name = next((line.strip() for line in lines if line.strip()), "")
            streams.append(
                _Stream(name, f"plughw:{card[1]},{device[1]}", path, text)
            )
    except OSError as exc:
        raise RuntimeError(
            f"Cannot read USB microphone descriptors in {root}: {exc}. "
            "Check /proc/asound permissions and the microphone connection."
        ) from exc
    return streams


def _rates(value: str) -> set[int]:
    continuous = re.fullmatch(
        r"(\d+)\s*-\s*(\d+)(?:\s*\(continuous\))?", value, re.IGNORECASE
    )
    if continuous:
        low, high = map(int, continuous.groups())
        if 0 < low <= high:
            return {low, high} | {rate for rate in _RATES if low <= rate <= high}
    elif re.fullmatch(r"\d+(?:\s*,\s*\d+)*", value):
        rates = {int(rate) for rate in value.split(",")}
        if all(rate > 0 for rate in rates):
            return rates
    raise ValueError(f"unrecognized Capture Rates: {value!r}")


def _profiles(text: str) -> set[tuple[int, int]]:
    """Keep channels and rates within the same Capture alternate setting."""
    profiles = set()
    capture = False
    channels = None
    rate_lines = None
    reading_rates = False

    def finish():
        nonlocal channels, rate_lines, reading_rates
        if channels is not None or rate_lines is not None:
            if channels is None or rate_lines is None:
                raise ValueError("Capture alternate setting lacks Channels or Rates")
            if not re.fullmatch(r"[1-9]\d*", channels):
                raise ValueError(f"unrecognized Capture Channels: {channels!r}")
            profiles.update(
                (rate, int(channels))
                for rate in _rates(" ".join(rate_lines).strip())
            )
        channels = rate_lines = None
        reading_rates = False

    for line in text.splitlines():
        section = _SECTION.fullmatch(line)
        if section:
            finish()
            capture = section.group(1).casefold() == "capture"
            continue
        if not capture:
            continue
        if _ALTSET.fullmatch(line):
            finish()
            continue
        stripped = line.strip()
        if stripped.startswith("Channels:"):
            if channels is not None:
                raise ValueError("Capture alternate setting repeats Channels")
            channels = stripped.partition(":")[2].strip()
            reading_rates = False
        elif stripped.startswith("Rates:"):
            if rate_lines is not None:
                raise ValueError("Capture alternate setting repeats Rates")
            rate_lines = [stripped.partition(":")[2].strip()]
            reading_rates = True
        elif reading_rates and re.fullmatch(r"[\d,\s-]+(?:\(continuous\))?", stripped):
            rate_lines.append(stripped)
        else:
            reading_rates = False
    finish()
    if not profiles:
        raise ValueError("no native Capture Channels/Rates were advertised")
    return profiles


def _integer(environ: Mapping[str, str], key: str) -> int | None:
    value = environ.get(key)
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{key} must be an integer; got {value!r}") from exc


def capture_device(
    root: Path = Path("/proc/asound"),
    environ: Mapping[str, str] | None = None,
) -> CaptureDevice:
    """Select one microphone and an advertised, unambiguous capture profile.

    MOBI_MIC_NAME is a case-insensitive substring of the descriptor's name line.
    Without it, a unique ReSpeaker XVF3800/3800 wins over a unique USB PnP device.
    MOBI_MIC_RATE may select 16000 or 48000 Hz if advertised. MOBI_MIC_CHANNEL is
    the zero-based output channel, not the USB channel count. ReSpeaker defaults
    to channel 1 (standard ASR route); channel 0 is the standard conference route.
    Firmware can customize those routes. Generic devices default to channel 0
    and retain their advertised channel count, including legacy mono USB PnP.
    """
    environ = os.environ if environ is None else environ
    streams = _streams(Path(root))
    name = environ.get("MOBI_MIC_NAME", "").strip()
    if name:
        candidates = [
            stream for stream in streams if name.casefold() in stream.name.casefold()
        ]
    else:
        candidates = [stream for stream in streams if stream.respeaker]
        if not candidates:
            candidates = [
                stream for stream in streams if "usb pnp" in stream.name.casefold()
            ]
    available = (
        "; ".join(f"{stream.name} ({stream.alsa})" for stream in streams) or "none"
    )
    if not candidates:
        requested = (
            f"matching MOBI_MIC_NAME={name!r}" if name else "ReSpeaker XVF3800 or USB PnP"
        )
        raise RuntimeError(
            f"No USB Capture device {requested} found in {root}. "
            f"Available Capture devices: {available}. Connect the microphone and "
            "set MOBI_MIC_NAME to its descriptor name if necessary."
        )
    if len(candidates) > 1:
        matches = "; ".join(f"{stream.name} ({stream.alsa})" for stream in candidates)
        raise RuntimeError(
            f"Multiple USB Capture devices match: {matches}. "
            "Set MOBI_MIC_NAME to a unique name/address substring, or disconnect "
            "the extra microphone; no device was selected."
        )
    selected = candidates[0]
    try:
        profiles = _profiles(selected.text)
    except ValueError as exc:
        raise RuntimeError(
            f"Cannot determine native Capture profile for {selected.name} "
            f"({selected.alsa}): {exc}. "
            f"Inspect {selected.path} and the device firmware."
        ) from exc
    advertised = ", ".join(
        f"{rate} Hz/{channels} ch" for rate, channels in sorted(profiles)
    )
    rate = _integer(environ, "MOBI_MIC_RATE")
    if rate is not None and rate not in _RATES:
        raise ValueError("MOBI_MIC_RATE must be 16000 or 48000 Hz")
    if rate is None:
        rate = next((r for r in _RATES if any(p[0] == r for p in profiles)), None)
    if rate is None or not any(profile[0] == rate for profile in profiles):
        raise ValueError(
            f"No supported native Capture rate for {selected.name}: {advertised}. "
            "MOBI_MIC_RATE must be an advertised 16000 or 48000 Hz rate."
        )
    layouts = {profile[1] for profile in profiles if profile[0] == rate}
    if selected.respeaker and any(
        (rate, count) not in _RESPEAKER_PROFILES for count in layouts
    ):
        raise RuntimeError(
            f"Unsupported ReSpeaker XVF3800 Capture profile: {advertised}. "
            "Expected 16000 Hz/2 or 6 ch, or 48000 Hz/2 ch. "
            f"Inspect {selected.path}, confirm the firmware, and set MOBI_MIC_RATE "
            "to an advertised supported profile if available."
        )
    if len(layouts) != 1:
        raise RuntimeError(
            f"Ambiguous native Capture channel counts at {rate} Hz "
            f"for {selected.name}: "
            f"{sorted(layouts)}. Inspect {selected.path} and choose a firmware profile "
            "or another advertised MOBI_MIC_RATE. MOBI_MIC_CHANNEL selects an output "
            "channel, not the native channel count."
        )
    channels = layouts.pop()
    channel = _integer(environ, "MOBI_MIC_CHANNEL")
    if channel is None:
        channel = 1 if selected.respeaker else 0
    if not 0 <= channel < channels:
        raise ValueError(
            f"MOBI_MIC_CHANNEL must be a zero-based index from 0 to {channels - 1} "
            f"for {selected.name} ({rate} Hz/{channels} ch); got {channel}."
        )
    return CaptureDevice(
        selected.name, selected.alsa, rate, channels, channel, selected.respeaker
    )
