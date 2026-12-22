"""Read-only XVF3800 DOA_VALUE. Each capture owns its samples."""

import math
import os
import struct
from pathlib import Path


def sector(angle, env):
    # Two physical reference measurements determine both mounting and handedness.
    try:
        front = int(env["MOBI_DOA_FRONT"])
        right = int(env["MOBI_DOA_RIGHT"])
    except (KeyError, ValueError):
        return None
    if not (0 <= front < 360 and 0 <= right < 360):
        return None
    delta = (right - front) % 360
    if not (60 <= delta <= 120 or 240 <= delta <= 300):
        return None
    offset = (angle - front) * (1 if delta < 180 else -1)
    return ("앞", "오른쪽", "뒤", "왼쪽")[int((offset + 45) % 360 // 90)]


def read_angle(device):
    # See respeaker/python_control/xvf_host.py: resource 20, read command 18.
    data = bytes(device.ctrl_transfer(0xC0, 0, 0x80 | 18, 20, 5, timeout=15))
    if len(data) != 5:
        return None
    status, angle, speech = struct.unpack("<BHH", data)
    return angle if not status and speech == 1 and angle < 360 else None


class Direction:
    def __init__(self, mic):
        self.device = None
        self.angles = []
        self.reason = "not_xvf3800"
        if not mic.respeaker:
            return
        try:
            import usb.core
            import usb.util
        except ImportError:
            self.reason = "pyusb_unavailable"
            return
        self.dispose = usb.util.dispose_resources
        self.reason = "usb_unavailable"
        try:
            card = int(mic.alsa.split(":")[1].split(",")[0])
            bus, address = map(
                int,
                Path(f"/proc/asound/card{card}/usbbus").read_text().strip().split("/"),
            )
            self.device = usb.core.find(
                idVendor=0x2886, idProduct=0x001A, bus=bus, address=address
            )
        except (OSError, ValueError, IndexError):
            return
        if self.device is not None:
            self.reason = "no_speech_direction"

    def sample(self):
        if self.device is None:
            return
        try:
            angle = read_angle(self.device)
        except (OSError, ValueError, NotImplementedError):
            self.reason = "usb_read_failed"
            self.angles.clear()
            self.close()
            return
        if angle is not None:
            self.angles.append(angle)

    def close(self):
        if self.device is not None:
            try:
                self.dispose(self.device)
            except OSError:
                pass
            self.device = None

    def result(self):
        n = len(self.angles)
        if n < 2:
            return dict(reason=self.reason if not n else "too_few_samples", samples=n)
        x = sum(math.cos(math.radians(a)) for a in self.angles)
        y = sum(math.sin(math.radians(a)) for a in self.angles)
        if math.hypot(x, y) / n < 0.85:
            return dict(reason="unstable", samples=n)
        degrees = round(math.degrees(math.atan2(y, x))) % 360
        return dict(
            degrees=degrees,
            sector=sector(degrees, os.environ),
            samples=n,
            reference="board",
            source="XVF3800_DOA_VALUE",
        )
