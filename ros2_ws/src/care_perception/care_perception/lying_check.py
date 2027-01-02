"""천천히 쓰러졌거나 다른 사람 옆에서 쓰러져 낙상 규칙에 걸리지 않은 사람을 찾는다. ROS 없이 시험할 수 있다.

누운 자세가 HOLD_S 동안 이어지면 골반 높이(Depth)와 Gemma 판단으로 어디에 누웠는지 본다.
- 맨바닥: 안부를 묻는다 (confidence 1.0. 대답이 없으면 care_emotion이 가족 알림까지 진행)
- 모름(Gemma 끊김, 답이 갈림): 안부만 묻는다 (confidence 0.5. 대답이 없어도 알림 없음)
- 이불·베개, 소파·침대, 눕지 않음: 묻지 않는다
mode가 "log"면 판단만 로그에 남기고, "on"이어도 카메라 높이를 모르면 묻지 않는다.

이불 위에서 천천히 의식을 잃은 사람은 자는 사람과 구분하지 못한다.
"""

import argparse
import base64
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
from statistics import median
import time

from care_perception.people_utils import JudgeRequest

ASK_S = 3.0             # 이만큼 누워 있으면 Gemma에 미리 묻기 시작
HOLD_S = 7.0            # 이만큼 계속 누워 있어야 결정
LOST_S = 2.0            # 자세 인식이 잠깐 끊겨도 이어서 셈
UP_S = 10.0             # 사람은 보이는데 누운 자세가 이만큼 없으면 일어난 것으로 봄
STAND_S = 2.0           # 골반이 STAND_HIP_M보다 높은 채로 이만큼 지나면 바로 일어난 것으로 봄
STAND_HIP_M = 0.6
MOVE_M = 0.4            # 묻지 않고 넘어간 사람의 골반이 이만큼 옮겨 가면 새로 확인. 뒤척임보다 크게 잡음
GONE_S = 30.0           # 아무도 안 보이면 이만큼 지나야 새로 확인
MIN_IOU = 0.2           # 앞 프레임과 이만큼 겹치면 같은 사람
FLOOR_HIP_M = 0.35      # 골반이 바닥에서 이보다 높으면 소파나 침대
VOTES = 3               # Gemma에 묻는 최대 횟수. 같은 답이 두 번 나오면 그 답으로 정함
JUDGE_LIMIT_S = 15.0    # 묻기 시작해 이 안에 답이 모이지 않으면 모름
RETRY_S = 1.0
TALK_WAIT_S = 20.0      # 대화 노드가 대답을 만드는 동안 기다리는 최대 시간
UNSURE_GAP_S = 1800.0   # 모를 때의 안부는 30분에 한 번만 (Gemma가 꺼진 밤에 자는 사람을 거듭 깨우지 않게)

PLACES = {"floor": "맨바닥", "bedding": "이불·베개", "sofa_bed": "소파·침대", "not_lying": "눕지 않음", "unknown": "모름"}
# 얇은 천 위에 쓰러진 사람을 이불에서 쉬는 것으로 봤다. 천 이야기를 넣자 38장 중 14장 → 35장 (1/2 구글 QAT 4B, 공개 낙상 영상에서 고른 사진 135장)
PROMPT = "\n".join([
    "사진에서 누워 있는 사람을 보고 JSON으로만 답해. 다른 말은 쓰지 마.",
    f"- place: {', '.join(PLACES)} 중 하나",
    "  bedding은 베개를 베거나 이불을 덮고 쉬는 모습, 또는 두툼한 요나 매트리스 위에 누운 모습.",
    "  floor는 베개도 덮은 이불도 없이 바닥에 누운 모습. 바닥에 얇은 천, 돗자리, 러그, 카펫이 깔려 있어도 floor.",
    "  sofa_bed는 소파나 침대 위에 누운 모습. not_lying은 앉거나 서 있는 모습. 잘 안 보이면 unknown.",
])


def parse_place(text):
    try:
        place = str(json.loads(text)["place"]).strip().lower()
    except (TypeError, KeyError, ValueError):
        return "unknown"
    return place if place in PLACES else "unknown"


def ask_gemma(url, jpeg, request, timeout=15.0):
    content = [
        {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}},
        {"type": "text", "text": PROMPT},
    ]
    reply = request.post(url, {
        "messages": [{"role": "user", "content": content}], "max_tokens": 30, "temperature": 0.2,
        "response_format": {"type": "json_object"}, "chat_template_kwargs": {"enable_thinking": False},
    }, timeout)
    return parse_place(reply["choices"][0]["message"]["content"])


def hip_height(position, camera_height, tilt_deg):
    """카메라 좌표(아래 y, 앞 z)의 골반이 바닥에서 몇 m 위인지. 카메라 높이나 깊이를 모르면 None."""
    _, y, z = position
    if camera_height <= 0 or y is None or z is None or not (math.isfinite(y) and math.isfinite(z)):
        return None
    tilt = math.radians(tilt_deg)   # 아래를 보면 +
    return camera_height - (y * math.cos(tilt) + z * math.sin(tilt))


def overlap(a, b):
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    if width <= 0 or height <= 0:
        return 0.0
    area = sum((box[2] - box[0]) * (box[3] - box[1]) for box in (a, b))
    return width * height / (area - width * height)


def decide(votes):
    place, count = Counter(votes).most_common(1)[0] if votes else ("unknown", 0)
    return place if count >= 2 else "unknown"


class LyingCheck:
    def __init__(self, mode, ask, report, log, camera_height=0.0, camera_tilt=0.0, photo_dir=None):
        self.mode = mode                # "log" 또는 "on"
        self.ask = ask                  # (JPEG, JudgeRequest) → PLACES 중 하나. 작업 스레드에서 부른다
        self.report = report            # (위치, confidence) → 안부 묻기 시작
        self.log = log
        self.camera_height, self.camera_tilt = camera_height, camera_tilt
        self.photo_dir = photo_dir      # 있으면 판단에 쓴 사진을 한 장씩 저장
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.future = None
        self.box = None
        self.since = self.last_seen = self.no_person_at = self.busy_until = self.next_unsure = float("-inf")
        self.done = False               # 이번에 누운 것은 이미 확인했음
        self.rest = None                # 묻지 않고 넘어갔을 때의 (위치, 골반 높이)
        self.low_at = float("-inf")     # 서 있지 않은 것을 마지막으로 본 때
        self.restart()

    def restart(self):
        self.votes, self.heights = [], deque(maxlen=100)
        self.spots = deque(maxlen=15)   # 최근 1초쯤의 골반 위치
        self.position = (math.nan, math.nan, math.nan)
        self.next_ask = float("-inf")
        self.cancel()

    def cancel(self):
        if self.future is not None:
            self.future.request.abort()
            self.future = None

    def talking(self, thinking, now):
        """Gemma 서버는 하나씩 처리하므로 대화가 대답을 만드는 동안은 비켜 준다."""
        self.busy_until = now + TALK_WAIT_S if thinking else float("-inf")
        if thinking:
            self.cancel()

    def handled(self, now):
        """낙상 규칙이 이미 알렸으면 같은 사람에게 또 묻지 않는다."""
        self.done, self.rest, self.last_seen = True, None, now
        self.cancel()

    def step(self, now, people, lying, make_jpeg, position=(None, None, None)):
        """프레임마다 부른다. lying은 누운 자세인 사람들의 {"box", "position"}, position은 한 명만 보일 때 그 사람의 골반."""
        if not people:
            self.no_person_at = now
        gone = now - self.last_seen
        hip = hip_height(position, self.camera_height, self.camera_tilt)
        if lying or people != 1 or hip is None or hip < STAND_HIP_M:
            self.low_at = now
        if gone >= GONE_S or (gone >= UP_S and now - self.no_person_at >= UP_S) or now - self.low_at >= STAND_S:
            self.done = False
        if self.follow(now, lying) is None:
            if gone > LOST_S:
                self.box = None
                self.cancel()
            return
        if self.done and self.moved():
            self.done = False
            self.restart()
            self.since = now
        lying_for = now - self.since
        if self.done or lying_for < ASK_S:
            return
        height = median(self.heights) if self.heights else None
        if self.mode == "on" and height is not None and height > FLOOR_HIP_M:
            if lying_for >= HOLD_S:
                self.finish(now, "sofa_bed", height)
            return
        self.collect(now)
        place = decide(self.votes)
        if place != "unknown" or len(self.votes) >= VOTES or lying_for >= ASK_S + JUDGE_LIMIT_S:
            if lying_for >= HOLD_S:
                self.finish(now, place, height)
        elif self.future is None and now >= self.next_ask and now >= self.busy_until:
            jpeg, request = make_jpeg(), JudgeRequest()
            if not self.votes:
                self.save(jpeg)
            self.future = self.pool.submit(self.ask, jpeg, request)
            self.future.request = request
            self.next_ask = now + RETRY_S

    def follow(self, now, lying):
        """누운 사람 한 명을 이어서 본다."""
        if self.box is not None and now - self.last_seen <= LOST_S:
            person = max(lying, key=lambda p: overlap(p["box"], self.box), default=None)
            if person is None or overlap(person["box"], self.box) < MIN_IOU:
                return None
        else:
            person = max(lying, key=lambda p: (p["box"][2] - p["box"][0]) * (p["box"][3] - p["box"][1]), default=None)
            if person is None:
                return None
            self.restart()
            self.since = now
        self.box, self.last_seen = person["box"], now
        height = hip_height(person["position"], self.camera_height, self.camera_tilt)
        if height is not None:
            self.heights.append(height)
        if all(v is not None and math.isfinite(v) for v in person["position"]) and person["position"][2] > 0:
            self.position = person["position"]
            self.spots.append((self.position, height))
        return person

    def spot(self):
        """최근 골반 위치와 높이의 가운데 값. 아직 모자라면 None."""
        if len(self.spots) < self.spots.maxlen:
            return None
        heights = [height for _, height in self.spots if height is not None]
        return tuple(median(axis) for axis in zip(*(p for p, _ in self.spots))), median(heights) if heights else None

    def moved(self):
        """침대나 이불에서 바닥으로 내려왔는지. 이미 안부를 물은 사람은 보지 않는다 (다가간 로봇이 움직여도 위치가 바뀌므로)."""
        spot = self.spot()
        if self.rest is None or spot is None:
            return False
        (old, old_height), (new, height) = self.rest, spot
        fell = None not in (old_height, height) and height <= FLOOR_HIP_M and old_height - height >= 0.15
        return fell or math.dist(old, new) >= MOVE_M

    def collect(self, now):
        if self.future is None or not self.future.done():
            return
        future, self.future = self.future, None
        try:
            self.votes.append(future.result())
        except Exception as error:   # Gemma 꺼짐·터널 끊김·시간 초과
            if not self.votes or self.votes[-1] != "unknown":
                self.log(f"누운 자세 확인 · Gemma 답 없음 · {error}")
            self.votes.append("unknown")

    def finish(self, now, place, height):
        self.done, self.rest = True, self.spot()
        self.cancel()
        text = (f"누운 자세 {now - self.since:.0f}초 · {PLACES[place]}"
                f" (Gemma {'/'.join(PLACES[v] for v in self.votes) or '묻지 않음'})"
                f" · 골반 높이 {'모름' if height is None else f'{height:.2f}m'}")
        on_floor = height is not None and height <= FLOOR_HIP_M
        if place not in ("floor", "unknown"):
            self.log(f"{text} → 묻지 않음")
        elif self.mode != "on":
            self.log(f"{text} → 기록만 함 (lying_check:=on이면 {'안부를 물을' if on_floor else '높이 때문에 묻지 않을'} 상황)")
        elif not on_floor:
            self.log(f"{text} → 바닥인지 확인하지 못해 묻지 않음")
        elif place == "unknown" and now < self.next_unsure:
            self.log(f"{text} → 얼마 전에 물어서 넘어감")
        else:
            if place == "unknown":
                self.next_unsure = now + UNSURE_GAP_S
            self.rest = None
            self.log(f"{text} → 안부 묻기" + (" (알림 없이)" if place == "unknown" else ""))
            self.report(self.position, 1.0 if place == "floor" else 0.5)

    def save(self, jpeg):
        if not self.photo_dir:
            return
        try:
            self.photo_dir.mkdir(parents=True, exist_ok=True)
            (self.photo_dir / time.strftime("lying_%m%d_%H%M%S.jpg")).write_bytes(jpeg)
        except OSError as error:
            self.log(f"누운 자세 사진을 저장하지 못함 · {error}")

    def close(self):
        self.cancel()
        self.pool.shutdown(wait=False, cancel_futures=True)


def main(argv=None):
    """사진으로 Gemma 판단을 확인한다. 폴더 안에 floor, bedding, sofa_bed, not_lying 폴더를 만들어 사진을 나눠 둔다."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--url", default="http://127.0.0.1:18081/v1/chat/completions")
    args = parser.parse_args(argv)
    photos = [(place, path) for place in PLACES for path in sorted((args.folder / place).glob("*"))
              if path.suffix.lower() in (".jpg", ".jpeg")]
    if not photos:
        parser.error(f"사진이 없습니다: {args.folder}/floor, {args.folder}/bedding 등에 JPG를 넣어 주세요.")
    results = Counter()
    for place, path in photos:
        try:
            answer = ask_gemma(args.url, path.read_bytes(), JudgeRequest())
        except Exception as error:
            raise SystemExit(f"Gemma에 연결하지 못했습니다: {error}")
        results[place, answer] += 1
        print(f"{'맞음' if answer == place else '틀림'} · {place}/{path.name} · Gemma: {PLACES[answer]}")
    print()
    for place in PLACES:
        total = sum(n for (truth, _), n in results.items() if truth == place)
        if total:
            print(f"{PLACES[place]}: {results[place, place]}/{total}장 맞음")
    asleep = sum(n for (truth, answer), n in results.items() if truth in ("bedding", "sofa_bed", "not_lying") and answer == "floor")
    missed = sum(n for (truth, answer), n in results.items() if truth == "floor" and answer not in ("floor", "unknown"))
    print(f"잘못 물을 사진 {asleep}장 · 맨바닥인데 놓칠 사진 {missed}장")
