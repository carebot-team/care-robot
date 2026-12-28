import pytest

from care_emotion.reply_rules import classify


@pytest.mark.parametrize("text, expected", [
    ("괜찮아요", "ok"), ("일어났어", "ok"), ("안 아파", "ok"), ("일어날 수 있어", "ok"),
    ("다친 데 없어", "ok"), ("다친 데가 없어요", "ok"), ("아픈 곳은 없어", "ok"),
    ("도와주세요", "help"), ("괜찮지 않아", "help"), ("가슴이 답답해", "help"),
    ("안 다쳤는데 어지러워", "help"),
    ("못 일어나겠어", "urgent"), ("괜찮은데 일어날 수가 없어", "urgent"), ("안 아픈데 못 일어나", "urgent"),
    ("119 불러줘", "urgent"), ("쓰러졌어", "urgent"), ("숨을 못 쉬겠어", "urgent"),
    ("네", None), ("뭐라고?", None), ("", None), (None, None),
])
def test_classify(text, expected):
    assert classify(text) == expected
