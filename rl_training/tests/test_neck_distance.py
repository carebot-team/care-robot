"""Neck angle and approach distance: the policy, the servos and the camera must agree on directions."""

import math
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from rl_training.common.schema import HighLevelIntent, PolicyAction
from rl_training.export.export_onnx import export_storm_onnx
from rl_training.ros2_bridge import care_policy_node
from rl_training.ros2_bridge.care_policy_node import CarePolicyNode, PolicyRuntimeAdapter

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "ros2_ws/src/care_hardware"))
from care_hardware.servo_motion import NECK_PAN, NECK_TILT, clamp  # noqa: E402

CAMERA = "camera_color_optical_frame"


@pytest.fixture(scope="module")
def onnx_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("onnx") / "storm.onnx"
    export_storm_onnx(path, config_path=ROOT / "rl_training/configs/dev_1660.yaml")
    return path


@pytest.fixture
def robot(onnx_path):
    """Adapter + a simulated neck + a person at a fixed place seen from the body."""
    adapter, neck = PolicyRuntimeAdapter(onnx_path, shadow_mode=False), {NECK_PAN: 0.0, NECK_TILT: 0.0}

    def run(person_deg, seconds, action=PolicyAction(), person_id="elder", z=1.5):
        cmd = None
        for _ in range(int(seconds * 10)):
            robot.now += 0.1
            pan, tilt = (math.radians(neck[n]) for n in (NECK_PAN, NECK_TILT))
            adapter.ingest_neck(robot.now, [NECK_PAN, NECK_TILT], [pan, tilt])
            seen = math.radians(person_deg) - pan  # + is left, the optical x axis points right
            people = [{"person_id": person_id, "id_confidence": 0.9 if person_id != "unknown" else 0.0,
                       "x": -z * math.sin(seen), "y": 0.0, "z": z * math.cos(seen)}]
            adapter.ingest_person_array(robot.now, CAMERA, people)
            cmd = adapter.shield.filter(action, adapter.aggregator)
            target = {NECK_PAN: math.degrees(cmd.neck_yaw_rad), NECK_TILT: -math.degrees(cmd.neck_pitch_rad)}
            for name, goal in target.items():  # 120 deg/s, inside the joint limits
                neck[name] += max(-12.0, min(12.0, clamp(name, goal) - neck[name]))
        return cmd

    robot = SimpleNamespace(adapter=adapter, neck=neck, run=run, now=100.0)
    return robot


@pytest.mark.parametrize("person_deg", [30.0, -30.0])
def test_head_turns_to_the_person_and_stays(robot, person_deg):
    robot.run(person_deg, 6.0)
    assert robot.neck[NECK_PAN] == pytest.approx(person_deg, abs=3.0)
    assert math.degrees(robot.adapter.aggregator.camera.bearing_rad) == pytest.approx(person_deg, abs=0.5)


def test_up_in_the_policy_is_up_on_the_servo(robot):
    robot.run(0.0, 1.0, PolicyAction(neck_pitch_delta_rad=0.10))
    assert robot.neck[NECK_TILT] < -3.0  # servo: + looks down


def test_turning_the_head_does_not_make_a_known_person_a_stranger(robot):
    robot.run(30.0, 1.0)
    robot.run(30.0, 3.0, person_id="unknown")
    assert robot.adapter.aggregator.camera.person_id == "elder"


def test_without_servos_the_head_is_forward(robot):
    robot.run(30.0, 3.0)
    robot.adapter.step(robot.now + 1.0)
    assert not robot.adapter.neck_known(robot.now + 1.0)
    assert robot.adapter.aggregator.emotion.neck_yaw_rad == 0.0
    robot.adapter.ingest_neck(robot.now + 1.0, ["wheel_left_joint"], [3.0])  # TurtleBot uses the topic too
    assert not robot.adapter.neck_known(robot.now + 1.0)


def test_mock_servo_angles_are_not_taken_as_the_real_neck(robot):
    """The mock servo only calculates: the camera still looks forward, so its angle must not move the person."""
    node = SimpleNamespace(adapter=robot.adapter, _now_sec=lambda: 100.0)
    msg = SimpleNamespace(header=SimpleNamespace(frame_id="mock_servo"), name=[NECK_PAN, NECK_TILT], position=[1.0, 0.0])
    person = {"person_id": "elder", "id_confidence": 0.9, "x": 0.0, "y": 0.0, "z": 1.5}
    for frame, known, bearing in (("mock_servo", False, 0.0), ("", True, 1.0)):
        msg.header.frame_id = frame
        CarePolicyNode._on_joints(node, msg)
        robot.adapter.ingest_person_array(100.0, CAMERA, [person])
        assert robot.adapter.neck_known(100.0) is known
        assert robot.adapter.aggregator.camera.bearing_rad == pytest.approx(bearing)


def test_servo_node_uses_the_same_mock_mark():
    source = (ROOT / "ros2_ws/src/care_hardware/care_hardware/servo_node.py").read_text(encoding="utf-8")
    assert f'"{care_policy_node.MOCK_SERVO_FRAME}" if use_mock' in source


def test_messages(monkeypatch):
    monkeypatch.setattr(care_policy_node, "JointState", lambda: SimpleNamespace(header=SimpleNamespace()), raising=False)
    monkeypatch.setattr(care_policy_node, "Float32", lambda data: data, raising=False)
    necks, distances, known = [], [], [True]
    node = SimpleNamespace(
        pub_neck=SimpleNamespace(publish=necks.append), pub_distance=SimpleNamespace(publish=distances.append),
        _send_neck=True, adapter=SimpleNamespace(neck_known=lambda now: known[0]),
    )
    cmd = SimpleNamespace(target_dist_m=0.45, neck_yaw_rad=0.3, neck_pitch_rad=0.1, servo_torque_enable=True,
                          intent=HighLevelIntent.WAIT)
    send = lambda: CarePolicyNode._publish_neck_and_distance(node, cmd, 10.0, None)
    send()
    assert distances == [0.7]  # never asks to come closer than person_approach allows
    assert necks[0].name == [NECK_PAN, NECK_TILT] and necks[0].position == [0.3, -0.1]
    cmd.servo_torque_enable = False  # lifted
    send()
    cmd.servo_torque_enable, known[0] = True, False  # no servo node
    send()
    assert len(necks) == 1 and len(distances) == 3
