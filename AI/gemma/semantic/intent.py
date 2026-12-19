import re


def intent(q):
    if re.search("먼저|달라|이후|전후|순서|처음|나중", q):
        return "T"
    if re.search("접근|다가가|이동|가 줘|가지 마", q):
        return None
    if re.search("색깔|무슨 색|나이|가격|소유|주인|이유|왜|시각|몇 시|전화|이름", q):
        return "U"
    parts = []
    for pat, k in [
        ("보여|보이|등장", "V"),
        ("어디|위치|옆에|앞에", "L"),
        ("앉아|서 있어|자세", "P"),
        ("하고 있|행동|들고|하는지|동작", "A"),
        ("어떤 방|장소 종류", "R"),
    ]:
        if re.search(pat, q):
            parts.append(k)
    if "P" in parts and "보이지 않으면" in q and "V" in parts:
        parts.remove("V")
    return "".join(parts) or None
