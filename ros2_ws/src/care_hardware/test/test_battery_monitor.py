"""배터리 부족 판정 시험."""

import pytest

from care_hardware.battery_monitor import BatteryMonitor


def feed(mon, voltage, start, seconds):
    """0.5초마다 같은 전압을 넣고 마지막 시각을 돌려준다."""
    for i in range(int(seconds * 2) + 1):
        now = start + i * 0.5
        mon.update(voltage, now)
    return now


def make():
    return BatteryMonitor(low_v=11.0, ok_v=11.3, hold_s=10.0)


def test_unknown_is_not_low():
    assert not make().is_low(0.0)


def test_low_only_after_hold():
    mon = make()
    now = feed(mon, 10.9, 0, 9.5)
    assert not mon.is_low(now)
    now = feed(mon, 10.9, 10, 0)
    assert mon.is_low(now)


def test_short_sag_restarts_the_hold():
    mon = make()
    feed(mon, 10.5, 0, 8)
    feed(mon, 11.5, 8.5, 0)
    now = feed(mon, 10.5, 9, 8)
    assert not mon.is_low(now)


def test_recovers_only_above_ok_voltage():
    mon = make()
    feed(mon, 10.9, 0, 10)
    now = feed(mon, 11.2, 10.5, 30)
    assert mon.is_low(now)
    now = feed(mon, 11.4, now + 0.5, 10)
    assert not mon.is_low(now)


def test_stale_value_clears_low_and_needs_a_new_hold():
    mon = make()
    now = feed(mon, 10.9, 0, 10)
    assert mon.is_low(now)
    assert not mon.is_low(now + 10.5)
    mon.update(10.9, now + 20)
    assert not mon.is_low(now + 20)


@pytest.mark.parametrize("voltage", [0.0, 5.0, 7.0, float("nan")])
def test_no_battery_is_not_low(voltage):
    mon = make()
    assert not mon.is_low(feed(mon, voltage, 0, 20))


def test_bad_thresholds():
    with pytest.raises(ValueError):
        BatteryMonitor(low_v=11.5, ok_v=11.0, hold_s=10.0)
