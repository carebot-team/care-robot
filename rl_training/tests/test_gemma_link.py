"""Gemma scene values and posture reach obs[9] and obs[52..59] of the policy node."""

from pathlib import Path

import numpy as np
import pytest

from rl_training.export.export_onnx import export_storm_onnx
from rl_training.ros2_bridge.care_policy_node import PolicyRuntimeAdapter

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "dev_1660.yaml"
PERSON = dict(person_id="elder", id_confidence=0.9, x=0.0, y=0.0, z=2.0, action="other")
LEGACY = {"person_id": "elder", "event": "A person waves.", "action": "wave"}   # repeated at 5 Hz
SCENE = {
    "schema_version": "gemma_scene_v2", "person_id": "elder", "room_type": "living", "posture": "sitting",
    "fall_assessment": {"state": "none", "confidence": 0.0}, "owner_visitor_rapport": 0.0,
    "person_intent_to_robot": 1.0, "vlm_appearance_match": 1.0, "scene_social_tone": 0.5, "visual_hazard_score": 0.25,
}


@pytest.fixture(scope="module")
def onnx_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("onnx") / "storm.onnx"
    export_storm_onnx(path, config_path=CONFIG)
    return path


@pytest.fixture
def adapter(onnx_path):
    return PolicyRuntimeAdapter(onnx_path)


def obs(adapter, now):
    return adapter.aggregator.build_observation(now)[0]


def test_legacy_message_does_not_erase_scene_values(adapter):
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    adapter.ingest_scene_context(1.0, SCENE)
    for tick in range(5):
        adapter.ingest_person_array(1.2 + tick * 0.2, "camera", [PERSON])
        adapter.ingest_scene_context(1.2 + tick * 0.2, LEGACY)
    state = obs(adapter, 2.0)
    assert state[36] == 1.0                                  # the wave still comes from the legacy message
    assert np.allclose(state[52:59] / state[52], [1, 0, 0, 1, 1, 0.5, 0.25], atol=1e-5) and state[59] > 0
    assert 0.90 < state[52] < 0.93                           # the 5 Hz message must not refresh old values
    assert not obs(adapter, 14.0)[52:].any()


def test_slow_answer_is_as_old_as_its_picture(adapter):
    adapter.ingest_person_array(10.0, "camera", [PERSON])
    adapter.ingest_scene_context(10.0, dict(SCENE, age_sec=6.0))
    assert np.isclose(obs(adapter, 10.0)[52], 0.5)           # half of the 12 s is already over on arrival
    adapter.ingest_posture(15.9, 4.5)
    adapter.ingest_person_array(15.9, "camera", [PERSON])
    assert np.isclose(obs(adapter, 15.9)[9], 20 / 90)        # "sitting" counts until 12 s after the picture
    adapter.ingest_posture(16.1, 4.5)
    adapter.ingest_person_array(16.1, "camera", [PERSON])
    assert np.isclose(obs(adapter, 16.1)[9], 0.05)
    adapter.ingest_scene_context(20.0, dict(SCENE, age_sec=30.0))
    assert not obs(adapter, 20.0)[52:].any()                 # too old to use at all
    for wrong in (float("nan"), "3", None, -5.0):
        adapter.ingest_scene_context(30.0, dict(SCENE, age_sec=wrong))
        assert np.isclose(obs(adapter, 30.0)[52], 1.0)


def test_legacy_only_robot_is_unchanged(adapter):
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    adapter.ingest_scene_context(1.0, LEGACY)
    state = obs(adapter, 1.0)
    assert state[36] == 1.0 and state[52] == 1.0 and not state[53:].any()


def test_a_finished_action_is_dropped_at_once(adapter):
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    adapter.ingest_scene_context(1.0, LEGACY)
    adapter.ingest_person_array(1.2, "camera", [PERSON])
    assert obs(adapter, 1.2)[36] == 1.0                      # still waving
    adapter.ingest_person_array(1.4, "camera", [dict(PERSON, action="none")])
    assert obs(adapter, 1.4)[36] == 0.0                      # over
    adapter.ingest_person_array(1.6, "camera", [PERSON])
    assert obs(adapter, 1.6)[36] == 0.0                      # and it does not come back


def test_one_different_answer_does_not_drop_the_action(adapter):
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    adapter.ingest_scene_context(1.0, LEGACY)
    adapter.ingest_person_array(5.0, "camera", [PERSON])
    assert obs(adapter, 5.0)[36] == 1.0
    adapter.ingest_person_array(6.5, "camera", [PERSON])
    assert obs(adapter, 6.5)[36] == 0.0


def test_posture_reaches_torso_input(adapter):
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    adapter.ingest_posture(1.0, 4.5)
    assert np.isclose(obs(adapter, 1.0)[9], 0.05)            # standing: measured value as is
    adapter.ingest_scene_context(1.1, SCENE)
    adapter.ingest_person_array(1.2, "camera", [PERSON])
    assert np.isclose(obs(adapter, 1.2)[9], 20 / 90)         # sitting toward the camera
    adapter.ingest_posture(1.3, 81.0)
    assert np.isclose(obs(adapter, 1.3)[9], 0.9)             # a real fall is not hidden by "sitting"
    adapter.ingest_person_array(20.0, "camera", [PERSON])
    assert obs(adapter, 20.0)[9] == 0.0                      # old values are dropped
    adapter.ingest_posture(20.0, float("nan"))
    assert obs(adapter, 20.0)[9] == 0.0


NAN = float("nan")
FACELESS = dict(person_id="unknown", id_confidence=0.0, x=NAN, y=NAN, z=NAN, action="none")


def test_a_known_person_who_looks_away_is_not_a_stranger(adapter):
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    for tick in range(1, 50):
        adapter.ingest_person_array(1.0 + tick * 0.2, "camera", [FACELESS])
    assert adapter.aggregator.camera.person_id == "elder"


def seen_as(adapter, now, person):
    adapter.ingest_person_array(now, "camera", [person])
    return adapter.aggregator.camera.person_id


def test_a_face_missed_for_a_few_seconds_is_the_same_person(adapter):
    missed = dict(FACELESS, x=0.0, y=0.0, z=2.1)
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    seen = [seen_as(adapter, 1.0 + tick * 0.2, missed) for tick in range(1, 100)]
    assert set(seen[:45]) == {"elder"} and set(seen[55:]) == {"unknown"}    # after 10 s it is someone else


def test_someone_new_is_a_stranger(adapter):
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    assert seen_as(adapter, 1.2, dict(FACELESS, x=1.0, y=0.0, z=1.2)) == "unknown"   # an unknown face elsewhere
    assert seen_as(adapter, 1.4, FACELESS) == "unknown"


def test_identity_is_not_kept_after_the_person_left(adapter):
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    adapter.ingest_person_array(1.2, "camera", [])
    adapter.ingest_person_array(5.0, "camera", [FACELESS])
    assert adapter.aggregator.camera.person_id == "unknown"
