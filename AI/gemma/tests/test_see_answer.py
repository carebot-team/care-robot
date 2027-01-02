"""보이는 것을 물으면 카메라 사진을 보고 답하고, 안 보이면 안 보인다고 하는지 (1/2 가빈)"""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "orin"))
import robot_runtime as rt  # noqa: E402


class SeeAnswer(unittest.TestCase):
    def ask(self, said, answer="빨간 컵이에요.", photo=b"jpeg", backup=False, st=None):
        self.sent = []

        def urlopen(request, timeout):
            self.sent.append(json.loads(request.data))
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": answer}}]}).encode())

        with patch.object(rt, "PHOTO", lambda: photo), patch.object(rt, "slm_route", lambda: (rt.SLM_URL, backup)), \
                patch.object(rt.urllib.request, "urlopen", urlopen):
            return rt.see_answer(said, st)

    def test_looks_at_the_photo(self):
        for said in ("이거 무슨 색이야?", "내 옷 무슨 색이야?", "이거 뭐야?", "지금 내 손에 뭐 있어?", "내가 뭐 들고 있어?",
                     "나 뭐 입고 있어?", "내 뒤에 누구 있어?", "이 컵 색깔이 뭐야?", "지금 뭐가 보여?", "저게 뭐야?"):
            self.assertEqual(self.ask(said), "빨간 컵이에요.", said)
            self.assertTrue(self.sent[0]["messages"][1]["content"][0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_sends_zoomed_parts(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("cv2 없음")
        photo = cv2.imencode(".jpg", np.full((480, 640, 3), 200, np.uint8))[1].tobytes()
        self.ask("이거 뭐야?", photo=photo)
        self.assertEqual([p["type"] for p in self.sent[0]["messages"][1]["content"]], ["image_url"] * 5 + ["text"])
        for said in ("내 뒤에 누구 있어?", "이거 무슨 색이야?"):
            self.ask(said, photo=photo)
            self.assertEqual([p["type"] for p in self.sent[0]["messages"][1]["content"]], ["image_url", "text"], said)

    def test_other_questions_do_not_use_the_camera(self):
        for said in ("손에 힘이 없는데 왜 그러지?", "하늘은 무슨 색이야?", "너는 무슨 색 좋아해?", "내일 뭐 입고 나가지?", "뭐 먹을까?",
                     "손에 물집이 왜 생기지?", "무거운 거 들고 다녀도 돼?", "약 먹었어?", "오늘 시장 갔다 왔어"):
            self.assertIsNone(self.ask(said), said)
            self.assertEqual(self.sent, [], said)

    def test_says_it_cannot_see(self):
        for answer in ("잘 안 보여요.", "사진이 흐려서 모르겠어요.", "", TimeoutError(), OSError()):
            self.assertIn(self.ask("이거 무슨 색이야?", answer), rt.CANNOT_SEE)
        self.assertIn(self.ask("이거 무슨 색이야?", photo=None), rt.CANNOT_SEE)
        self.assertIn(self.ask("이거 무슨 색이야?", backup=True), rt.CANNOT_SEE)      # Orin의 작은 모델은 사진을 못 본다
        self.assertEqual(self.sent, [])

    def test_dark_photo_and_nobody(self):
        with patch.object(rt, "too_dark", lambda photo: True):
            self.assertIn(self.ask("이거 무슨 색이야?", "검은색이에요."), rt.TOO_DARK)      # 1/2 깜깜한 사진에 실제로 한 말
        self.assertEqual(self.sent, [])
        self.assertIn(self.ask("내 뒤에 누구 있어?", "사람은 안 보여요."), rt.NOBODY)
        self.assertFalse(rt.too_dark(b"jpeg"))

    def test_misheard_what_is_in_my_hand(self):           # 1/2 실제로 받아쓴 말
        from voice_vision_chat_whisper import unslur
        for said in ("손에 들고 있는 거 먹에.", "내 손에 있는 거 먹에.", "내가 지금 손에 들고 있는 거 먹여.", "지금... 지금 뭐들고 빌게."):
            self.assertEqual(self.ask(unslur(said)), "빨간 컵이에요.", unslur(said))
        for said in ("밥 먹게 해줘.", "약 먹여 줘.", "손에 물 묻었어."):
            self.assertEqual(unslur(said), said)

    def test_asked_about_its_own_face(self):
        with patch.object(rt, "FALL_WORRY", lambda: True):
            for said in ("너 근데 왜 걱정하고 있니? 표정이 안 좋아.", "아니 근데 왜 표정은 걱정이냐고.", "표정이 무서워."):
                self.assertIn(rt.face_answer(said), rt.FALL_FACE, said)
        with patch.object(rt, "FALL_WORRY", None):
            self.assertIn(rt.face_answer("너 표정이 왜 그래?"), rt.PLAIN_FACE)
        for said in ("내 표정 어때 보여?", "내 얼굴이 왜 이렇게 부었지?", "우리 딸 표정이 안 좋아", "걱정이 많아", "나 슬퍼"):
            self.assertIsNone(rt.face_answer(said), said)

    def test_never_names_medicine_or_says_it_is_fine_to_eat(self):
        for said in ("이거 무슨 약이야?", "이 약 뭐야?"):
            self.assertIn(self.ask(said), rt.MEDICINE_SEEN)
        self.assertIn(self.ask("이거 뭐야?", "흰색 알약이에요."), rt.MEDICINE_SEEN)
        self.assertIn(self.ask("이거 먹어도 돼?", "네, 드셔도 돼요."), rt.EAT_ASK)
        self.assertIsNone(rt.IS_MEDICINE.search("약간 붉은 컵이에요"))


if __name__ == "__main__":
    unittest.main()
