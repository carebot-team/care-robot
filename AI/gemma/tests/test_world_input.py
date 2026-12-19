import unittest
import numpy as np
from gemma.integration.world_input import Bridge, CameraPerceptionPacket, TTL


class TestWorldInput(unittest.TestCase):
    def setUp(self):
        self.t = 100.0
        self.b = Bridge(lambda: self.t)
        self.a = "오른쪽 사람"
        self.m = self.b.start("sample", [self.a])[self.a]
        self.f = dict(person="YES", pose="STAND", event="책 읽기", relation="책상 옆")

    def test_expire(self):
        self.b.accept(self.m, self.f)
        self.t += 11
        x = self.b.query("그 사람 어디 있어?")
        self.assertIn("책상 옆", x["answer"])
        self.assertNotIn("책 읽기", x["answer"])
        self.assertAlmostEqual(x["input"]["vector"][52], 1 / 12)
        y = self.b.query("뭐해?")
        self.assertIn("책 읽기", y["answer"])
        self.assertEqual(x["observation_id"], y["observation_id"])
        self.t += 1
        self.assertEqual(TTL, 12)
        self.assertEqual(self.b.query("어디 있어?")["status"], "refresh")
        self.assertFalse(any(self.b.snapshot(self.a)[0]["vector"][52:]))

    def test_channels(self):
        f = dict(
            self.f,
            room_type="kitchen",
            owner_visitor_rapport=0,
            person_intent_to_robot=-0.5,
            scene_social_tone=0.4,
            fall_semantic_conf=0.25,
            visual_hazard_score=0.2,
            vlm_appearance_match=0.75,
            confidence=1,
            request_id="fake",
            observed_at=103,
        )
        self.b.accept(self.m, f)
        self.t += 6
        snap, (v, depth) = self.b.snapshot(self.a)
        self.assertEqual(snap["current"]["request_id"], self.m["request_id"])
        self.assertTrue(all(snap["mask"].values()))
        np.testing.assert_allclose(v[52:59], [0.5, 0, 0.125, -0.25, 0.375, 0.2, 0.1])
        self.assertGreater(v[59], 0)
        self.assertEqual(depth.shape, (1, 64, 64))
        self.assertEqual(v.shape, (60,))
        self.b.query("그 사람 어디 있어?")
        np.testing.assert_array_equal(v, self.b.snapshot(self.a)[1][0])

    def test_hidden(self):
        self.b.accept(self.m, self.f)
        self.t += 1
        self.b.accept(
            self.b.issue(self.a), dict(person="YES", pose="UNKNOWN", confidence=1)
        )
        x = self.b.query("그 사람 자세는?")
        self.assertEqual(x["status"], "uncertain")
        self.assertEqual(x["input"]["last_pose_history"]["pose"], "STAND")
        self.assertFalse(x["input"]["mask"]["person_intent_to_robot"])
        self.t += 1
        self.b.accept(self.b.issue(self.a), dict(self.f, person="NO"))
        self.assertEqual(self.b.query("어디 있어?")["status"], "not_visible")

    def test_stale(self):
        self.t += 1
        m = self.b.issue(self.a)
        self.b.accept(m, self.f)
        self.assertEqual(self.b.accept(self.m, self.f)["reason"], "out_of_order")
        self.assertNotEqual(self.b.accept(m, self.f)["reason"], "accepted")
        self.t += 1
        m = self.b.issue(self.a)
        self.t += 42
        self.assertEqual(self.b.accept(m, self.f)["reason"], "expired")
        m = self.b.issue(self.a)
        self.b.start("another", [self.a])
        self.assertEqual(self.b.accept(m, self.f)["reason"], "unbound")
        self.t = 1
        self.assertEqual(self.b.query("그 사람 자세는?")["status"], "no_scene")

    def test_sensor(self):
        camera = CameraPerceptionPacket(
            stamp=self.t,
            person_detected=True,
            person_id=self.a,
            fall_level="confirmed",
            qwen_action="wave",
        )
        camera.depth_grid.fill(0.35)
        self.assertEqual(self.b.sensor(self.a, self.m["session"], camera), "accepted")
        before, (v, d) = self.b.snapshot(self.a)
        self.assertEqual(
            self.b.accept(self.m, dict(self.f, fall_state="none"))["reason"],
            "sensor_conflict",
        )
        after, (w, h) = self.b.snapshot(self.a)
        np.testing.assert_array_equal(v[:52], w[:52])
        np.testing.assert_array_equal(d, h)
        self.assertEqual(self.b.tracks[self.a].agg.camera.fall_level, "confirmed")
        self.t += 1
        self.b.accept(self.b.issue(self.a), self.f)
        self.t += 1
        self.assertEqual(
            self.b.sensor(
                self.a,
                self.m["session"],
                CameraPerceptionPacket(
                    stamp=self.t, person_id=self.a, person_detected=False
                ),
            ),
            "sensor_conflict",
        )
        self.assertEqual(self.b.query("어디 있어?")["status"], "refresh")

    def test_multi(self):
        l = "왼쪽 사람"
        m = self.b.start("pair", [l, self.a])
        self.b.accept(m[self.a], self.f)
        self.b.accept(m[l], dict(self.f, relation="문 앞", event="손 흔들기"))
        self.assertEqual(self.b.query("그 사람 어디 있어?")["status"], "clarify")
        self.assertIn("문 앞", self.b.query("왼쪽 사람 어디 있어?")["answer"])
        self.assertIn("손 흔들기", self.b.query("그 사람 뭐 해?")["answer"])
        self.assertIn("책 읽기", self.b.query("오른쪽 사람 어디서 뭐 해?")["answer"])
        self.assertEqual(
            self.b.query("무엇을 먼저 했어?")["status"], "sequence_required"
        )
        self.assertEqual(self.b.query("그 사람에게 가 줘")["status"], "blocked")
        self.assertFalse(self.b.query("그 사람에게 가 줘")["issued"])
        self.assertEqual(self.b.query("오늘 뭐 할까?")["status"], "dialogue")

    def test_invalid(self):
        for t in (None, -1, 101.0, float("nan")):
            self.assertNotEqual(
                self.b.accept(dict(self.b.issue(self.a), observed_at=t), self.f)[
                    "reason"
                ],
                "accepted",
            )
        self.assertNotEqual(
            self.b.accept(self.m, dict(self.f, kind="prediction"))["reason"], "accepted"
        )
        self.assertIsNone(self.b.snapshot(self.a)[0]["current"])


if __name__ == "__main__":
    unittest.main()
