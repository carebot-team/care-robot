"""여러 명이 보일 때 번호, 낙상, 얼굴을 사람마다 따로 보는지 시험한다. 카메라, 모델, ROS는 쓰지 않는다."""

import math
from pathlib import Path
import random
import sys
from types import ModuleType, SimpleNamespace

import pytest

from care_perception.fall_watch import CONFIRMED, FallWatch, fallen_angle
from care_perception.people_views import PeopleViews, PersonView, match_bodies

np = pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "AI/orin"))
from person_mot import PersonMot, drop_duplicates  # noqa: E402

ORIN = Path(__file__).resolve().parents[4] / "AI/orin"
W, H = 640, 480
RED, BLUE, NAVY = (0.0, 0.0, 200.0), (200.0, 0.0, 0.0), (60.0, 30.0, 30.0)


# ---------- 처음 보는 얼굴 ----------
def looks(view, scene, seconds, start=0.0):
    """scene(t) → (닮은 정도, 얼굴 찾기 점수) 또는 None(얼굴 안 보임). 처음 보는 분이 된 시각. 안 되면 None"""
    for i in range(round(seconds * 10)):
        face = scene(i / 10)
        if face and view.look(*face, start + i / 10):
            return i / 10
    return None


def test_moving_stranger_is_noticed():
    """사람은 가만히 서 있지 않는다. 절반은 고개를 돌리거나 얼굴이 흐려도 6초 안에 알아챈다."""
    assert looks(PersonView(), lambda t: (0.12, 0.94), 5) < 3.0                                # 가만히 보고 계실 때
    turning = lambda t: (0.12, 0.94) if t % 2 < 1 else (0.22, 0.75) if t % 2 < 1.5 else None
    assert looks(PersonView(), turning, 10) < 6.0
    wavering = lambda t: (0.34, 0.93) if t % 1 < 0.5 else (0.15, 0.92)                         # 닮은 정도가 오락가락할 때
    assert looks(PersonView(), wavering, 10) < 6.0


def test_someone_known_is_not_a_stranger():
    view = PersonView()
    glancing = lambda t: (0.70, 0.94) if t % 3 < 0.5 else (0.25, 0.90) if t % 3 < 2 else None      # 아는 분이 두리번거릴 때
    assert looks(view, glancing, 60) is None and not view.is_stranger()
    assert looks(view, lambda t: (0.20, 0.80), 60, 100.0) is None                             # 가리거나 옆얼굴일 때
    assert looks(view, lambda t: (0.12, 0.94), 5, 200.0) is not None                          # 그러다 다른 분으로 바뀌면
    view.look(0.70, 0.94, 300.0)                                                                # 아는 분이 돌아오면 바로 잊는다
    assert not view.is_stranger()


# ---------- 옷 (사람이 바뀐 것 같다는 신호로만) ----------
def wearing(number, top, bottom=NAVY):
    return {**track(number, 320), "head": None, "colors": [top, bottom]}


def known_in_red():
    """빨간 옷을 입은 아는 분의 얼굴을 한 번 본 뒤의 PeopleViews"""
    views = PeopleViews()
    views.update(0.0, [face(320)], [wearing(1, RED)])
    views.main.look(0.70, 0.94, 0.0)
    return views


def sees(views, start, seconds, faces, tracks):
    for i in range(round(seconds * 10) + 1):
        views.update(start + i / 10, faces, tracks)
    return views.main.swapped


def test_other_clothes_on_another_body_pause_the_name():
    assert sees(known_in_red(), 0.5, 1, [], [wearing(2, BLUE)])                # 얼굴이 안 보여도
    views = known_in_red()
    assert sees(views, 0.5, 1, [face(320)], [wearing(2, BLUE)])                # 옆얼굴이나 마스크여도
    views.main.look(0.20, 0.80, 2.0)
    assert views.main.swapped
    views.main.look(0.70, 0.94, 2.1)                                           # 겉옷을 벗고 온 아는 분이면 얼굴로 바로 풀린다
    assert not views.main.swapped and not sees(views, 2.2, 5, [], [wearing(2, BLUE)])


def test_clothes_alone_never_pause_the_name():
    assert not sees(known_in_red(), 0.5, 5, [], [wearing(1, BLUE)])            # 팔짱을 끼거나 얼굴을 가려 색만 바뀜
    assert not sees(known_in_red(), 0.5, 5, [], [wearing(2, (20.0, 30.0, 170.0))])     # 번호만 바뀜, 조금 어두워짐
    assert not sees(known_in_red(), 0.5, 5, [], [wearing(2, None, None)])      # 옷이 안 보임
    assert not sees(known_in_red(), 0.5, 0.3, [], [wearing(2, BLUE)])          # 스쳐 지나감
    assert not sees(known_in_red(), 0.5, 5, [], [wearing(1, RED), wearing(2, BLUE)])   # 옆에 다른 분이 같이 있음
    assert not PersonView().is_stranger() and not known_in_red().main.is_stranger()


# ---------- 번호 ----------
def body(x, z=2.0, color=RED, score=0.9, width=100.0):
    return {"box": (x - width / 2, 100.0, x + width / 2, 460.0), "score": score, "position": ((x - 320) * z / 600, 0.0, z),
            "colors": (color, NAVY)}


def follow(mot, scene, seconds, start=0.0):
    """scene(t) → body 목록. 마지막 번호 목록을 돌려준다."""
    result = []
    for i in range(round(seconds * 15)):
        t = start + i / 15
        result = mot.update(t, scene(t - start), W)
    return [track and track.number for track in result]


def test_numbers_stay_when_two_people_cross():
    mot = PersonMot()
    first = follow(mot, lambda t: [body(100, 2.0, RED), body(540, 2.8, BLUE)], 1)
    after = follow(mot, lambda t: [body(100 + 88 * t, 2.0, RED), *([] if abs(t - 2.5) < 0.4 else [body(540 - 88 * t, 2.8, BLUE)])], 5, 1)
    assert first == after and None not in first


def test_new_person_entering_where_someone_left_gets_a_new_number():
    mot = PersonMot()
    follow(mot, lambda t: [body(200), body(min(630, 500 + 65 * t), color=BLUE)], 2)
    follow(mot, lambda t: [body(200)], 1, 2)
    numbers = follow(mot, lambda t: [body(200), body(600, color=NAVY)], 1, 3)
    assert numbers[0] == 1 and numbers[1] not in (1, 2, None)


def test_one_person_seen_as_two_boxes_is_one():
    points = np.zeros((17, 3), np.float32)
    points[:13] = [(300 + 5 * i, 120 + 15 * i, 0.9) for i in range(13)]
    whole = {"box": np.array([280, 100, 380, 460]), "keypoints": points, "score": 0.9}
    upper = {"box": np.array([285, 100, 378, 300]), "keypoints": points + [1, 1, 0], "score": 0.6}
    other = {"box": np.array([290, 105, 385, 455]), "keypoints": points + [60, 40, 0], "score": 0.8}
    assert drop_duplicates([upper, whole, other]) == [whole, other]


# ---------- 낙상 ----------
@pytest.fixture
def camera(monkeypatch):
    """서 있거나 누운 사람들의 관절을 실제 낙상 코드에 넣는다. TensorRT 추론만 가짜다."""
    pytest.importorskip("cv2")
    seen, now = [], [100.0]
    pose = ModuleType("pose_tensorrt_test")
    pose.DEFAULT_ENGINE = "none"
    pose.TensorRTPose = lambda path: SimpleNamespace(infer=lambda x: None, close=lambda: None)
    pose.letterbox = lambda image: (None, 1.0, 0, 0)
    pose.decode_pose = lambda *args: list(seen)
    pose.draw_pose = lambda image, detections, threshold: image.copy()
    monkeypatch.setitem(sys.modules, "pose_tensorrt_test", pose)
    monkeypatch.delitem(sys.modules, "pose_fall_runtime", raising=False)
    import pose_fall_runtime

    monkeypatch.setattr(pose_fall_runtime, "time", SimpleNamespace(monotonic=lambda: now[0], perf_counter=lambda: 0.0))
    processor = pose_fall_runtime.FallPoseProcessor(warmup=0)
    noise, watches, events = random.Random(0), {}, []
    lens = SimpleNamespace(fx=600.0, fy=600.0, ppx=320.0, ppy=240.0)

    def person(x, foot, height, lie, z):
        """lie: 0은 서기, 1은 눕기. x와 foot은 발의 자리"""
        turn = lie * math.pi / 2

        def at(part):
            return x + height * part * math.sin(turn), foot - height * (part * math.cos(turn) + 0.06)

        points = np.zeros((17, 3), np.float32)
        for index, part in ((0, 0.95), (1, 0.95), (2, 0.95), (5, 0.8), (6, 0.8), (11, 0.5), (12, 0.5), (13, 0.25), (14, 0.25)):
            points[index] = (*at(part), 0.9)
        xs, ys, pad = (x, at(0.95)[0]), (foot, at(0.95)[1]), height * 0.14
        box = np.clip([min(xs) - pad, min(ys) - pad * 0.6, max(xs) + pad, max(ys) + 2], 0, [W - 1, H - 1] * 2).astype(np.float32)
        return {"box": box, "keypoints": points, "score": 0.9, "z": z}

    def see(people, seconds):
        for i in range(round(seconds * 15)):
            now[0] += 1 / 15
            seen[:] = [person(x + noise.gauss(0, 2), foot + noise.gauss(0, 2), height, lie(i / 15), z)
                       for x, foot, height, lie, z in people]
            depth = np.zeros((H, W), np.uint16)
            for item in sorted(seen, key=lambda item: -item["z"]):
                x1, y1, x2, y2 = item["box"].astype(int)
                depth[y1:y2 + 1, x1:x2 + 1] = int(item["z"] * 1000)
            _, status = processor.process_bgr(np.zeros((H, W, 3), np.uint8), depth_image=depth, depth_scale=0.001,
                                              depth_intrinsics=lens)
            for one in status["persons"]:
                watch = watches.setdefault(one["key"], FallWatch(processor.tracker.fall_hold_seconds))
                events.extend((one["id"], level, confidence) for level, confidence in watch.step(one, now[0])[0])
        return status

    return SimpleNamespace(see=see, confirmed=lambda: [(who, sure) for who, level, sure in events if level == CONFIRMED])


def standing(t):
    return 0.0


def falling(t):
    return min(1.0, t / 0.5)


def test_fall_is_reported_while_someone_else_stands(camera):
    """예전에는 두 명이 보이면 빠른 낙상을 보지 않았다."""
    status = camera.see([(150, 440, 330, standing, 2.0), (380, 420, 250, standing, 2.3)], 3)
    fallen = status["persons"][1]["id"]
    camera.see([(150, 440, 330, standing, 2.0), (380, 420, 250, falling, 2.3)], 4)
    assert camera.confirmed() == [(fallen, 1.0)]


def test_two_people_standing_or_crossing_is_not_a_fall(camera):
    camera.see([(150, 440, 330, standing, 2.0), (420, 420, 300, standing, 2.3)], 5)
    for step in range(40):
        camera.see([(150 + 7 * step, 440, 330, standing, 2.0), (420 - 7 * step, 420, 300, standing, 2.6)], 0.1)
    assert camera.confirmed() == []


def test_posture_of_the_fallen_person_is_kept_until_the_end():
    """안부에 대답이 없을 때 아직 누워 있는지 알아야 가족에게 알린다."""
    helper, fallen = {"key": 1, "torso_angle": 5.0}, {"key": 2, "torso_angle": 85.0}
    assert fallen_angle([helper, fallen], 2) == 85.0
    assert fallen_angle([helper, dict(fallen, torso_angle=None)], 2) is None   # 가려짐. 서 있는 사람 것을 보내지 않는다
    assert fallen_angle([helper, dict(fallen, key=9)], 2) == 85.0              # 번호가 새로 바뀜
    assert fallen_angle([helper], 2) is None
    assert fallen_angle([helper, fallen], None) is None


# ---------- 얼굴 ----------
def face(x, width=60.0, width_m=0.15):
    return {"box": (x - width / 2, 100.0, width, width * 1.2), "width_m": width_m}


def track(number, x, age=9.0, mixed_ago=999.0):
    return {"id": number, "box": [x - 80, 80, x + 80, 470], "head": [x, 135], "position": [0.0, 0.0, 2.0], "age": age,
            "mixed_ago": mixed_ago}


def look(views, now, faces, tracks, seconds=0.2):
    """5Hz로 seconds초 동안 같은 장면을 본다."""
    for i in range(round(seconds * 5)):
        seen = views.update(now + i / 5, faces, tracks)
    return seen


def test_faces_go_to_their_own_bodies():
    bodies = match_bodies([face(200), face(450)], [track(7, 455), track(3, 195)])
    assert [b["id"] for b in bodies] == [3, 7]


def test_each_person_keeps_a_record_and_the_main_one_comes_first():
    views = PeopleViews()
    seen = look(views, 0, [face(200, 70), face(450)], [track(1, 200), track(2, 450)], 2)
    assert [view.number for view, _ in seen] == [1, 2]
    left = views.main
    look(views, 2, [face(450)], [track(1, 200), track(2, 450)], 1)       # 대표가 잠깐 고개를 돌림
    assert views.main is left
    look(views, 3, [face(450)], [track(1, 200), track(2, 450)], 1.4)     # 계속 안 보면 보는 사람이 대표
    assert views.main.number == 2 and left in views.others


def test_closer_person_becomes_main_only_after_a_while():
    views, tracks = PeopleViews(), [track(1, 200), track(2, 450)]
    look(views, 0, [face(200), face(450)], tracks, 2)
    first = views.main
    other = 450 if first.number == 1 else 200
    near = [face(200, 90 if other == 200 else 60), face(450, 90 if other == 450 else 60)]
    look(views, 2, near, tracks, 1)
    assert views.main is first
    look(views, 3, near, tracks, 1)
    assert views.main is not first


def test_face_without_a_body_or_of_wrong_size_is_not_a_person():
    """벽에 걸린 사진이나 TV 속 얼굴."""
    views = PeopleViews()
    seen = look(views, 0, [face(200), face(450, 50), face(560, 50, width_m=0.05)], [track(1, 200), track(2, 560)], 3)
    assert len(seen) == 1


def test_without_numbers_only_the_biggest_face_is_used():
    views = PeopleViews()
    for i in range(20):
        seen = views.update(i / 5, [face(200)] if i % 4 else [], [])
        assert len(seen) == 1 and (seen[0][1] is not None) == bool(i % 4)


def named(user_id):
    return {"user_id": user_id, "matched": True, "score": 0.7}


def test_name_follows_the_face_after_numbers_are_swapped():
    views = PeopleViews()
    look(views, 0, [face(200, 70), face(450)], [track(1, 200), track(2, 450)], 2)
    a, b = views.main, views.others[0]
    for _ in range(5):
        a.vote(named("a"))
        b.vote(named("b"))
    look(views, 2, [face(200, 70), face(450)], [track(2, 200, mixed_ago=0.1), track(1, 450, mixed_ago=0.1)])
    wrong = next(view for view in (a, b) if view.number == 2)
    before = wrong.votes.stable["user_id"]
    wrong.vote(named("b" if before == "a" else "a"))
    assert wrong.votes.stable["user_id"] == before                         # 한 번은 잘못 봤을 수 있다
    wrong.vote(named("b" if before == "a" else "a"))
    assert wrong.votes.stable is None


def test_usual_expression_comes_back_with_the_person():
    views = PeopleViews()
    look(views, 0, [face(200, 70), face(450)], [track(1, 200), track(2, 450)], 2)
    b = views.others[0]
    for _ in range(5):
        b.vote(named("b"))
    views.remember(b)
    usual = b.baseline
    look(views, 2, [face(200, 70)], [track(1, 200)], 4)
    look(views, 6, [face(200, 70), face(450)], [track(1, 200), track(5, 450)], 2)
    again = views.others[0]
    assert again is not b
    for _ in range(5):
        again.vote(named("b"))
    views.remember(again)
    assert again.baseline is usual
