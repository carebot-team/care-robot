"""Read-only shadow input on Orin. No ROS, camera, control or policy imports."""

import hashlib
import json
import math
import re
import sys
import time
from copy import copy, deepcopy
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from rl_training.common.schema import (
    CameraPerceptionPacket,
    GemmaSemanticPacket,
    GEMMA_ROOM_TYPES,
    ALL_QWEN_ACTIONS,
    parse_gemma_scene_context,
)
from rl_training.common.state_aggregator import StateAggregator
from ..semantic.intent import intent

TTL = StateAggregator.GEMMA_FRESH_DECAY_SEC
LOW = dict(
    owner_visitor_rapport=-1,
    fall_semantic_conf=0,
    person_intent_to_robot=-1,
    vlm_appearance_match=0,
    scene_social_tone=-1,
    visual_hazard_score=0,
)
LABEL = dict(V="인물", L="위치", A="행동", P="자세", R="장소", U="추가 정보")
ROOM = dict(
    living="거실", bedroom="침실", kitchen="주방", bathroom="욕실", entrance="현관"
)


def uid():
    return uuid4().hex


def valid(t):
    return type(t) in (float, int) and math.isfinite(t) and t >= 0


def fields(text):
    compact = re.sub(r"\s+", "", text)
    if re.search("접근|다가가|이동해|가줘|가지마|움직여", compact):
        return "M"
    if re.search("먼저|나중|순서|달라졌|바뀌|전후|이후", compact):
        return "T"
    parts = intent(text) or ""
    for pattern, k in [
        ("어디|위치", "L"),
        ("뭐해|뭐하|뭘하|뭘들|무엇을하|행동|하고있", "A"),
        ("자세|앉았|서있", "P"),
    ]:
        if re.search(pattern, compact) and k not in parts:
            parts += k
    return parts or ("LA" if "설명" in text else "U")


class Track:
    def __init__(self):
        self.agg = StateAggregator()
        self.session = uid()
        self.pending = {}
        self.last_pose = None
        self.latest = -1
        self.clear()

    def clear(self):
        self.current = None
        self.agg.gemma = GemmaSemanticPacket(stamp=-100.0)


class Bridge:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.epoch = uid()
        self.tracks = {}
        self.focus = None
        self.last = -1

    def tick(self):
        now = self.clock()
        if not valid(now):
            raise ValueError("invalid host clock")
        if now < self.last:
            self.tracks.clear()
            self.epoch, self.focus = uid(), None
        self.last = now
        for r in self.tracks.values():
            r.last_tick = now
            if r.current and now - r.current["observed_at"] >= TTL:
                r.clear()
        return now

    def start(self, source, targets):
        if (
            not isinstance(source, str)
            or not source
            or not targets
            or len(set(targets)) != len(targets)
        ):
            raise ValueError("source and unique targets required")
        self.tick()
        self.scene_id, self.source = uid(), source
        self.tracks = {k: Track() for k in targets}
        self.focus = targets[0] if len(targets) == 1 else None
        return {k: self.issue(k) for k in targets}

    def issue(self, target):
        t = self.tick()
        r = self.tracks[target]
        m = dict(
            clock=self.epoch,
            scene=self.scene_id,
            session=r.session,
            target_id=target,
            request_id=uid(),
            observation_id=uid(),
            observed_at=t,
            source_id=self.source,
            kind="saved_frame",
        )
        if len(r.pending) >= 16:
            r.pending.pop(next(iter(r.pending)))
        r.pending[m["request_id"]] = m.copy()
        return m

    def replay_sensor(self, target, session, fields, depth):
        # Only the trusted replay host supplies this record. Never read it from model output.
        pkt = CameraPerceptionPacket(
            **fields,
            person_id=target,
            stamp=self.tick(),
            depth_grid=np.asarray(depth, dtype=np.float32)
        )
        return self.sensor(target, session, pkt)

    def sensor(self, target, session, packet):
        t = self.tick()
        r = self.tracks.get(target)
        if not r or r.session != session or packet.person_id != target:
            return "unbound"
        if (
            not valid(packet.stamp)
            or packet.stamp > t
            or (r.agg._has_camera and packet.stamp <= r.agg.camera.stamp)
        ):
            return "bad_time"
        depth = packet.depth_grid
        if (
            depth.shape != (1, 64, 64)
            or depth.dtype != np.float32
            or not np.isfinite(depth).all()
        ):
            return "bad_depth"
        r.agg.update_camera(deepcopy(packet))
        if r.current and self.conflicts(r, r.current["facts"]):
            r.clear()
            return "sensor_conflict"
        return "accepted"

    @staticmethod
    def conflicts(r, d):
        c = r.agg.camera
        if not r.agg._has_camera:
            return []
        issues = []
        if d.get("person") == ("NO" if c.person_detected else "YES"):
            issues.append("presence")
        if c.fall_level and d.get("fall_state") not in (None, c.fall_level):
            issues.append("fall")
        if (
            0 <= r.last_tick - c.stamp < 10
            and c.qwen_action != "none"
            and d.get("action") not in (None, c.qwen_action)
        ):
            issues.append("action")
        return issues

    def accept(self, meta, data):
        t = self.tick()
        result = dict(received_at=t, reason="unbound")
        r = self.tracks.get(meta.get("target_id"))
        if not r or meta.get("session") != r.session:
            return result
        m = r.pending.pop(meta.get("request_id"), None)
        if not m or m != meta or not valid(meta.get("observed_at")):
            return dict(result, reason="metadata_or_duplicate")
        stamp = m["observed_at"]
        if stamp <= r.latest:
            return dict(result, reason="out_of_order")
        if t - stamp >= TTL:
            return dict(result, reason="expired")
        if (
            not isinstance(data, dict)
            or data.get("failed")
            or data.get("kind", "current") != "current"
        ):
            return dict(result, reason="invalid_or_not_current")
        person = data.get("person")
        yes = person == "YES"
        facts = dict(
            person=person if person in ("YES", "NO") else "UNKNOWN",
            pose=(
                data.get("pose")
                if yes and data.get("pose") in ("SIT", "STAND")
                else "UNKNOWN"
            ),
        )
        if yes:
            for key in ("event", "relation", "object", "action_target"):
                v = data.get(key)
                if (
                    isinstance(v, str)
                    and v.strip()
                    and v.strip() not in ("?", "UNKNOWN", "모름")
                ):
                    facts[key] = v.strip()
            if data.get("action") in ALL_QWEN_ACTIONS:
                facts["action"] = data["action"]
        room = data.get("room_type")
        if room in GEMMA_ROOM_TYPES and room in ROOM:
            facts["room_type"] = room
        for key, lo in LOW.items():
            v = data.get(key)
            if (
                type(v) in (int, float)
                and lo <= v <= 1
                and (yes or key in ("scene_social_tone", "visual_hazard_score"))
            ):
                facts[key] = v
        conflicts = self.conflicts(r, dict(facts, fall_state=data.get("fall_state")))
        r.latest = stamp
        if conflicts:
            r.clear()
            return dict(
                result,
                reason="sensor_conflict",
                conflicts=conflicts,
                sensor_stamp=r.agg.camera.stamp,
            )
        # The upstream updater can re-stamp observations and persist memory.
        # Use its typed packet on this isolated aggregator only.
        pkt = parse_gemma_scene_context(
            dict(facts, person_id=m["target_id"]), now_sec=stamp
        )
        r.agg.gemma = replace(pkt, stamp=stamp)
        r.current = dict(m, received_at=t, facts=facts, provenance="unverified_gemma")
        if facts["pose"] != "UNKNOWN":
            r.last_pose = dict(pose=facts["pose"], observed_at=stamp, verified=False)
        return dict(result, reason="accepted", observation_id=m["observation_id"])

    def snapshot(self, target):
        now = self.tick()
        r = self.tracks[target]
        agg = copy(r.agg)
        if agg._has_camera and now - agg.camera.stamp >= 10:
            agg.camera = replace(agg.camera, qwen_action="none")
        vector, depth = agg.build_observation(now)
        if (
            vector.shape != (60,)
            or depth.shape != (1, 64, 64)
            or vector.dtype != np.float32
            or depth.dtype != np.float32
            or not np.isfinite(vector).all()
            or not np.isfinite(depth).all()
        ):
            raise ValueError("invalid observation")
        x = r.current
        if not x and np.any(vector[52:]):
            raise ValueError("stale projection")
        facts = x["facts"] if x else {}
        mask = dict(freshness=bool(x))
        mask.update({k: k in facts for k in (*LOW, "room_type")})
        info = dict(
            scene=self.scene_id,
            session=r.session,
            target=target,
            source=self.source,
            at=now,
            origin="saved_replay",
            clock=self.epoch,
            current=deepcopy(x),
            last_pose_history=r.last_pose,
            sensor_present=bool(agg._has_camera),
            sensor_stamp=agg.camera.stamp if agg._has_camera else None,
            vector=vector.tolist(),
            depth_shape=list(depth.shape),
            depth_hash=hashlib.sha256(depth.tobytes()).hexdigest(),
            mask=mask,
            policy_called=False,
            issued=False,
        )
        return info, (vector.copy(), depth.copy())

    def query(self, text):
        now = self.tick()
        token = fields(text)
        clean = re.sub(r"\s+", "", text)
        out = dict(
            query_id=uid(), asked_at=now, intent=token, issued=False, status="dialogue"
        )
        visual = re.search(
            "사진|화면|장면|영상|그사람|저사람|왼쪽|오른쪽|자세|옷입은|셔츠", clean
        )
        if token == "M":
            return dict(
                out,
                status="blocked",
                answer="이 시험에서는 이동 명령을 실행하지 않습니다.",
            )
        if not visual and (
            not self.tracks
            or token == "U"
            or re.search("추천|오늘|내일|모비야너|내이름", clean)
        ):
            return out
        if token == "T":
            return dict(
                out,
                status="sequence_required",
                answer="한 장의 사진으로는 사건 순서를 확인할 수 없어요.",
            )
        if not self.tracks:
            return dict(
                out, status="no_scene", answer="연결된 장면이 없어 확인할 수 없어요."
            )
        labels = [k for k in self.tracks if k.replace(" ", "") in clean and k != "사람"]
        sides = re.findall("왼쪽|오른쪽|가운데", clean)
        if sides:
            matches = [k for k in self.tracks if sides[0] in k]
            target = (
                matches[0]
                if len(matches) == len(sides) == 1 and (not labels or labels == matches)
                else None
            )
        elif labels:
            target = labels[0] if len(labels) == 1 else None
        elif re.search("다른사람|남자|여자|아이|옷입은|셔츠|누구", clean):
            target = None
        else:
            target = self.focus
        if not target:
            self.focus = None
            return dict(
                out, status="clarify", answer="사진 속 어느 사람을 말씀하시나요?"
            )
        self.focus = target
        snap, _ = self.snapshot(target)
        out.update(target=target, input=snap)
        x = snap["current"]
        if not x:
            return dict(
                out,
                status="refresh",
                answer="유효한 관측이 없습니다. 새 장면이 필요해요.",
            )
        out.update(
            remaining=TTL - (snap["at"] - x["observed_at"]),
            observation_id=x["observation_id"],
        )
        facts = x["facts"]
        if facts["person"] != "YES":
            if facts["person"] == "NO":
                return dict(
                    out,
                    status="not_visible",
                    answer="저장 사진에는 해당 인물이 보이지 않아요.",
                )
            return dict(
                out,
                status="uncertain",
                answer="사진에서 대상 인물을 확인하기 어려워요.",
            )
        values = dict(
            V="보입니다",
            L=facts.get("relation"),
            A=facts.get("event"),
            P={"SIT": "앉아 있습니다", "STAND": "서 있습니다"}.get(facts["pose"]),
            R=ROOM.get(facts.get("room_type")),
        )
        missing = [key for key in token if not values.get(key)]
        body = ". ".join(
            LABEL[k]
            + ("은 " if k in "VA" else "는 ")
            + (values.get(k) or "확인하기 어렵습니다")
            for k in token
        )
        return dict(
            out,
            missing=missing,
            answer="저장 사진에서 " + target + "의 " + body + ".",
            status=(
                "answered"
                if not missing
                else "uncertain" if len(missing) == len(token) else "partial"
            ),
        )


def dispatch(b, req):
    op = req["op"]
    if op == "start":
        result = b.start(req["source"], req["targets"])
    elif op == "accept":
        result = b.accept(req["meta"], req["data"])
    elif op == "query":
        result = b.query(req["text"])
    elif op == "sensor_replay":
        result = b.replay_sensor(
            req["target"], req["session"], req["fields"], req["depth"]
        )
    elif op == "snapshot":
        result, _ = b.snapshot(req["target"])
    else:
        raise ValueError("unsupported operation")
    return result


def serve():
    b = Bridge()
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        start = time.monotonic()
        try:
            result = dispatch(b, json.loads(line))
            reply = json.dumps(
                dict(result=result, orin_ms=(time.monotonic() - start) * 1000),
                allow_nan=False,
            )
        except Exception as exc:
            # Never echo the request, transcript or arbitrary exception text.
            reply = json.dumps(
                dict(
                    error=type(exc).__name__, orin_ms=(time.monotonic() - start) * 1000
                )
            )
        # A broken transport must still terminate the worker.
        print(reply, flush=True)


if __name__ == "__main__":
    serve()
