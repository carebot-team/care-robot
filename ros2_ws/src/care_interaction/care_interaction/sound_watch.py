"""대화 노드가 듣는 녹음에서 짧고 큰 소리("쿵")와 말한 방향을 찾는다. ROS 없이 시험할 수 있다.

마이크는 한 프로그램만 열 수 있어서 따로 녹음하지 않고, robot_runtime.Listener가 읽은 소리를 함께 본다.
그래서 로봇이 말하는 동안과 대화를 일시정지한 동안의 소리는 듣지 못한다.
방향은 ReSpeaker가 계산한 값(AI/gemma/voice/direction.py)이고, 말소리로 판단한 순간의 값만 쓴다.
로봇 기준 방향으로 바꾸려면 MOBI_DOA_FRONT, MOBI_DOA_RIGHT 보정값이 필요하다. 없으면 방향은 None이다.
"""

from collections import deque
import importlib.util
import math
import os
import sys
import time

import numpy as np

FRAME = 320             # 16kHz에서 0.02초
QUIET_FRAMES = 10       # 이만큼(0.2초) 조용해지면 소리가 끝난 것으로 봄
BANG_FRAMES = 20        # 이보다(0.4초) 길면 말이나 TV로 보고 무시
BANG_GAP_FRAMES = 250   # 한 번 알린 뒤 5초 동안은 다시 알리지 않음
USED_TO_S = 30.0        # 한 번 알린 뒤 이 동안은 비슷한 소리에 익숙해진 것으로 봄
USED_TO_RATIO = 1.3     # 이만큼 더 크면 익숙해졌어도 알림
HUGE_RATIO = 1.7        # 기준의 이만큼을 넘는 아주 큰 소리는 언제나 알림 (마이크 최댓값 때문에 위 비율로는 못 넘을 수 있음)


def robot_bearing(degrees, env):
    """마이크 각도 → 로봇 정면이 0, 왼쪽이 +인 라디안. 보정값 규칙은 direction.sector와 같다."""
    try:
        front, right = int(env["MOBI_DOA_FRONT"]), int(env["MOBI_DOA_RIGHT"])
    except (KeyError, ValueError):
        return None
    turn = (right - front) % 360
    if not (0 <= front < 360 and 0 <= right < 360 and (60 <= turn <= 120 or 240 <= turn <= 300)):
        return None
    clockwise = (degrees - front) * (1 if turn < 180 else -1)
    return math.radians((180 - clockwise) % 360 - 180)


class BangDetector:
    """조용하다가 갑자기 커지고 금방 끝나는 소리. 이어지는 말소리와 TV 소리는 거른다."""

    def __init__(self, bang_rms):
        self.bang_rms = bang_rms
        self.cooldown = 0
        self.restart()

    def restart(self):
        """새 녹음. 앞 녹음과 이어지지 않으므로 조용한지부터 다시 본다."""
        self.before = deque(maxlen=5)
        self.left = np.zeros(0, dtype=np.int16)
        self.length = self.quiet = 0
        self.peak = 0.0
        self.state = "idle"     # idle → rising(큰 소리 확인 중) / long(긴 소리가 끝나길 기다림)

    def feed(self, samples):
        """끝난 큰 소리가 있으면 그 세기(RMS)를, 없으면 0을 돌려준다. 기준의 절반만 넘은 소리도 돌려준다."""
        samples = np.concatenate([self.left, samples])
        count = len(samples) // FRAME
        self.left = samples[count * FRAME:]
        found = 0.0
        for frame in samples[:count * FRAME].reshape(-1, FRAME).astype(np.float64):
            found = max(found, self.step(math.sqrt(float(np.mean(frame ** 2)))))
        return found

    def step(self, rms):
        self.cooldown = max(0, self.cooldown - 1)
        silent = rms < self.bang_rms / 4
        if self.state == "idle":
            if rms >= self.bang_rms / 2:
                # 바로 앞 한 칸은 소리가 커지는 중일 수 있어 빼고 본다
                was_quiet = len(self.before) == 5 and max(list(self.before)[:-1]) < self.bang_rms / 4
                self.state = "rising" if was_quiet else "long"
                self.length, self.quiet, self.peak = 1, 0, rms
            self.before.append(rms)
            return 0.0
        self.before.append(rms)
        self.length += 1
        self.quiet = self.quiet + 1 if silent else 0
        self.peak = max(self.peak, rms)
        if self.state == "rising" and self.length - self.quiet > BANG_FRAMES:
            self.state = "long"
        if self.quiet < QUIET_FRAMES:
            return 0.0
        bang, self.state = self.state == "rising", "idle"
        if not bang or self.cooldown:
            return 0.0
        if self.peak >= self.bang_rms:
            self.cooldown = BANG_GAP_FRAMES
        return self.peak


class SoundWatch:
    def __init__(self, voice_dir, on_bang, bang_rms, log=print, environ=os.environ, clock=time.monotonic):
        self.voice_dir = voice_dir      # AI/gemma/voice (devices.py, direction.py)
        self.on_bang = on_bang          # (세기 0.65~1, 방향 또는 None). 녹음 스레드에서 부른다
        self.bang_rms = bang_rms
        self.log = log
        self.environ = environ
        self.clock = clock
        self.heard_at, self.heard_rms = float("-inf"), 0.0   # 마지막으로 알린 소리
        self.detector = BangDetector(bang_rms)
        self.warned = False

    def tap(self):
        """녹음 한 번마다 새로 만든다."""
        self.detector.restart()
        return Tap(self)

    def load(self, name):
        module_name = f"mobi_voice_{name}"
        if module_name not in sys.modules:
            spec = importlib.util.spec_from_file_location(module_name, self.voice_dir / f"{name}.py")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module      # dataclass가 모듈을 찾을 수 있게 함
            try:
                spec.loader.exec_module(module)
            except BaseException:
                del sys.modules[module_name]
                raise
        return sys.modules[module_name]

    def open_direction(self):
        """방향을 읽을 장치. ReSpeaker가 없거나 열 수 없으면 None (대화에는 영향 없음)."""
        try:
            reader = self.load("direction").Direction(self.load("devices").capture_device())
        except Exception as error:
            reader, reason = None, f"{type(error).__name__}: {error}"
        else:
            reason = "" if reader.device is not None else reader.reason
        if reason and not self.warned:
            self.warned = True
            self.log(f"소리 방향을 읽을 수 없음 · {reason}")
        return reader if not reason else None

    def bearing(self, reader):
        """모은 각도가 한쪽으로 모였을 때만 방향을 돌려준다."""
        result = reader.result() if reader is not None else {}
        return robot_bearing(result["degrees"], self.environ) if "degrees" in result else None

    def bang(self, rms, bearing):
        where = "방향 모름" if bearing is None else f"왼쪽 {math.degrees(bearing):+.0f}도"
        if rms < self.bang_rms:
            self.log(f"조금 큰 소리 · 세기 {rms:.0f} (기준 {self.bang_rms:.0f}보다 작아 넘어감)")
            return
        now = self.clock()
        louder = rms >= min(self.heard_rms * USED_TO_RATIO, self.bang_rms * HUGE_RATIO)
        if now - self.heard_at < USED_TO_S and not louder:
            self.log(f"큰 소리 · 세기 {rms:.0f} · 방금 비슷한 소리가 나서 넘어감")
            return
        self.heard_at, self.heard_rms = now, rms
        self.log(f"큰 소리 · 세기 {rms:.0f} · {where}")
        self.on_bang(min(1.0, 0.65 * rms / self.bang_rms), bearing)


class Tap:
    """녹음 한 번의 소리 정보. bearing은 녹음이 끝난 뒤 정해진다."""

    def __init__(self, watch):
        self.watch = watch
        self.reader = None
        self.opened = False
        self.bearing = None

    def chunk(self, samples, loud):
        if loud and not self.opened:
            self.opened = True
            self.reader = self.watch.open_direction()
        if loud and self.reader is not None:
            self.reader.sample()
        rms = self.watch.detector.feed(samples)
        if rms:
            self.watch.bang(rms, self.watch.bearing(self.reader))

    def end(self):
        if self.reader is not None:
            self.bearing = self.watch.bearing(self.reader)
            self.reader.close()
