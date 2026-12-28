import pytest

from care_emotion.reply_rules import classify


@pytest.mark.parametrize("text, expected", [
    ("괜찮아요", "ok"), ("일어났어", "ok"), ("안 아파", "ok"), ("일어날 수 있어", "ok"),
    ("다친 데 없어", "ok"), ("다친 데가 없어요", "ok"), ("아픈 곳은 없어", "ok"),
    ("도와주세요", "help"), ("괜찮지 않아", "help"), ("가슴이 답답해", "help"),
    ("안 다쳤는데 어지러워", "help"),
    ("못 일어나겠어", "urgent"), ("괜찮은데 일어날 수가 없어", "urgent"), ("안 아픈데 못 일어나", "urgent"),
    ("119 불러줘", "urgent"), ("쓰러졌어", "urgent"), ("숨을 못 쉬겠어", "urgent"),
    # 괜찮다는 말이 들어 있지만 괜찮지 않은 대답
    ("괜찮지가 않아", "help"), ("괜찮지는 않아", "help"), ("괜찮진 않아", "help"), ("괜찮질 않아", "help"),
    ("괜찮은 게 아니야", "help"), ("괜찮은 건 아니야", "help"), ("괜찮은지 모르겠어", "help"),
    ("멀쩡하지 않아", "help"), ("안 멀쩡해", "help"), ("문제 없지 않아", "help"), ("안 일어났어", "help"),
    ("일어날 수 있을지 모르겠어", "help"), ("안 아픈 데가 없어", "help"),
    # 전에는 못 알아듣던 대답
    ("못 움직이겠어", "urgent"), ("움직이지 못하겠어", "urgent"), ("움직이지도 못하겠어", "urgent"),
    ("일으켜 줘", "help"), ("머리를 부딪혔어", "help"), ("안 다쳤는데 머리를 부딪혔어", "help"),
    ("일어나기 힘들어", "help"), ("일어나기가 힘들어", "help"), ("움직이기 힘들어", "help"),
    # 그대로 괜찮은 대답
    ("괜찮은 거 같아", "ok"), ("괜찮지 그럼", "ok"), ("멀쩡해", "ok"), ("문제 없어", "ok"),
    ("혼자 일어났어", "ok"), ("안 부딪혔어", "ok"), ("부딪힌 데 없어", "ok"),
    ("네", None), ("뭐라고?", None), ("", None), (None, None),
])
def test_classify(text, expected):
    assert classify(text) == expected
