"""여러 사람 추적 (MOT). YOLO가 찾은 상자에 사람마다 번호를 붙여 프레임 사이를 잇는다. 모델을 더 쓰지 않는다.

ByteTrack처럼 점수가 높은 상자를 먼저 잇고, 남은 사람은 점수가 낮은 상자(가려지거나 흐린 사람)로 잇는다.
Depth 위치를 알면 앞뒤로 떨어진 사람끼리는 상자가 겹쳐도 잇지 않는다.
얼굴은 보지 않는다. 번호와 이름을 묶는 것은 people_tracker가 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import count
import math

HIGH_SCORE = 0.5        # 이보다 낮은 상자는 이미 있는 사람을 잇는 데만 쓴다
LOST_S = 2.3            # 안 보여도 이만큼은 같은 번호로 기다린다 (낙상 기록을 지우는 missing_reset 2.0초보다 길게)
TENTATIVE_LOST_S = 0.4  # 아직 확인되지 않은 번호는 금방 버린다
CONFIRM_HITS = 5        # 다른 사람이 있을 때 새 번호를 사람으로 인정하는 횟수 (15fps에서 약 0.3초)
MIN_IOU = 0.15
NEAR = 0.5              # 상자가 안 겹쳐도 중심이 상자 긴 변의 이만큼 안이면 같은 사람일 수 있다 (쓰러지면 상자 모양이 확 바뀐다)
NEAR_S = 0.7            # 그렇게 잇는 것은 잠깐 놓쳤을 때만
EDGE = 0.02             # 화면 왼쪽·오른쪽 끝에 이만큼 붙어 사라졌으면 나간 것으로 본다
EXIT_S = 0.4            # 나간 뒤 이만큼 지나 같은 곳에 나타나면 새 사람일 수 있어 새 번호를 준다
DEPTH_GATE_M = 0.7      # 이 거리에 초당 DEPTH_GATE_MPS를 더한 것보다 멀면 다른 사람
DEPTH_GATE_MPS = 2.0
SAME_COLOR = 40.0       # 윗옷이나 바지 색(0~255)이 이보다 다르면 같은 사람일 가능성을 낮춘다
OTHER_CLOTHES = 0.25    # 옷 색이 이만큼이나 다르면 잇지 않는다 (앞사람에게 가린 잠깐은 놓쳤다가 다시 잇는다)
OTHER_CLOTHES_LATER = 0.5   # 잠깐 안 보였다가 나타난 사람은 더 엄하게
CROWD_IOU = 0.3         # 이만큼 겹치면 관절이 섞일 수 있다
MIX_IOU = 0.5           # 이만큼 겹쳤으면 번호가 서로 바뀌었을 수 있다


@dataclass
class Track:
    key: int                                    # 낙상 기록을 잇는 번호. 끝까지 그대로
    number: int                                 # 사람 번호. 같은 사람이라고 보기 어려우면 새로 받는다
    box: tuple[float, float, float, float]
    score: float
    first: float
    last: float
    position: tuple[float, float, float] | None = None
    colors: tuple = (None, None)                # 윗옷, 바지 색
    velocity: tuple[float, float] = (0.0, 0.0)  # 상자 중심의 속도 (픽셀/초)
    hits: int = 1
    confirmed: bool = False
    crowded_at: float = -math.inf               # 다른 사람과 겹친 때
    mixed_at: float = -math.inf                 # 다른 사람과 번호가 바뀌었을 수 있는 때
    hold: bool = False                          # 낙상 확인 중이라 안 보여도 버리지 않음


def iou(a, b):
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    inside = width * height
    return inside / max((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inside, 1e-6)


def center(box):
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def measured(position):
    return position is not None and all(v is not None and math.isfinite(v) for v in position) and position[2] > 0


class PersonMot:
    def __init__(self):
        self.tracks: list[Track] = []
        self.width = None
        self._keys, self._numbers = count(1), count(1)

    def _predict(self, track, now):
        dt = min(now - track.last, 0.5)
        dx, dy = track.velocity[0] * dt, track.velocity[1] * dt
        x1, y1, x2, y2 = track.box
        return x1 + dx, y1 + dy, x2 + dx, y2 + dy

    def _score(self, track, found, now):
        """같은 사람일 만한 정도. 아니면 None."""
        dt = now - track.last
        if (self.width and dt > EXIT_S
                and (track.box[0] <= EDGE * self.width or track.box[2] >= (1 - EDGE) * self.width)):
            return None
        if (measured(track.position) and measured(found["position"])
                and math.dist(track.position, found["position"]) > DEPTH_GATE_M + DEPTH_GATE_MPS * dt):
            return None
        alike = self._alike(track, found)
        if alike < (OTHER_CLOTHES if dt <= 0.25 else OTHER_CLOTHES_LATER):
            return None
        predicted, box = self._predict(track, now), found["box"]
        overlap = max(iou(predicted, box), iou(track.box, box) if dt <= NEAR_S else 0.0)
        if overlap >= MIN_IOU:
            return overlap * alike
        if dt > NEAR_S:
            return None
        side = max(box[2] - box[0], box[3] - box[1], predicted[2] - predicted[0], predicted[3] - predicted[1], 1.0)
        off = math.dist(center(predicted), center(box)) / side
        return MIN_IOU * (1 - off / NEAR) * alike if off < NEAR else None

    @staticmethod
    def _alike(track, found):
        """옷 색이 비슷하면 1, 다를수록 0에 가깝다."""
        result = 1.0
        for old, new in zip(track.colors, found.get("colors", (None, None))):
            if old is not None and new is not None:
                result *= min(1.0, SAME_COLOR / max(max(abs(a - b) for a, b in zip(old, new)), 1e-6))
        return result

    def _assign(self, tracks, found, now):
        pairs = [(score, t, d) for t in tracks for d in found if (score := self._score(t, d, now)) is not None]
        used, result = set(), []
        for score, track, item in sorted(pairs, key=lambda p: -p[0]):
            if id(track) in used or id(item) in used:
                continue
            used |= {id(track), id(item)}
            result.append((track, item))
        return result

    def _take(self, track, item, now, same=True):
        dt = now - track.last
        if same and 0 < dt <= 0.5:
            (ox, oy), (nx, ny) = center(track.box), center(item["box"])
            track.velocity = tuple(0.6 * v + 0.4 * d / dt for v, d in zip(track.velocity, (nx - ox, ny - oy)))
        else:
            track.velocity = (0.0, 0.0)
        if not same:
            track.number, track.first = next(self._numbers), now
        elif dt > TENTATIVE_LOST_S and len(self.tracks) > 1:
            track.mixed_at = now          # 가려졌다 나온 사람이 다른 사람일 수 있다
        track.box, track.last, track.hits = item["box"], now, track.hits + 1
        track.score = 0.9 * track.score + 0.1 * item["score"]
        if same:
            track.colors = tuple(
                old if new is None else new if old is None else tuple(0.9 * a + 0.1 * b for a, b in zip(old, new))
                for old, new in zip(track.colors, item.get("colors", (None, None))))
        else:
            track.colors = item.get("colors", (None, None))
        if measured(item["position"]):
            track.position = item["position"]
        elif dt > NEAR_S:
            track.position = None

    def update(self, now, found, width=None):
        """found: {"box", "score", "position"} 목록. 같은 순서로 Track(아직 사람으로 보지 않으면 None) 목록을 돌려준다."""
        self.width = width
        self.tracks = [t for t in self.tracks
                       if t.hold or now - t.last <= (LOST_S if t.confirmed else TENTATIVE_LOST_S)]
        owner = {}
        known = [t for t in self.tracks if t.confirmed]
        if len(found) == 1 and len(known) == 1:
            # 한 사람만 보던 중이면 많이 움직였어도 낙상 기록은 잇는다 (쓰러지면 상자가 크게 바뀐다)
            track, item = known[0], found[0]
            rival = [t for t in self.tracks if not t.confirmed and now - t.last <= 0.2 and self._score(t, item, now)]
            same = self._score(track, item, now) is not None
            if same or not rival:
                self._take(track, item, now, same)
                owner[id(item)] = track
        else:
            high = [d for d in found if d["score"] >= HIGH_SCORE]
            low = [d for d in found if d["score"] < HIGH_SCORE]
            free = list(self.tracks)
            for group in (high, low):
                for track, item in self._assign(free, group, now):
                    self._take(track, item, now)
                    owner[id(item)] = track
                    free = [t for t in free if t is not track]
        for item in found:
            if id(item) in owner:
                continue
            if item["score"] < HIGH_SCORE and self.tracks:
                continue
            track = Track(next(self._keys), next(self._numbers), item["box"], item["score"], now, now,
                          item["position"] if measured(item["position"]) else None,
                          item.get("colors", (None, None)))
            self.tracks.append(track)
            owner[id(item)] = track
        alone = not any(t.confirmed for t in self.tracks)
        for item in sorted(found, key=lambda d: -(d["box"][2] - d["box"][0]) * (d["box"][3] - d["box"][1])):
            track = owner.get(id(item))
            if track is not None and not track.confirmed and (track.hits >= CONFIRM_HITS or alone):
                track.confirmed, alone = True, False
        self._mark_crowds(now)
        return [t if (t := owner.get(id(item))) is not None and t.confirmed else None for item in found]

    def _mark_crowds(self, now):
        seen = [t for t in self.tracks if t.last == now and t.confirmed]
        for i, a in enumerate(seen):
            for b in seen[i + 1:]:
                overlap = iou(a.box, b.box)
                if overlap < CROWD_IOU:
                    continue
                a.crowded_at = b.crowded_at = now
                apart = (measured(a.position) and measured(b.position)
                         and math.dist(a.position, b.position) > DEPTH_GATE_M)
                if overlap >= MIX_IOU and not apart:
                    a.mixed_at = b.mixed_at = now


def clothes_colors(image, keypoints, threshold=0.25):
    """(윗옷, 바지) 색. 관절로 몸통 가운데와 허벅지를 찾아 그 둘레의 가운데 값을 쓴다. 안 보이면 None."""
    import numpy as np

    def middle(*groups):
        points = []
        for group in groups:
            seen = [keypoints[i][:2] for i in group if keypoints[i][2] >= threshold]
            if not seen:
                return None
            points.append(np.mean(seen, axis=0))
        return np.mean(points, axis=0)

    def color(point):
        if point is None:
            return None
        x, y = int(point[0]), int(point[1])
        patch = image[max(0, y - 4):y + 5, max(0, x - 3):x + 4]
        return tuple(float(v) for v in np.median(patch.reshape(-1, 3), axis=0)) if patch.size else None

    return color(middle((5, 6), (11, 12))), color(middle((11, 12), (13, 14)))


def drop_duplicates(found, keypoint_threshold=0.25):
    """한 사람이 상반신과 온몸처럼 상자 두 개로 잡힌 것을 하나로. 껴안은 두 사람은 관절 위치가 달라 남는다."""
    kept = []
    for item in sorted(found, key=lambda d: -d["score"]):
        if not any(_same_body(item, other, keypoint_threshold) for other in kept):
            kept.append(item)
    return [item for item in found if any(item is k for k in kept)]


def _same_body(a, b, threshold):
    smaller = min((a["box"], b["box"]), key=lambda x: (x[2] - x[0]) * (x[3] - x[1]))
    width = min(a["box"][2], b["box"][2]) - max(a["box"][0], b["box"][0])
    height = min(a["box"][3], b["box"][3]) - max(a["box"][1], b["box"][1])
    area = max((smaller[2] - smaller[0]) * (smaller[3] - smaller[1]), 1e-6)
    if width <= 0 or height <= 0 or width * height / area < 0.7:
        return False
    shared = [math.dist(p[:2], q[:2]) for p, q in zip(a["keypoints"], b["keypoints"])
              if p[2] >= threshold and q[2] >= threshold]
    size = max(smaller[2] - smaller[0], smaller[3] - smaller[1])
    return len(shared) >= 3 and sum(shared) / len(shared) < 0.08 * size
