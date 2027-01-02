"""보이는 사람마다 얼굴 ID·표정·Gemma 판단을 따로 모은다. ROS 없이 시험할 수 있다.

realsense_fall이 몸에 붙인 번호(/perception/tracks, AI/orin/person_mot.py)에 같은 프레임의 얼굴을 묶는다.
대표 한 사람(main)은 늘 있다. 대화·감정 노드는 목록의 첫 사람인 대표를 본다.
번호를 받지 못했거나 한 명뿐이면 예전처럼 대표 한 사람만 본다.
"""

from collections import deque
import math

from care_perception.people_utils import (
    CLEAR_DETECT_SCORE, CLEAR_FACE_SCORE, JUDGMENT_KEEP, CoverEnd, FaceBaseline, FaceDisplay, FaceVote, IdentityVote,
)

MAX_PEOPLE = 3
SAME_FACE_S = 0.6         # 번호가 바뀌거나 끊겨도 이 안에 같은 자리에 있는 얼굴은 같은 사람
SAME_FACE_IOU = 0.3
TURNED_AWAY_S = 1.5       # 대표가 이만큼 얼굴을 안 보이면 얼굴이 보이는 사람을 대표로
CLOSER = 1.5              # 다른 사람 얼굴이 대표보다 이만큼 넓은 것이
CLOSER_S = 1.5            # 이만큼 이어지면 대표를 바꾼다
NEW_PERSON_S = 1.0        # 번호가 이만큼 이어져야 다른 사람으로 인정
FACE_WIDTH_M = (0.09, 0.25)   # 사진·TV 속 얼굴을 사람으로 세지 않게
GONE_S = 1.0              # 대표가 아닌 사람이 이만큼 안 보이면 나간 것으로 본다
FORGET_S = 3.0
NOWHERE = (math.nan, math.nan, math.nan)
# 등록된 누구와도 닮지 않은 또렷한 얼굴이 이만큼 쌓이면 처음 보는 분이다. 가만히 서 계시지 않으니 LOOK_S마다 보고,
# 고개를 돌리거나 얼굴이 흐린 동안은 세지도 지우지도 않는다. 아는 얼굴(0.45 이상, 보일 때 0.6~0.88)이 한 번이라도 보이면 처음부터 다시 센다
STRANGER_LIKENESS, LOOK_S, STRANGER_LOOKS = 0.30, 0.3, 8
# 옷은 사람이 바뀐 것 같다는 신호로만 쓴다. 몸 번호가 바뀌고 옷 색(0~255)도 이만큼 다른 것이 이어지면 아는 얼굴이 다시 보일 때까지
# 이름을 부르지 않는다. 번호가 그대로면 보지 않는다 (팔짱을 끼거나 얼굴을 가리면 팔이 몸통을 가려 색이 바뀐다)
OTHER_CLOTHES, OTHER_CLOTHES_S = 80.0, 0.5


class PersonView:
    """한 사람의 기록."""

    def __init__(self):
        self.number = None               # 얼굴을 마지막으로 본 몸의 번호
        self.votes, self.last_vote_at = IdentityVote(), float("-inf")
        self.baseline, self.display = FaceBaseline(), FaceDisplay()
        self.face_vote, self.face_label = FaceVote(), ""
        self.cover_end = CoverEnd()
        self.likeness, self.known_at = None, float("-inf")   # 등록된 얼굴과 닮은 정도, 아는 얼굴로 마지막으로 보인 시각
        self.strange, self.looked_at = 0, float("-inf")      # 아무도 닮지 않은 또렷한 얼굴을 본 횟수, 마지막으로 본 시각
        self.body_clothes = None         # 지금 몸의 (번호, (윗옷, 바지 색))
        self.known_clothes = None        # 아는 얼굴이 보였을 때의 (번호, (윗옷, 바지 색))
        self.other_since, self.swapped = None, False         # 다른 옷이 보이기 시작한 시각, 사람이 바뀐 것 같은지
        self.judgments = deque(maxlen=JUDGMENT_KEEP)
        self.present_at = float("-inf")  # 사람이 있다고 마지막으로 확인한 시각 (얼굴 또는 Gemma 다수결)
        self.face_box, self.face_at = None, float("-inf")
        self.body_box, self.body_at = None, float("-inf")
        self.position = NOWHERE
        self.doubt = False               # 번호가 다른 사람과 바뀌었을 수 있다
        self.others_face = 0             # 그때부터 이어서 나온 다른 얼굴

    def vote(self, raw):
        """얼굴 ID 한 표. 번호가 바뀌었을 수 있을 때 다른 얼굴이 두 번 이어지면 전의 이름을 바로 버린다."""
        before = self.votes.stable
        if self.doubt and before and before["matched"] and raw.get("score") is not None:
            if raw["matched"] and raw["user_id"] == before["user_id"]:
                self.doubt, self.others_face = False, 0
            else:
                self.others_face += 1
                if self.others_face >= 2:
                    self.votes.clear()
                    self.doubt, self.others_face = False, 0
        return self.votes.add(raw)

    def look(self, likeness, detected, now):
        """얼굴 한 장의 닮은 정도를 센다. 이번에 처음 보는 분이 됐으면 True"""
        if likeness >= CLEAR_FACE_SCORE:
            self.strange = 0
            self.known_clothes, self.other_since, self.swapped = self.body_clothes, None, False
        elif now - self.looked_at >= LOOK_S and likeness < STRANGER_LIKENESS and detected >= CLEAR_DETECT_SCORE:
            self.looked_at = now
            self.strange += 1
            return self.strange == STRANGER_LOOKS
        return False

    def is_stranger(self):
        return self.strange >= STRANGER_LOOKS

    def see_clothes(self, track, now):
        """이 자리에 보이는 몸의 옷을 본다 (안 보이면 None)."""
        self.body_clothes = track and (track["id"], track.get("colors") or (None, None))
        if track is None or self.known_clothes is None or self.swapped:
            return
        number, before = self.known_clothes
        if track["id"] == number or not other_clothes(before, self.body_clothes[1]):
            self.other_since = None
        elif self.other_since is None:
            self.other_since = now
        elif now - self.other_since >= OTHER_CLOTHES_S:
            self.swapped = True

    def seen_at(self):
        return max(self.face_at, self.body_at)


def other_clothes(before, now):
    """윗옷이나 바지 색이 확 다르면 True. 안 보이는 쪽은 비교하지 않는다."""
    return any(a and b and max(abs(x - y) for x, y in zip(a, b)) >= OTHER_CLOTHES for a, b in zip(before, now))


def face_iou(a, b):
    """(x, y, 너비, 높이) 상자 둘이 겹친 정도."""
    width = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    height = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    return width * height / (a[2] * a[3] + b[2] * b[3] - width * height)


def area(face):
    return face["box"][2] * face["box"][3]


def match_bodies(faces, tracks):
    """얼굴마다 그 얼굴의 몸(없으면 None). 몸의 눈·코·귀 위치와 얼굴 가운데가 가까운 것부터 묶는다."""
    pairs = []
    for i, face in enumerate(faces):
        x, y, w, h = face["box"]
        u, v = x + w / 2, y + h / 2
        for j, track in enumerate(tracks):
            if track["head"]:
                off = math.dist((u, v), track["head"]) / max(w, h, 1.0)
            else:
                x1, y1, x2, y2 = track["box"]
                off = 0.7 if x1 <= u <= x2 and y1 <= v <= y1 + 0.45 * (y2 - y1) else math.inf
            if off <= 0.7:
                pairs.append((off, i, j))
    result, used = [None] * len(faces), set()
    for _, i, j in sorted(pairs):
        if result[i] is None and j not in used:
            result[i] = tracks[j]
            used.add(j)
    return result


class PeopleViews:
    def __init__(self):
        self.main = PersonView()
        self.others = []
        self.closer, self.closer_since = None, None
        self.baselines = {}              # 등록된 사람의 평소 표정. 나갔다 와도 이어 쓴다

    def update(self, now, faces, tracks=()):
        """faces: {"box": (x, y, 너비, 높이), "width_m": 실제 너비 또는 None} 목록.

        [(PersonView, 얼굴 또는 None)]을 돌려준다. 대표가 늘 맨 앞이다.
        """
        bodies = match_bodies(faces, tracks)
        visible = {track["id"]: track for track in tracks}
        free = sorted(range(len(faces)), key=lambda i: -area(faces[i]))
        got = {}

        def give(view, i):
            number = bodies[i]["id"] if bodies[i] else None
            if number is not None:
                if view.number not in (None, number):
                    view.doubt = True
                view.number = number
            view.face_box, view.face_at = faces[i]["box"], now
            got[view] = faces[i]
            free.remove(i)

        views = [self.main, *self.others]
        for view in views:                                       # 1) 같은 번호
            same = next((i for i in free if bodies[i] and bodies[i]["id"] == view.number), None)
            if same is not None:
                give(view, same)
        for view in views:                                       # 2) 번호가 끊겨도 같은 자리의 얼굴
            if view in got or now - view.face_at > SAME_FACE_S:
                continue
            near = [i for i in free if (bodies[i] is None or view.number not in visible)
                    and face_iou(faces[i]["box"], view.face_box) >= SAME_FACE_IOU]
            if near:
                give(view, max(near, key=lambda i: face_iou(faces[i]["box"], view.face_box)))
        self._find_main(now, faces, free, got, visible, give)    # 3) 대표가 안 보이면
        for i in list(free):                                     # 4) 새로 온 사람
            if len(self.others) + 1 >= MAX_PEOPLE:
                break
            if self._is_person(faces[i], bodies[i]) or (self.main in got and area(faces[i]) >= CLOSER * area(got[self.main])):
                view = PersonView()
                self.others.append(view)
                give(view, i)
        self._follow_closer(now, got)

        owned = {view.number for view in [self.main, *self.others]}
        unowned = [track for track in tracks if track["id"] not in owned]
        for view in [self.main, *self.others]:
            track = visible.get(view.number)
            # 대표의 몸이 사라지고 얼굴 모를 몸 하나만 있으면 그 사람이 대표 자리에 온 것일 수 있다
            view.see_clothes(track or (unowned[0] if view is self.main and len(tracks) == len(unowned) == 1 else None), now)
            if track is None:
                continue
            if now - track["mixed_ago"] > view.face_at:
                view.number = None                               # 얼굴을 못 본 사이에 번호가 바뀌었을 수 있다
                continue
            if track["mixed_ago"] <= 0.5:
                view.doubt = True
            view.body_box, view.body_at = track["box"], now
            view.position = tuple(track["position"] or NOWHERE)
        self.others = [view for view in self.others if now - view.seen_at() <= FORGET_S]
        return [(view, got.get(view)) for view in [self.main, *self.others]
                if view is self.main or now - view.seen_at() <= GONE_S]

    def _find_main(self, now, faces, free, got, visible, give):
        if self.main in got:
            return
        track = visible.get(self.main.number)
        if track is not None:
            x1, y1, x2, y2 = track["box"]
            own = [i for i in free if x1 <= faces[i]["box"][0] + faces[i]["box"][2] / 2 <= x2
                   and y1 <= faces[i]["box"][1] + faces[i]["box"][3] / 2 <= y2
                   and not any(t is not track and t["head"] and math.dist(
                       t["head"], (faces[i]["box"][0] + faces[i]["box"][2] / 2, faces[i]["box"][1] + faces[i]["box"][3] / 2)
                   ) < faces[i]["box"][2] for t in visible.values())]
            if own:                                              # 몸과 얼굴 위치가 조금 어긋났을 뿐이다
                give(self.main, own[0])
                return
            if now - self.main.face_at <= TURNED_AWAY_S:
                return
        faced = [view for view in self.others if view in got]
        if faced:
            self._switch(max(faced, key=lambda view: area(got[view])))
        elif free:
            if track is not None:                                # 대표는 뒤돌아 있고 다른 사람이 이쪽을 본다
                view = PersonView()
                self.others.append(view)
                self._switch(view)
            give(self.main, free[0])

    def _switch(self, view):
        self.others.remove(view)
        if self.main.seen_at() > float("-inf"):
            self.others.insert(0, self.main)
            del self.others[MAX_PEOPLE - 1:]
        self.main, self.closer = view, None

    def _follow_closer(self, now, got):
        faced = [view for view in self.others if view in got]
        biggest = max(faced, key=lambda view: area(got[view]), default=None)
        if biggest is None or self.main not in got or area(got[biggest]) < CLOSER * area(got[self.main]):
            self.closer = None
        elif biggest is not self.closer:
            self.closer, self.closer_since = biggest, now
        elif now - self.closer_since >= CLOSER_S:
            self._switch(biggest)

    @staticmethod
    def _is_person(face, body):
        if body is None or body["age"] < NEW_PERSON_S:
            return False
        return face["width_m"] is None or FACE_WIDTH_M[0] <= face["width_m"] <= FACE_WIDTH_M[1]

    def remember(self, view):
        """등록된 사람으로 확인되면 전에 재 둔 그 사람의 평소 표정을 이어 쓴다."""
        stable = view.votes.stable
        if not stable or not stable["matched"]:
            return
        before = self.baselines.get(stable["user_id"])
        if before is None:
            if any(kept is view.baseline for kept in self.baselines.values()):
                view.baseline = FaceBaseline()                   # 이 자리에 있던 다른 사람의 평소 표정이다
            self.baselines[stable["user_id"]] = view.baseline
        elif before is not view.baseline and not any(
                other.baseline is before for other in [self.main, *self.others] if other is not view):
            view.baseline = before
