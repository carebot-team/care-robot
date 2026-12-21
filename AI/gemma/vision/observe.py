"""Only current-frame queries. Never pass IDs or answers to the visual model."""

import re

from ..semantic.intent import intent


def observe(infer, target, files, questions):
    person = infer(
        f"사진에 {target}의 몸 일부라도 보이나요? 보이면 Y, 없으면 N만 답하세요.",
        files,
        "root ::= [YN]",
        5,
    )
    record = dict(
        person="YES"
        if person["text"] == "Y"
        else "NO"
        if person["text"] == "N"
        else "UNKNOWN",
        pose="UNKNOWN",
    )
    if record["person"] != "YES":
        return [person], record
    requested = "".join(intent(q) or "E" for q in questions)
    if "T" in requested:
        raise ValueError("requires video route")
    if "A" in requested and "L" not in requested and "E" not in requested:
        return describe_action(infer, person, files, target, record)
    keys = []
    guide = []
    if "A" in requested or "E" in requested:
        keys.append("event")
        guide.append("행동: 구체적 대상과 동작을 합쳐서 한 구절로")
    if "L" in requested or "E" in requested:
        keys.append("relation")
        guide.append("위치: 배경의 구체적 사물명과 앞·옆·위 등 관계")
    if not keys and "P" not in requested:
        return [person], record
    q = (
        "그 사람에 대해 각 줄 10자 이내로 답하세요.\n"
        + "\n".join(guide)
        + "\n자세: 좌면 지지 앉음, 다리 지지 서있음, 근거 부족 모름. 보이지 않으면 모름."
    )
    lines = ['"' + label.split(":")[0] + ': " phrase' for label in guide] + [
        '"자세: " ("앉음" | "서있음" | "모름")'
    ]
    grammar = (
        "root ::= "
        + r' "\n" '.join(lines)
        + "\n"
        + r"phrase ::= [가-힣A-Za-z0-9 ]{1,20}"
    )
    v = infer(q, files, grammar, 48, person)
    if v["raw"]["choices"][0]["finish_reason"] == "stop":
        lines = v["text"].splitlines()
        if len(lines) == len(keys) + 1:
            record["pose"] = {"앉음": "SIT", "서있음": "STAND"}.get(
                lines[-1].split(":")[-1].strip(), "UNKNOWN"
            )
            for k, line in zip(keys, lines):
                val = line.partition(":")[2].strip()
                if val and not re.search(
                    "모름|알 수 없|불명|판단불가|확인 불|^없음$", val
                ):
                    record[k] = val
    return [person, v], record


def describe_action(infer, person, files, target, d):
    q = f"""이 사진에서 {target}의 자세와 행동을 알려 주세요.
자세는 다리로 서 있으면 기립, 앉은 면이 보이면 착석, 상체만 보이면 모름.
무엇을 하고 있나요? 무엇을 어떻게 하는지 구체적인 물체 이름을 포함하세요. 물체가 불분명하면 보이는 몸짓만 쓰세요."""
    grammar = r"""root ::= "자세: " ("착석" | "기립" | "모름") "\n행동: " [가-힣A-Za-z0-9 ]{1,24}"""
    v = infer(q, files, grammar, 48, person)
    if v["raw"]["choices"][0]["finish_reason"] == "stop":
        pose, event = v["text"].splitlines()
        d["pose"] = {"착석": "SIT", "기립": "STAND"}.get(
            pose.partition(":")[2].strip(), "UNKNOWN"
        )
        value = event.partition(":")[2].strip()
        if value and not re.search("모름|알 수 없|불명|판단불가|확인 불|^없음$", value):
            d["event"] = value
    return [person, v], d
