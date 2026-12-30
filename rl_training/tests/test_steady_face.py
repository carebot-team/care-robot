"""The face must not flip back and forth, and looking down alone must not look like crying."""

import numpy as np
import pytest

from rl_training.common.safety_shield import SafetyShield
from rl_training.common.schema import CameraPerceptionPacket, HighLevelIntent, MicInteractionPacket, PolicyAction
from rl_training.common.state_aggregator import StateAggregator
from rl_training.ros2_bridge.care_policy_node import CryLimit, ExpressionReply, SteadyFace, UsualValence


def changes(faces):
    return sum(a != b for a, b in zip(faces, faces[1:]))


def face_for(action="none", emotion="neutral", sentiment=0.0):
    agg = StateAggregator()
    agg.update_camera(
        CameraPerceptionPacket(
            stamp=1.0, person_detected=True, num_people=1, person_id="elder", face_match_conf=0.9,
            rel_dist_m=1.2, face_emotion=emotion, qwen_action=action,
        )
    )
    agg.update_mic(MicInteractionPacket(stamp=1.0, utterance_sentiment=sentiment, since_last_chat_min=1.0))
    return SafetyShield().filter(PolicyAction(intent=HighLevelIntent.WAIT), agg).esp32_expression


@pytest.mark.parametrize("action", ["head_down", "cover_face"])
def test_looking_down_or_a_hidden_face_alone_keeps_the_usual_face(action):
    assert face_for(action) == "neutral"


@pytest.mark.parametrize("action", ["head_down", "cover_face"])
@pytest.mark.parametrize("kwargs", [{"emotion": "sad"}, {"sentiment": -0.4}])
def test_with_a_sad_sign_it_is_worried(action, kwargs):
    assert face_for(action, **kwargs) == "worried"


def test_a_sad_face_is_still_answered_with_sadness():
    assert face_for(emotion="sad") == "sad"


def test_a_waving_stranger_is_welcome_unless_alarmed():
    faces = []
    for caution in (0.68, 0.80):
        agg = StateAggregator()
        agg.update_camera(CameraPerceptionPacket(stamp=1.0, person_detected=True, num_people=1, rel_dist_m=1.2, qwen_action="wave"))
        agg.emotion.caution = caution
        faces.append(SafetyShield().filter(PolicyAction(intent=HighLevelIntent.WAIT), agg).esp32_expression)
    assert faces == ["excited", "worried"]


def test_frown_starts_at_065_and_stops_below_045():
    shield = SafetyShield()
    levels = [0.64, 0.65, 0.55, 0.45, 0.44, 0.60, 0.65]
    assert [shield._wary(c, shield.FROWN_CAUTION) for c in levels] == [False, True, True, True, False, False, True]


def test_usual_caution_noise_does_not_toggle_the_frown():
    shield = SafetyShield()
    noise = np.random.default_rng(0).uniform(-0.09, 0.09, 200)  # spread measured with an unknown person at 1.2 m
    assert changes([shield._wary(0.56 + n, shield.FROWN_CAUTION) for n in noise]) <= 1


def test_alternating_faces_are_held():
    steady = SteadyFace()
    shown = [steady.update(("happy", "worried")[tick % 2], tick * 0.1) for tick in range(120)]
    assert changes(shown) <= 1


def test_every_change_lasts_at_least_two_seconds():
    steady, rng = SteadyFace(), np.random.default_rng(1)
    shown = [steady.update(str(rng.choice(["happy", "worried", "confused"])), t * 0.1) for t in range(600)]
    at = [i for i, (a, b) in enumerate(zip(shown, shown[1:])) if a != b]
    assert all(b - a >= 19 for a, b in zip(at, at[1:]))


def test_reactions_are_not_late():
    steady = SteadyFace()
    for tick in range(30):
        steady.update("neutral", tick * 0.1)
    assert steady.update("happy", 3.0) == "happy"
    assert steady.update("surprised", 3.1) == "surprised"  # does not wait for the hold


def test_a_touch_does_not_wait_for_the_hold():
    steady = SteadyFace()
    steady.update("worried", 0.0)
    assert steady.update("love", 0.1) == "worried"
    steady.release()
    assert steady.update("love", 0.2) == "love"
    assert steady.update("worried", 0.3) == "love"  # only one change is let through


def test_a_usual_face_read_as_negative_becomes_zero():
    usual, rng = UsualValence(), np.random.default_rng(0)
    for _ in range(100):
        last = usual.update("elder", -0.35 + rng.uniform(-0.2, 0.12), neutral=True)  # measured on a neutral face
    assert abs(last) < 0.35
    assert abs(usual.update("elder", -0.37, neutral=False)) < 0.1
    assert usual.update("elder", -0.55, neutral=False) > -0.4  # the lowest neutral reading is not sadness
    assert usual.update("elder", -0.85, neutral=False) <= SafetyShield.CRY_VALENCE
    assert usual.update("elder", -1.0, neutral=False) == -1.0
    assert usual.update("guest", -0.35, neutral=False) == -0.35  # learned per person


def test_a_sad_face_does_not_become_the_usual_face():
    usual = UsualValence()
    for _ in range(200):
        usual.update("elder", -0.9, neutral=False)
    assert usual.update("elder", -0.9, neutral=False) == -0.9


def test_a_hidden_face_does_not_change_the_usual_face():
    usual = UsualValence()
    for _ in range(50):
        usual.update("elder", -0.35, neutral=True)
        assert usual.update("elder", 0.0, neutral=True) == 0.0
    assert abs(usual.update("elder", -0.35, neutral=False)) < 0.01


def test_crying_stops_after_four_seconds():
    limit = CryLimit()
    shown = [limit.update("cry", t * 0.1) for t in range(200)]
    assert shown[:40] == ["cry"] * 40 and set(shown[40:]) == {"sad"}
    assert limit.update("happy", 20.0) == "happy"
    assert limit.update("cry", 30.0) == "cry"


@pytest.mark.parametrize("valence, face", [(-0.6, "sad"), (-0.7, "cry")])
def test_cry_threshold(valence, face):
    agg = StateAggregator()
    agg.update_camera(CameraPerceptionPacket(
        stamp=1.0, person_detected=True, num_people=1, person_id="elder", face_match_conf=0.9,
        rel_dist_m=1.2, face_emotion="sad", valence=valence))
    assert SafetyShield().filter(PolicyAction(intent=HighLevelIntent.WAIT), agg).esp32_expression == face


def test_a_new_expression_gets_one_short_reply():
    reply = ExpressionReply()
    faces = [reply.update("contempt", "neutral", t * 0.1) for t in range(200)]
    assert faces[:40] == ["confused"] * 40 and set(faces[40:]) == {"neutral"}
    assert reply.update("surprised", "neutral", 20.0) == "surprised"
    assert reply.update("surprised", "worried", 20.1) == "worried"   # a stronger face is kept
    assert reply.update("surprised", "neutral", 23.0) == "neutral"


def test_a_flickering_expression_is_not_answered_again_at_once():
    reply = ExpressionReply()
    seen = ["surprised" if (t // 5) % 2 == 0 else "neutral" for t in range(90)]
    faces = [reply.update(e, "neutral", t * 0.1) for t, e in enumerate(seen)]
    assert faces.count("surprised") == 25
