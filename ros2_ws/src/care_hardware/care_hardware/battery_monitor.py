"""배터리 전압으로 부족한지 판정한다. ROS에 의존하지 않는다.

바퀴가 힘을 쓰는 순간 전압이 잠깐 떨어지므로, low_v 아래가 hold_s 동안 이어질 때만 부족으로 본다.
경계에서 켜졌다 꺼졌다 하지 않게, ok_v 이상이 hold_s 동안 이어져야 부족을 푼다.
"""

NO_BATTERY_V = 7.0  # 이하면 배터리 없이 USB로만 켠 것 (turtlebot3_node의 present 기준과 같다)
STALE_S = 10.0      # 이만큼 값이 안 오면 모르는 것으로 보고 알림을 끈다


class BatteryMonitor:
    def __init__(self, low_v, ok_v, hold_s):
        if not NO_BATTERY_V < low_v <= ok_v:
            raise ValueError(f"기준 전압이 잘못됨: low_v={low_v}, ok_v={ok_v}")
        self.low_v = low_v
        self.ok_v = ok_v
        self.hold_s = hold_s
        self.voltage = None
        self._low = False
        self._last_at = None
        self._since = None  # 지금 판정과 반대되는 전압이 이어지기 시작한 시각

    def _reset(self):
        self._low = False
        self._since = None

    def update(self, voltage, now):
        if self._last_at is not None and now - self._last_at > STALE_S:
            self._reset()
        self._last_at = now
        self.voltage = voltage
        if not voltage > NO_BATTERY_V:  # NaN도 여기서 걸린다
            self._reset()
            return
        opposite = voltage >= self.ok_v if self._low else voltage < self.low_v
        if not opposite:
            self._since = None
            return
        if self._since is None:
            self._since = now
        if now - self._since >= self.hold_s:
            self._low = not self._low
            self._since = None

    def is_low(self, now):
        if self._last_at is None or now - self._last_at > STALE_S:
            return False
        return self._low
