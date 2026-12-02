"""D435 영상 → 등록 얼굴·표정·위치·동작 → /perception/people (팀 토픽 약속 v1).

- 얼굴 신원: ~/brain/face_identity.py (YuNet + SFace)
- 표정: Qwen 표정 5회 다수결이 주 판단, ~/brain/face_emotion.py(HSEmotion)의 평소 대비 상태로 확인
       (둘이 맞지 않거나 Qwen이 판단 못 하면 unknown) — 기존 대화 코드와 같은 규칙
- 위치: 얼굴 중심의 정렬된 Depth → 카메라 광학 좌표 (m)
- 동작: Qwen 동작, 사람이 보인 최근 3회 다수결
  Qwen은 이 노드만 부른다. 대화 쪽은 이 토픽을 구독해서 쓴다.
"""

import base64
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import site
import sys
import time
import urllib.request

import message_filters
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CameraInfo, Image

from care_interfaces.msg import Person, PersonArray
from care_perception.people_utils import (
    JUDGE_PROMPT, VOTE_FRAMES, FaceBaseline, clip_valence, deproject, face_center_depth,
    final_emotion_action, id_confidence, parse_judge, stable_state,
)
from care_perception.realsense_fall import read_image


class PeopleTracker(Node):
    def __init__(self):
        super().__init__("people_tracker")
        self.declare_parameter("runtime_dir", str(Path.home() / "brain"))
        self.declare_parameter("python_site_packages", "")
        self.declare_parameter("color_topic", "/camera/camera/color/image_raw")
        self.declare_parameter("depth_topic", "/camera/camera/aligned_depth_to_color/image_raw")
        self.declare_parameter("info_topic", "/camera/camera/color/camera_info")
        self.declare_parameter("rate_hz", 5.0)            # 팀 약속: 계속, 5Hz
        self.declare_parameter("max_age_s", 1.0)          # 이보다 오래된 얼굴 분석은 보내지 않음 (카메라 멈춤 표시)
        self.declare_parameter("use_vlm", True)
        self.declare_parameter("vlm_url", "http://127.0.0.1:8080/v1/chat/completions")
        self.declare_parameter("vlm_timeout_s", 15.0)
        self.declare_parameter("vlm_gap_s", 0.5)          # 판단 사이 쉬는 시간
        self.declare_parameter("vlm_max_age_s", 20.0)     # 마지막 Qwen 판단이 이보다 오래되면 unknown/other

        runtime = Path(self.get_parameter("runtime_dir").value).expanduser()
        site_packages = self.get_parameter("python_site_packages").value
        if site_packages:
            site.addsitedir(str(Path(site_packages).expanduser()))
        for name in ("face_identity.py", "face_emotion.py"):
            if not (runtime / name).is_file():
                raise FileNotFoundError(f"기존 얼굴 코드를 찾을 수 없습니다: {runtime / name}")
        sys.path.insert(0, str(runtime))
        import cv2
        import numpy as np
        import face_emotion
        import face_identity

        self.cv2, self.np = cv2, np
        self.face_emotion = face_emotion
        self.normalize = face_identity._normalize
        self.identity = face_identity.FaceIdentity()
        self.get_logger().info(f"등록된 얼굴 {self.identity.profile_count}명")

        self.camera_info = None
        self.frame = None              # (color, depth, info) 가장 최근 프레임
        self.frame_seq = 0
        self.done_seq = 0
        self.face_pool = ThreadPoolExecutor(max_workers=1)
        self.vlm_pool = ThreadPoolExecutor(max_workers=1)
        self.face_future = None
        self.vlm_future = None
        self.latest = None             # (header, people[dict], jpeg, 받은 시각)
        self.judgments = deque(maxlen=VOTE_FRAMES)
        self.baseline = FaceBaseline()
        self.last_judgment_at = float("-inf")
        self.next_vlm_at = 0.0
        self.last_vlm_error = float("-inf")
        self.last_face_error = float("-inf")
        self.last_summary = None

        self.publisher = self.create_publisher(PersonArray, "/perception/people", 10)
        self.create_subscription(
            CameraInfo, self.get_parameter("info_topic").value, self.on_info, qos_profile_sensor_data
        )
        color = message_filters.Subscriber(
            self, Image, self.get_parameter("color_topic").value, qos_profile=qos_profile_sensor_data
        )
        depth = message_filters.Subscriber(
            self, Image, self.get_parameter("depth_topic").value, qos_profile=qos_profile_sensor_data
        )
        self.sync = message_filters.ApproximateTimeSynchronizer([color, depth], queue_size=3, slop=0.035)
        self.sync.registerCallback(self.on_frames)
        self.create_timer(1.0 / float(self.get_parameter("rate_hz").value), self.tick)
        vlm = "켜짐" if self.get_parameter("use_vlm").value else "꺼짐"
        self.get_logger().info(f"D435 영상 대기 중 · Qwen 동작 판단 {vlm}")

    # ---------- 입력 ----------
    def on_info(self, info):
        self.camera_info = info

    def on_frames(self, color, depth):
        info = self.camera_info
        if info is None or (color.width, color.height) != (depth.width, depth.height):
            return
        self.frame = (color, depth, info)
        self.frame_seq += 1

    # ---------- 얼굴 분석 (작업 스레드) ----------
    def analyze_face(self, color, depth, info):
        np, cv2 = self.np, self.cv2
        if color.encoding not in ("rgb8", "bgr8"):
            raise ValueError(f"지원하지 않는 컬러 인코딩: {color.encoding}")
        pixels = read_image(np, color, np.dtype("u1"), 3)
        image = np.ascontiguousarray(pixels if color.encoding == "bgr8" else pixels[:, :, ::-1])
        ok, buffer = cv2.imencode(".jpg", image)
        if not ok:
            raise ValueError("JPEG 변환 실패")
        jpeg = buffer.tobytes()

        face = self.identity._biggest_face(image)
        if face is None:
            return [], jpeg

        person = {"person_id": Person.UNKNOWN_ID, "id_confidence": 0.0}
        if self.identity.profile_count:
            aligned = self.identity.recognizer.alignCrop(image, face)
            match = self.identity.compare_embedding(self.normalize(self.identity.recognizer.feature(aligned)))
            if match["matched"]:
                person = {"person_id": match["user_id"], "id_confidence": id_confidence(match["score"])}

        emotion = self.face_emotion.analyze(jpeg)
        person["raw_valence"] = emotion["valence"] if emotion else None
        person["valence"] = clip_valence(person["raw_valence"])

        spec = {"16UC1": ("u2", 0.001), "32FC1": ("f4", 1.0)}.get(depth.encoding)
        position = (math.nan, math.nan, math.nan)
        if spec is not None:
            dtype = np.dtype((">" if depth.is_bigendian else "<") + spec[0])
            depth_m = face_center_depth(read_image(np, depth, dtype), face, spec[1])
            if depth_m is not None and min(info.k[0], info.k[4]) > 0:
                x, y, w, h = (float(v) for v in face[:4])
                position = deproject(x + w / 2, y + h / 2, depth_m, info.k[0], info.k[4], info.k[2], info.k[5])
        person["position"] = position
        return [person], jpeg

    # ---------- 동작 판단 (Qwen, 작업 스레드) ----------
    def judge(self, jpeg):
        content = [
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}},
            {"type": "text", "text": JUDGE_PROMPT},
        ]
        body = {"messages": [{"role": "user", "content": content}], "max_tokens": 120,
                "temperature": 0.2, "response_format": {"type": "json_object"}}
        request = urllib.request.Request(
            self.get_parameter("vlm_url").value, data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=float(self.get_parameter("vlm_timeout_s").value)) as reply:
            return parse_judge(json.load(reply)["choices"][0]["message"]["content"])

    def current_stable(self, now):
        """Qwen 판단 다수결. 꺼져 있거나 오래됐으면 None (판단 불가)."""
        if not self.get_parameter("use_vlm").value:
            return None
        if now - self.last_judgment_at > float(self.get_parameter("vlm_max_age_s").value):
            return None
        return stable_state(self.judgments)

    # ---------- 5Hz 주기 ----------
    def tick(self):
        now = time.monotonic()
        self.collect_face(now)
        self.collect_vlm(now)
        if self.face_future is None and self.frame is not None and self.frame_seq != self.done_seq:
            self.done_seq = self.frame_seq
            color, depth, info = self.frame
            self.face_future = self.face_pool.submit(self.analyze_face, color, depth, info)
            self.face_future.header = color.header
        if (self.get_parameter("use_vlm").value and self.vlm_future is None
                and self.latest is not None and now >= self.next_vlm_at):
            self.vlm_future = self.vlm_pool.submit(self.judge, self.latest[2])
        self.publish(now)

    def collect_face(self, now):
        if self.face_future is None or not self.face_future.done():
            return
        future, self.face_future = self.face_future, None
        try:
            people, jpeg = future.result()
        except Exception as error:  # 한 프레임 실패해도 노드는 계속
            if now - self.last_face_error >= 5:
                self.get_logger().warning(f"얼굴 분석 오류 · {error}")
                self.last_face_error = now
            return
        self.latest = (future.header, people, jpeg, now)
        valence = people[0]["raw_valence"] if people else None
        self.baseline.update(now, bool(people), valence)

    def collect_vlm(self, now):
        if self.vlm_future is None or not self.vlm_future.done():
            return
        future, self.vlm_future = self.vlm_future, None
        self.next_vlm_at = now + float(self.get_parameter("vlm_gap_s").value)
        try:
            result = future.result()
        except Exception as error:  # Qwen 꺼짐·시간 초과: action만 other로, 나머지는 계속
            if now - self.last_vlm_error >= 30:
                self.get_logger().warning(f"Qwen 동작 판단 실패 · action=other로 보냄 · {error}")
                self.last_vlm_error = now
            self.next_vlm_at = now + 5.0
            return
        if result is not None:
            self.judgments.append(result)
            self.last_judgment_at = now

    def publish(self, now):
        if self.latest is None or now - self.latest[3] > float(self.get_parameter("max_age_s").value):
            return  # 최신 분석이 없으면 보내지 않음 → 받는 쪽이 "인식 멈춤"으로 판단
        header, people, _, _ = self.latest
        stable = self.current_stable(now)
        emotion, action = final_emotion_action(stable, self.baseline.state)
        if not people and stable is not None and stable["present"]:
            # 얼굴은 안 보이지만 Qwen은 사람을 봄 (예: 손으로 얼굴 가림) → 신원·표정·위치는 모름으로 보냄
            # 표정 모델은 "얼굴 안 보임" → 기존 규칙대로 Qwen의 슬픔·화남은 unknown, 나머지는 Qwen 판단
            people = [{"person_id": Person.UNKNOWN_ID, "id_confidence": 0.0,
                       "valence": 0.0, "position": (math.nan, math.nan, math.nan)}]

        message = PersonArray()
        message.header = header
        for item in people:
            person = Person()
            person.person_id = item["person_id"]
            person.id_confidence = float(item["id_confidence"])
            person.position.x, person.position.y, person.position.z = (float(v) for v in item["position"])
            person.face_emotion = emotion
            person.valence = float(item["valence"])
            person.action = action
            message.people.append(person)
        self.publisher.publish(message)

        summary = tuple((p.person_id, p.face_emotion, p.action) for p in message.people)
        if summary != self.last_summary:
            text = ", ".join(f"{pid} / {emo} / {act}" for pid, emo, act in summary) or "사람 없음"
            self.get_logger().info(f"사람 인식 · {text} · 표정 모델 {self.baseline.state}")
            self.last_summary = summary


def main():
    rclpy.init()
    node = None
    try:
        node = PeopleTracker()
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.face_pool.shutdown(wait=False, cancel_futures=True)
            node.vlm_pool.shutdown(wait=False, cancel_futures=True)
            node.destroy_node()
        rclpy.try_shutdown()
