from care_emotion.touch_rules import RULES, RulePolicy

FACES = {"neutral", "happy", "worried", "sad", "surprised", "angry", "sleepy", "wink", "love",
         "playful", "silly", "smirk", "cry", "working_hard", "excited", "confused", "cool"}
GESTURES = {"none", "nod", "shake", "wave", "flap", "droop"}


def test_rules_use_known_faces_and_gestures():
    for r in RULES.values():
        assert r.face in FACES and r.gesture in GESTURES


def test_stroke_love_then_back_to_neutral():
    p = RulePolicy()
    r = p.react(("touch", "body", "stroke"), 0.0)
    assert (r.face, r.gesture) == ("love", "flap")
    assert p.idle(5.9) is None
    assert p.idle(6.0).face == "neutral"
    assert p.idle(7.0) is None


def test_touch_smiles_and_stroke_shows_hearts():
    for part in ("head", "body"):
        assert RulePolicy().react(("touch", part, "tap"), 0.0).face == "happy"
        assert RulePolicy().react(("touch", part, "hold"), 0.0).face == "happy"
        assert RulePolicy().react(("touch", part, "stroke"), 0.0).face == "love"


def test_lift_surprised_tilt_worried():
    p = RulePolicy()
    assert p.react(("body", "lifted"), 1.0).face == "surprised"
    assert p.react(("body", "tilted"), 2.0).face == "worried"
    assert p.react(("body", "put_down"), 3.0).face == "neutral"


def test_three_strokes_in_a_row_flap_and_last_longer():
    p = RulePolicy()
    got = [p.react(("touch", "head", "stroke"), t) for t in (0.0, 4.0, 8.0)]
    assert [(r.face, r.gesture, r.hold_s) for r in got] == [
        ("love", "nod", 6.0), ("love", "nod", 6.0), ("love", "flap", 8.0)]
    p2 = RulePolicy()
    got = [p2.react(("touch", "head", "stroke"), t).gesture for t in (0.0, 20.0, 40.0)]
    assert got == ["nod", "nod", "nod"]


def test_same_face_without_gesture_is_not_resent_but_extends_time():
    p = RulePolicy()
    assert p.react(("touch", "body", "hold"), 0.0).face == "happy"
    assert p.react(("touch", "body", "hold"), 5.0) is None
    assert p.idle(10.0) is None
    assert p.idle(11.0).face == "neutral"


def test_unknown_event_ignored():
    assert RulePolicy().react(("touch", "tail", "tap"), 0.0) is None
