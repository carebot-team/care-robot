"""로봇이 몸으로 못 하는 음식 약속을 권하는 말로 바꾸는지 확인한다. robot_runtime은 카메라 모듈이 필요해 규칙만 꺼내 본다."""

from pathlib import Path
import re
import unittest

SOURCE = (Path(__file__).resolve().parents[2] / "orin/robot_runtime.py").read_text(encoding="utf-8")
RULES = {"re": re}
exec(re.search(r"^COOK_PROMISE = .*?(?=^THING_TALK)", SOURCE, re.S | re.M).group(0), RULES)
offer_only = RULES["offer_only"]
exec(re.search(r"^PROMISE_BODY = .*?(?=^PROMISE_HELP)", SOURCE, re.S | re.M).group(0), RULES)
cannot_do = RULES["cannot_do"]


class FoodPromise(unittest.TestCase):
    def test_promises_become_suggestions(self):   # 앞의 두 개는 2026-12-30 실제로 한 말
        for said, wanted in (
            ("따뜻한 국물이 생각나시나요? 곰탕이나 소고기 무국을 끓여 드릴까요?",
             "따뜻한 국물이 생각나시나요? 곰탕이나 소고기 무국 어떠세요?"),
            ("오늘 저녁 식사로 따뜻한 국을 드릴까요?", "오늘 저녁 식사로 따뜻한 국 어떠세요?"),
            ("제가 죽을 만들어 드릴게요.", "죽 어떠세요?"),
            ("식사를 준비해 드릴게요.", "식사 어떠세요?"),
        ):
            self.assertEqual(offer_only(said), wanted)

    def test_things_the_robot_can_do_are_kept(self):
        for said in ("제가 이야기 들어 드릴게요.", "제가 옆에 있을게요.", "바로 알려 드릴게요.", "말동무가 되어 드릴게요.",
                     "곰탕 어떠세요?", "물을 드시는 건 어떠세요?"):
            self.assertEqual(offer_only(said), said)

    def test_promises_beyond_the_robot_are_found(self):
        for said in (
            "제가 방을 청소해 드릴게요.", "이불을 덮어 드릴까요?", "어깨를 주물러 드릴게요.", "제가 꼭 안아 드릴게요.",
            "음악을 틀어 드릴까요?", "불을 꺼 드릴게요.", "창문을 열어 드릴까요?", "배달을 시켜 드릴까요?", "병원을 예약해 드릴게요.",
            "따님께 전화해 드릴까요?", "보호자분께 알려 드릴게요.", "119를 불러 드릴게요.", "7시에 깨워 드릴게요.",
            "이따 약 드실 시간을 알려 드릴게요.", "8시에 알려 드릴게요.", "화장실까지 데려다 드릴게요.", "과일을 사 드릴게요.",
            "사진을 찍어 드릴까요?", "음악을 들려 드릴게요.", "영상을 보여 드릴까요?", "인터넷에서 검색해 드릴게요.",
            "뉴스를 알려 드릴까요?", "문을 잠가 드릴게요.", "택배를 받아 드릴게요.", "휴대폰을 충전해 드릴게요.", "옷을 입혀 드릴게요.",
            "약을 발라 드릴게요.", "혈압을 측정해 드릴게요.", "송금해 드릴게요.", "편지를 써 드릴까요?", "제가 청소할게요.",
            "설거지를 해 놓을게요.", "물을 가져올게요.", "약국에 다녀올게요.", "불을 켜 놓을게요.", "병원에 모시고 갈게요.",
            "옛날이야기를 들려 드릴까요?", "무슨 이야기를 들려드릴까요?", "재미있는 이야기를 해 드릴까요?",
            "노래를 불러 드릴까요?", "제가 노래 한 곡 들려 드릴게요.", "자장가 불러 드릴까요?",
            "안경을 찾아 드릴게요.", "함께 책을 읽어드릴까요?", "제가 신문을 읽어 드릴게요.",
        ):
            self.assertTrue(cannot_do(said), said)

    def test_words_and_company_are_not_promises_beyond_it(self):
        for said in (
            "좋아하는 노래를 불러 보시는 건 어떠세요?", "좋아하시는 노래가 있으세요?",
            "어릴 적 이야기를 들려 주시겠어요?", "저랑 이야기 나누실래요?",
            "제가 듣고 있을게요.", "이야기를 할게요.", "제가 지켜보고 있을게요.", "같이 이야기할까요?",
            "힘을 내 볼까요?", "산책을 다녀오시는 건 어떠세요?", "사랑해 드릴게요.", "신경 써 드릴게요.", "감사하겠습니다.",
            "제가 이야기 들어 드릴게요.", "날씨를 알려 드릴게요.",
            "제가 옆에 있을게요.", "말동무가 되어 드릴게요.", "보호자분께 꼭 알려 주세요.", "따님께 전화해 보시는 건 어떠세요?",
            "책을 읽어 보시는 건 어떠세요?",
            "음악을 들어 보시는 건 어떠세요?", "창문을 열어 보시겠어요?", "끝말잇기를 같이 해 볼까요?", "제가 응원해 드릴게요.",
            "내일 날씨를 알려 드릴게요.", "감사드리겠습니다.", "편안하게 해 드릴게요.", "다시 말해 드릴까요?",
        ):
            self.assertFalse(cannot_do(said), said)
