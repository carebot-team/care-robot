"""Policy node behaviour while fall_response.py handles a fall, and what stays in the state afterwards."""

import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from rl_training.common.schema import HighLevelIntent, RobotCommand
from rl_training.export.export_onnx import export_storm_onnx
from rl_training.ros2_bridge import care_policy_node as node_module
from rl_training.ros2_bridge.care_policy_node import CarePolicyNode, PolicyRuntimeAdapter, can_publish_approach

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "dev_1660.yaml"
PERSON = dict(person_id="elder", id_confidence=0.9, x=0.1, y=0.0, z=1.6, action="none")
NAN_XYZ = (math.nan, math.nan, math.nan)


@pytest.fixture(scope="module")
def onnx_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("onnx") / "storm.onnx"
    export_storm_onnx(path, config_path=CONFIG)
    return path


@pytest.fixture
def adapter(onnx_path):
    adapter = PolicyRuntimeAdapter(onnx_path, shadow_mode=False)
    adapter.ingest_person_array(1.0, "camera", [PERSON])
    return adapter


def fall(adapter, now, level, xyz=(0.1, 0.0, 1.6), taken=True):
    adapter.ingest_fall_event(now, level=level, confidence=1.0, person_id="elder", xyz=xyz)
    if taken and level == "confirmed":
        adapter.see_fall_face(now)


def test_yield_outlasts_the_longest_fall_response(adapter):
    fall(adapter, 2.0, "confirmed")
    assert adapter.step(2.0 + 60.1).yielded_to_fall_response
    assert adapter.step(2.0 + 112.0).yielded_to_fall_response      # approach 60 + check-on 20 + speaking 20 + reply 12
    assert not adapter.step(2.0 + 120.1).yielded_to_fall_response


def test_a_fall_that_nobody_takes_does_not_freeze_the_face(adapter):
    fall(adapter, 2.0, "confirmed")
    adapter.end_fall(5.0)
    fall(adapter, 10.0, "confirmed", taken=False)                  # fall_response.py ignores it: same person, 15 s
    assert adapter.step(10.5).yielded_to_fall_response
    assert not adapter.step(12.1).yielded_to_fall_response


def test_the_same_fall_again_keeps_the_yield(adapter):
    fall(adapter, 2.0, "confirmed")
    fall(adapter, 10.0, "confirmed", taken=False)
    assert adapter.step(20.0).yielded_to_fall_response


def test_yield_ends_when_the_fall_response_does(adapter):
    fall(adapter, 2.0, "confirmed")
    adapter._fall_face_sec = -1000.0
    adapter.end_fall(2.1)                                          # a face sent just before the fall
    assert adapter.step(2.2).yielded_to_fall_response
    adapter.end_fall(12.0)
    assert not adapter.step(12.1).yielded_to_fall_response


def test_a_quick_touch_ends_the_yield_too(adapter):
    fall(adapter, 2.0, "confirmed")
    adapter.see_fall_face(2.1)
    adapter.end_fall(2.5)
    assert not adapter.step(2.6).yielded_to_fall_response


def test_losing_sight_of_the_person_does_not_end_the_yield(adapter):
    fall(adapter, 2.0, "confirmed")
    adapter.ingest_person_array(2.5, "camera", [])
    command = adapter.step(2.6)
    assert command.yielded_to_fall_response and command.robot_action_type == ""
    adapter.ingest_person_array(123.0, "camera", [])
    assert not adapter.step(123.0).yielded_to_fall_response        # nobody in view: still ends with the time limit


def test_suspect_does_not_end_a_confirmed_fall(adapter):
    fall(adapter, 2.0, "confirmed")
    fall(adapter, 3.0, "suspect")
    assert adapter.step(3.1).yielded_to_fall_response
    fall(adapter, 200.0, "suspect")                                # a new event after the old one expired
    assert adapter.aggregator.camera.fall_level == "suspect"


def test_fall_without_position_does_not_refresh_the_old_one(adapter):
    fall(adapter, 11.0, "confirmed", NAN_XYZ)
    assert not can_publish_approach(adapter.aggregator.camera, 11.0)
    fall(adapter, 12.0, "confirmed")
    assert can_publish_approach(adapter.aggregator.camera, 12.0)


@pytest.mark.parametrize("change_state", [True, False])
def test_loud_sound_level_ends_with_its_window(adapter, change_state):
    adapter.ingest_audio_level(5.0, level=0.92, bearing_rad=0.45)
    if change_state:
        adapter.ingest_interaction_state(6.0, "listening")
    adapter.step(7.9)
    assert adapter.aggregator.build_observation(7.9)[0][49] == pytest.approx(0.92)
    if change_state:
        adapter.ingest_interaction_state(9.0, "idle")
    adapter.step(9.1)
    assert adapter.aggregator.build_observation(605.0)[0][49] == 0.0


@pytest.mark.parametrize("event", ["name call", "quiet noise"])
def test_other_sound_levels_end_with_the_next_state(adapter, event):
    if event == "name call":
        adapter.ingest_utterance(10.0, "모비야")
    else:
        adapter.ingest_audio_level(10.0, level=0.4)
    adapter.ingest_interaction_state(11.0, "speaking")
    if event == "name call":
        assert adapter.aggregator.build_observation(11.0)[0][49] == pytest.approx(0.42)
    adapter.ingest_interaction_state(15.0, "idle")
    assert adapter.aggregator.build_observation(600.0)[0][49] == 0.0


class Message(SimpleNamespace):
    """Stand-in for a ROS message: any nested field can be set."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = Message()
        setattr(self, name, value)
        return value


class RobotAction(Message):
    APPROACH = "approach"


@pytest.fixture
def node(monkeypatch):
    for name, cls in dict(
        String=Message, EmotionState=Message, Expression=Message, PointStamped=Message, RobotAction=RobotAction
    ).items():
        monkeypatch.setattr(node_module, name, cls, raising=False)
    publisher = lambda: SimpleNamespace(sent=[], publish=lambda msg: None)
    node = SimpleNamespace(
        now=10.0, pub_speed_limit=None, _last_expr_key=None, _last_action_type="",
        _last_emotion_key=None, _last_emotion_pub_sec=-10.0,
        pub_shadow=publisher(), pub_emotion=publisher(), pub_expression=publisher(), pub_action=publisher(),
    )
    for pub in (node.pub_expression, node.pub_action):
        pub.publish = pub.sent.append
    camera = SimpleNamespace(
        person_detected=True, frame_id="camera", position_xyz=(0.1, 0.0, 1.6), stamp=10.0,
        person_id="elder", face_emotion="neutral", qwen_action="none", valence=0.0,
    )
    emotion = SimpleNamespace(caution=0.0, env_familiarity=1.0, wm_surprise=0.0, intimacy=0.5)
    node.adapter = SimpleNamespace(
        shadow_mode=False, step=lambda now: node.cmd, aggregator=SimpleNamespace(camera=camera, emotion=emotion),
        tdmpc2_change=(0.0,) * 5,
    )
    node._publish_neck_and_distance = lambda cmd, now, stamp: None
    node._now_sec = lambda: node.now
    node.get_logger = lambda: SimpleNamespace(info=lambda text: None)
    node.get_clock = lambda: SimpleNamespace(now=lambda: SimpleNamespace(to_msg=lambda: None))
    return node


def test_face_and_action_are_sent_again_after_the_yield(node):
    def tick(yielded):
        node.cmd = RobotCommand(
            intent=HighLevelIntent.WAIT, stop_wheels=False, target_dist_m=1.0, target_bearing_rad=0.0,
            neck_yaw_rad=0.0, neck_pitch_rad=0.0, servo_torque_enable=True, expressiveness_gain=1.0,
            trigger_kanana_proactive=False, emergency_fall_alert=False, esp32_expression="neutral", robot_gesture="none", robot_gaze="hold",
            robot_action_type="approach", target_person_id="elder", yielded_to_fall_response=yielded,
        )
        CarePolicyNode._on_tick(node)
        return len(node.pub_expression.sent), len(node.pub_action.sent)

    assert tick(False) == (1, 1)
    assert tick(False) == (1, 1)      # unchanged: not repeated
    assert tick(True) == (1, 1)       # fall_response.py owns both topics
    assert tick(False) == (2, 2)      # same face and action as before the fall, sent again


def test_face_is_sent_again_when_the_fall_response_lets_go(node):
    ended = []
    node.adapter.end_fall = ended.append
    node.adapter.see_fall_face = lambda now: None
    node._last_expr_key = ("love", "none", "hold", "")
    CarePolicyNode._on_expression(node, SimpleNamespace(face="worried", gesture="none"))
    assert node._last_expr_key and not ended
    CarePolicyNode._on_expression(node, SimpleNamespace(face="neutral"))
    assert node._last_expr_key is None and ended == [10.0]


def _lean_in(adapter, person_id, start):
    """Stand at 1.1 m, then come to 0.45 m within 0.8 s, as the camera reports it at 5 Hz."""
    for i, z in enumerate([1.1] * 5 + [0.94, 0.78, 0.61, 0.45, 0.45]):
        person = dict(person_id=person_id, id_confidence=0.9, x=0.0, y=0.0, z=z, action="none", face_emotion="neutral")
        adapter.ingest_person_array(start + i * 0.2, "camera", [person])


def test_a_registered_person_leaning_in_stays_close(adapter):
    _lean_in(adapter, "ga_bin", 1.0)
    before = adapter.aggregator.get_person_memory("ga_bin")[0]
    for k in range(4):
        _lean_in(adapter, "ga_bin", 10.0 + 10 * k)
    assert adapter.aggregator.get_person_memory("ga_bin")[0] >= before


def test_a_guest_rushing_in_counts_once(adapter):
    _lean_in(adapter, "guest_1", 1.0)
    assert adapter.aggregator.person_memory["guest_1"]["negative_events"] == 1.0


def _face(adapter, now):
    """The face now. The exported test model has random weights, so its action is replaced by a calm one."""
    decode = node_module.decode_raw_action
    calm = lambda *args, **kwargs: replace(
        decode(*args, **kwargs), intent=HighLevelIntent.KEEP_DISTANCE_OBSERVE, expressiveness_gain=0.5)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(node_module, "decode_raw_action", calm)
        return adapter.step(now).esp32_expression


def _insult(adapter, start, times=3):
    adapter.ingest_person_array(start, "camera", [PERSON])
    before = adapter.aggregator.get_person_memory("elder")[0]
    for k in range(times):
        adapter.ingest_utterance(start + k, "바보야 꺼져")
    assert adapter.aggregator.get_person_memory("elder")[0] < before - 0.05
    return before


def _wait(adapter, start, seconds):
    for k in range(int(seconds * 5)):
        adapter.ingest_person_array(start + k * 0.2, "camera", [PERSON])
        adapter.step(start + k * 0.2)


def test_time_alone_does_not_end_the_sulk(adapter):
    before = _insult(adapter, 10.0)
    _wait(adapter, 14.0, 60)
    assert adapter.aggregator.get_person_memory("elder")[0] < before


@pytest.mark.parametrize("words", ["", "미안해", "미안해 이제 그만할게", "사랑해 모비야"])
def test_touch_or_kind_words_end_the_sulk(adapter, words):
    before = _insult(adapter, 10.0)
    if words:
        adapter.ingest_utterance(14.0, words)
    else:
        adapter.ingest_touch(14.0, part="head", gesture="tap")
    assert adapter.aggregator.get_person_memory("elder")[0] >= before
    assert adapter.aggregator.person_memory["elder"]["negative_events"] == 0.0
    assert _face(adapter, 14.1) in ("happy", "love", "excited", "wink")


@pytest.mark.parametrize("words", ["모비야", "미안하지만 조용히 해", "안 미안해", "오늘 날씨 어때", "미안해 이 바보야"])
def test_other_words_do_not_end_the_sulk(adapter, words):
    before = _insult(adapter, 10.0)
    adapter.ingest_utterance(14.0, words)
    assert adapter.aggregator.get_person_memory("elder")[0] < before


def test_a_tap_smiles_and_a_stroke_gives_hearts(adapter):
    _wait(adapter, 1.0, 2)
    def face(at, gesture):
        adapter.ingest_touch(at, part="head", gesture=gesture)
        return _face(adapter, at + 0.1)
    assert face(3.0, "tap") == "happy"
    _wait(adapter, 3.2, 12)
    assert face(16.0, "stroke") == "love"
    assert face(17.0, "tap") == "love"       # a tap in the middle of stroking
    _wait(adapter, 17.2, 12)
    assert face(30.0, "tap") == "happy"


def test_a_touch_ends_the_reaction_to_a_sound(adapter):
    _wait(adapter, 1.0, 2)
    adapter.ingest_audio_level(3.0, level=0.9)
    assert _face(adapter, 3.1) in ("confused", "surprised")
    adapter.ingest_touch(3.5, part="head", gesture="tap")
    assert _face(adapter, 3.6) == "happy"
    adapter.ingest_audio_level(4.0, level=0.9)       # the sound of the tap itself
    assert _face(adapter, 4.1) == "happy"
