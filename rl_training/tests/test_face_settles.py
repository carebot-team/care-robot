"""The face reacts to a touch, words or a tilt, then returns to normal by itself."""

from pathlib import Path

import pytest
import torch

from rl_training.export.export_onnx import export_storm_onnx
from rl_training.ros2_bridge.care_policy_node import PolicyRuntimeAdapter

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "dev_1660.yaml"
PERSON = dict(person_id="elder", id_confidence=0.9, x=0.1, y=0.0, z=1.6, action="none")


@pytest.fixture(scope="module")
def onnx_path(tmp_path_factory):
    torch.manual_seed(0)
    path = tmp_path_factory.mktemp("onnx") / "storm.onnx"
    export_storm_onnx(path, config_path=CONFIG)
    return path


@pytest.fixture
def faces(onnx_path):
    """Run 5 s of calm, apply `event`, and return the commands of the next 30 s (10 Hz)."""

    def run(event):
        adapter = PolicyRuntimeAdapter(onnx_path, shadow_mode=False)
        adapter.organic_emotions.reset(seed=0)
        commands = []
        for tick in range(350):
            now = 1.0 + tick * 0.1
            adapter.ingest_person_array(now, "camera", [dict(PERSON)])
            adapter.ingest_odom_pose(now, 0.0, 0.0)
            if tick == 50:
                event(adapter, now)
            commands.append(adapter.step(now))
        assert commands[49].esp32_expression == "neutral"
        return commands[50:]

    return run


@pytest.mark.parametrize(
    "event, first",
    [
        (lambda a, t: a.ingest_touch(t, "head", "stroke"), {"love"}),
        (lambda a, t: a.ingest_touch(t, "body", "stroke"), {"love"}),
        (lambda a, t: [a.ingest_touch(t, "head", "stroke") for _ in range(4)], {"love"}),
        (lambda a, t: a.ingest_utterance(t, "모비 사랑해"), {"happy", "excited"}),
        (lambda a, t: a.ingest_utterance(t, "바보야 꺼져"), {"sad", "cry", "confused", "worried"}),
        (lambda a, t: a.ingest_body_event(t, "tilted"), {"surprised"}),
    ],
    ids=["head", "body", "head x4", "praise", "insult", "tilt"],
)
def test_face_reacts_then_returns_to_neutral(faces, event, first):
    commands = faces(event)
    assert commands[1].esp32_expression in first
    assert {c.esp32_expression for c in commands[200:]} == {"neutral"}      # 20 s later


def test_small_talk_does_not_change_the_face(faces):
    assert {c.esp32_expression for c in faces(lambda a, t: a.ingest_utterance(t, "오늘 날씨가 흐리네"))} == {"neutral"}


def test_praise_after_an_insult_shows_a_happy_face(faces):
    def event(adapter, now):
        adapter.ingest_utterance(now, "바보야 꺼져")
        adapter.ingest_utterance(now, "모비 사랑해")

    assert faces(event)[1].esp32_expression in {"happy", "excited"}


def test_motors_stay_off_while_tilted(faces):
    commands = faces(lambda a, t: a.ingest_body_event(t, "tilted"))
    assert all(c.stop_wheels and not c.servo_torque_enable for c in commands)


def test_two_strangers_taking_turns_as_the_closest_is_not_rushing_in(onnx_path):
    """Both are "unknown". The distance jumping between them is not one person coming at the robot."""
    adapter = PolicyRuntimeAdapter(onnx_path, shadow_mode=False)
    near, far = (dict(PERSON, person_id="unknown", id_confidence=0.0, x=0.0, y=0.0, z=z) for z in (0.6, 2.0))
    for tick in range(10):
        adapter.ingest_person_array(1.0 + tick * 0.2, "camera", [far, near] if tick % 2 else [far, dict(far, x=0.5)])
    assert adapter._last_crowding_sec < 0.0
