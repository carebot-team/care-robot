"""받아쓴 말이 이상할 때 소리와 앞 대화로 실제로 하신 말을 짐작한다.

소리가 비슷한 평소 말을 코드가 찾고, 그중 무엇이 앞뒤에 맞는지는 대화 모델이 고른다. 모델에게 그냥 고쳐 쓰라고 하면
"나 힘심해"를 "나 힘들어"로 바꾸고 멀쩡한 말도 건드렸다 (2027-01-02).
짐작해서 대답하라는 지시를 대화 지시에 더하는 것도 해 봤는데, "무르피 시큰거녀"에 아프냐고 하던 것을 못 들었다고 해서 뺐다.
위험한 말(숨, 쓰러짐, 살려줘)과 "약 먹었어"는 짐작하지 않는다. 틀리면 위험하거나 안 드신 약이 드신 것으로 기억된다.
"""
import re

FIRST = "ㄱㄱㄴㄷㄷㄹㅁㅂㅂㅅㅅ ㅈㅈㅈㄱㄷㅂㅎ"       # 된소리·거센소리는 예사소리와 같게 본다. 첫소리 ㅇ은 소리가 없다
VOWEL = ["ㅏ", "ㅔ", "ㅑ", "ㅔ", "ㅓ", "ㅔ", "ㅕ", "ㅔ", "ㅗ", "ㅘ", "ㅚ", "ㅚ", "ㅛ", "ㅜ", "ㅝ", "ㅚ", "ㅟ", "ㅠ", "ㅡ", "ㅣ", "ㅣ"]
LAST = ["", "ㄱ", "ㄱ", "ㄱ", "ㄴ", "ㄴ", "ㄴ", "ㄷ", "ㄹ", "ㄱ", "ㅁ", "ㄹ", "ㄹ", "ㄹ", "ㅂ", "ㄹ", "ㅁ", "ㅂ", "ㅂ", "ㅅ", "ㅅ", "ㅇ", "ㅈ", "ㅈ", "ㄱ", "ㄷ", "ㅂ", ""]

CLOSE = {frozenset(pair) for pair in ("ㅗㅚ", "ㅗㅓ", "ㅡㅜ", "ㅡㅓ", "ㅏㅓ", "ㅔㅚ", "ㅗㅝ", "ㅓㅝ")}      # 흐리면 비슷하게 들리는 모음은 반만 틀린 것으로 센다

COMMON = """심심해/나 심심해/배고파/나 배고파/목말라/졸려/피곤해/추워/더워/너무 더워/화장실 가고 싶어/물 좀 줘/잠이 안 와/입맛이 없어
허리가 아파/무릎이 아파/다리가 아파/머리가 아파/배가 아파/무릎이 시큰거려/무릎이 쑤셔/허리가 쑤셔/어깨가 아파/손목이 아파/목이 아파/눈이 아파/이가 아파/다리가 저려/손이 저려/어지러워/외로워/슬퍼/무서워
오늘 날씨 어때/날씨 어때/내일 날씨 어때/지금 몇 시야/오늘 며칠이야/오늘 무슨 요일이야/이름이 뭐야/내 이름이 뭐야/내가 뭐라고 했더라
이거 뭐게/이게 뭐야/이거 무슨 색이야/이거 무슨 색이게/손에 들고 있는 거 뭐게/내가 지금 손에 들고 있는 거 뭐게/내 손에 있는 거 뭐게
약 먹었나/나 약 먹었나/가스 불 껐나/나 가스 불 껐나 기억이 안 나/넘어지지 않게 해줘/넘어지지 않게 잡아줘
재미있는 이야기 해줘/옛날이야기 해줘/노래 불러줘/저녁 메뉴 추천해줘/점심 메뉴 추천해줘/메뉴 추천해줘/다른 메뉴/다른 메뉴 추천해줘/오늘 뭐 할까/이름이 뭐게/내 이름이 뭐게/지금 날씨 어때
다시 말해 줘/뭐라고/고마워/미안해/사랑해/안녕/잘 자/바보야/조용히 해/시장 갔다 왔어/산책 갔다 왔어/사과 하나 샀어""".replace("\n", "/").split("/")
OFFERED = "싫어/싫다고/하기 싫어/하기 싫다고/안 할래/좋아/그래/다른 거/다른 거 추천해줘".split("/")      # "~ 어떠세요?" 뒤
MEAL = "응, 먹었어/{0} 먹었어/나 {0} 먹었어/아직 안 먹었어/안 먹었어/맛있게 먹었어".split("/")      # "점심은 드셨어요?" 뒤
NEAR, ALIKE = .68, .86          # 이만큼 비슷하면 모델에게 묻고, 모델이 없으면 ALIKE를 넘을 때만 바꾼다
NOT = re.compile(r"안 |못 |않|말고")       # "안 아파"를 "아파"로 바꾸지 않는다
PAST, LATER = re.compile(r"[가-힣]*(?:었|았|했|팠|났|샀|갔|왔|봤|렸|였|웠)"), re.compile(r"[을할갈볼살줄올] ?(?:거|게|래)")
LONGEST = 24                    # 긴 말은 몇 글자 틀려도 모델이 알아듣는다

CHOOSE = ("음성 인식이 발음이 흐린 어르신의 말을 소리가 비슷한 다른 말로 잘못 적기도 해. 로봇이 방금 한 말과 받아쓴 말을 보고, "
          "어르신이 실제로 하셨을 말의 번호 하나만 적어. 받아쓴 말이 그대로 뜻이 통하면 1번을 골라.")


def sounds(text):
    """소리 나는 대로 늘어놓은 낱소리. 이어 읽는 말(먹었어=머거써)은 같아진다"""
    out = []
    for char in text:
        code = ord(char) - 0xAC00
        if 0 <= code < 11172:
            out += [FIRST[code // 588].strip(), VOWEL[code // 28 % 21], LAST[code % 28]]
    return [sound for sound in out if sound]


def likeness(a, b):
    a, b = sounds(a), sounds(b)
    if not a or not b:
        return 0.0
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        before, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            before, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, before + (0 if x == y else .5 if frozenset((x, y)) in CLOSE else 1))
    return 1 - row[-1] / max(len(a), len(b))


def letters(text):
    return re.sub(r"[^가-힣]", "", text or "")


def same_sense(text, word):
    """"안 아파"를 "아파"로, "배고팠어"를 "배고파"로, "점심 먹을 거야"를 "점심 먹었어"로 바꾸지 않게 거른다"""
    return (bool(NOT.search(text)) == bool(NOT.search(word)) and not (PAST.search(text) and not PAST.search(word))
            and not (LATER.search(text) and not LATER.search(word)))


def near_words(text, line):
    """(비슷한 정도, 평소 말) 두 개까지. line은 모비가 방금 한 말"""
    said = letters(text)
    if not 2 <= len(said) <= LONGEST or "괜찮으세요" in line:      # 넘어진 뒤 대답은 짐작하지 않는다
        return []
    words = list(COMMON)
    meal = re.search(r"(아침|점심|저녁)[^.?!]{0,8}드셨", line)
    if meal:
        words += [word.format(meal[1]) for word in MEAL]
    if "어떠세요" in line:
        words += OFFERED
    if any(letters(word) == said for word in words):
        return []
    near = sorted(((likeness(said, word), word) for word in words if same_sense(text, word)), reverse=True)
    return [(how, word) for how, word in near[:2] if how >= NEAR]


def guess(text, line, ask=None):
    """실제로 하셨을 말. 그대로가 맞거나 모르겠으면 None. ask(지시, 물음)은 대화 모델"""
    near = near_words(text, line or "")
    if not near:
        return None
    if near[0][0] == 1:                       # 소리가 똑같고 적는 법만 다르다
        return near[0][1]
    if ask is None:
        return near[0][1] if near[0][0] >= ALIKE else None
    choices = [text, *(word for _, word in near)]
    listed = "\n".join(f"{i}. {word}" for i, word in enumerate(choices, 1))
    found = re.search(r"\d", ask(CHOOSE, f"로봇: {line or '(없음)'}\n받아쓴 말: {text}\n{listed}\n번호:") or "")
    number = int(found[0]) if found else 1
    return choices[number - 1] if 2 <= number <= len(choices) else None
