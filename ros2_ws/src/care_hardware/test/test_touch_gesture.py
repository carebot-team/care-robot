from care_hardware.touch_gesture import TouchClassifier


def run_body(c, frames):
    out = []
    for t, e in frames:
        g = c.body_frame(e, t)
        if g:
            out.append(g)
    return out


def test_body_stroke_over_three_electrodes():
    c = TouchClassifier("body")
    out = run_body(c, [(0.0, 0b1), (0.15, 0b11), (0.3, 0b110), (0.45, 0b1100), (0.6, 0)])
    assert [g.gesture for g in out] == ["stroke"]
    assert out[0].start == 0.0 and abs(out[0].duration - 0.3) < 1e-9


def test_body_tap():
    out = run_body(TouchClassifier("body"), [(1.0, 0b100), (1.12, 0)])
    assert [(g.part, g.gesture) for g in out] == [("body", "tap")]


def test_body_hold_judged_while_still_touching_and_only_once():
    c = TouchClassifier("body", hold_s=1.2)
    out = run_body(c, [(t / 10, 0b10) for t in range(0, 20, 2)] + [(2.0, 0)])
    assert [g.gesture for g in out] == ["hold"]
    assert abs(out[0].duration - 1.2) < 1e-9


def test_body_release_by_timeout_when_release_frame_lost():
    c = TouchClassifier("body", release_timeout_s=0.5)
    c.body_frame(0b100, 0.0)
    assert c.tick(0.3) is None
    g = c.tick(0.6)  # 뗌 프레임 없이 500ms 넘음 → 0.0에 뗀 것으로 봄 → 톡
    assert g.gesture == "tap"
    assert not c.active


def test_middle_length_touch_gives_nothing():
    assert run_body(TouchClassifier("body"), [(0.0, 0b1), (0.2, 0b1), (0.7, 0)]) == []


def test_head_stroke_by_distance_and_tap():
    c = TouchClassifier("head", stroke_min_px=120)
    out = [c.head_frame(0, 100, 100, 0.0), c.head_frame(1, 180, 100, 0.05),
           c.head_frame(1, 240, 100, 0.1), c.head_frame(2, 250, 100, 0.15)]
    assert [g.gesture for g in out if g] == ["stroke"]
    out = [c.head_frame(0, 100, 100, 1.0), c.head_frame(2, 101, 100, 1.1)]
    assert [g.gesture for g in out if g] == ["tap"]
