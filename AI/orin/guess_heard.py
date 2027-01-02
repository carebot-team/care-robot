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

# 혀가 둔하면 바뀌는 소리(ㅅ·ㅈ→ㄷ, ㄹ 빠짐)와 비슷하게 들리는 모음은 덜 틀린 것으로 센다. 일부러 흐리게 만든 189마디를
# PC Whisper에 들려주니 뜻을 몰라도 "팀팀해", "티장 갔다 왔어"처럼 소리는 그대로 적었다 (1/2)
CLOSE = {frozenset(pair): cost for pairs, cost in (
    ("ㅗㅚ ㅗㅓ ㅡㅜ ㅡㅓ ㅏㅓ ㅔㅚ ㅗㅝ ㅓㅝ ㅜㅝ ㅣㅟ ㅘㅏ ㅕㅓ ㅕㅔ ㅑㅏ ㅛㅗ ㅠㅜ ㅡㅣ", .5), ("ㅅㄷ ㅈㄷ ㅅㅈ", .35), ("ㄹㄴ ㄹㄷ ㅇㄴ ㅁㄴ ㅁㅇ ㅂㅁ ㄱㄷ ㄱㅎ ㄱㅇ ㅂㄷ", .6)) for pair in pairs.split()}
DROPS = {"ㅎ": .4, "ㄹ": .5, "ㅇ": .5, "ㄱ": .7, "ㄷ": .7, "ㅂ": .7, "ㅅ": .7}      # 빠지거나 끼어들기 쉬운 소리

COMMON = """심심해/나 심심해/심심하다/배고파/나 배고파/배불러/목말라/졸려/피곤해/힘들어/추워/더워/너무 더워/너무 추워/화장실 가고 싶어/물 좀 줘/물 좀 치워/물 마시고 싶어
잠이 안 와/잘 잤어/잘 못 잤어/잠을 못 잤어/입맛이 없어/입맛이 없어서 안 먹었어/소화가 안 돼/속이 안 좋아/속이 쓰려/기운이 없어/몸이 안 좋아/감기 걸렸어/열이 나/기침이 나/어지러워/머리가 어지러워
다리가 저려/손이 저려/무릎이 시큰거려/무릎이 쑤셔/허리가 쑤셔/눈이 침침해/눈이 침침해서 못 해/귀가 잘 안 들려/잘 안 들려/잘 안 보여
외로워/나 외로워/혼자 있으니까 외로워/슬퍼/무서워/속상해/화가 나/짜증 나/우울해/기분이 좋아/나 오늘 기분이 좋아/기분이 안 좋아/행복해
오늘 날씨 어때/날씨 어때/내일 날씨 어때/지금 날씨 어때/내일 비 와/오늘 추워/지금 몇 시야/오늘 며칠이야/오늘 무슨 요일이야/오늘 무슨 날이야
이름이 뭐야/이름이 뭐게/너 이름이 뭐야/내 이름이 뭐야/내 이름이 뭐게/내가 누구야/내가 뭐라고 했더라/너는 누구야/너 몇 살이야/밥 먹었어
이거 뭐게/이게 뭐야/이거 뭐야/이거 무슨 색이야/이거 무슨 색이게/손에 들고 있는 거 뭐게/내가 지금 손에 들고 있는 거 뭐게/내 손에 있는 거 뭐게/나 지금 뭐 하고 있게
약 먹었나/나 약 먹었나/약 먹었나 기억이 안 나/약 먹을 시간이야/가스 불 껐나/나 가스 불 껐나 기억이 안 나/문 잠갔나/넘어지지 않게 해줘/넘어지지 않게 잡아줘
이야기 해줘/재미있는 이야기 해줘/재미있는 이야기 하나 해줘/재미있는 이야기 하나만 해줘/옛날이야기 해줘/하나 더 해줘/재미없어/재미있다/노래 불러줘/노래 틀어줘/속담 놀이 하자
메뉴 추천해줘/아침 메뉴 추천해줘/점심 메뉴 추천해줘/저녁 메뉴 추천해줘/다른 메뉴/다른 메뉴 추천해줘/저녁 뭐 먹을까/점심 뭐 먹을까/오늘 뭐 할까/뭐 하고 놀까
다시 말해 줘/뭐라고/무슨 말이야/고마워/미안해/사랑해/안녕/안녕하세요/잘 자/잘 있어/바보야/조용히 해/시끄러워/그만해/이리 와/저리 가/어디 있어
시장 갔다 왔어/병원 갔다 왔어/오늘 병원 갔다 왔어/산책 갔다 왔어/복지관 갔다 왔어/교회 갔다 왔어/나 오늘 시장 갔다 왔어/시장 갔다 올게/산책 갔다 올게/나갔다 올게/집에 가고 싶어/밖에 나가고 싶어
텔레비전 켜줘/텔레비전 꺼줘/불 좀 켜줘/불 좀 꺼줘/창문 좀 열어줘/문 좀 열어줘/문 좀 닫아줘/전화해줘/전화하고 싶어/친구가 놀러 온대/친구 만났어/손님 왔어/머리 어때/옷 어때/나 어때/머리 잘랐어
은행 갔다 왔어/약국 갔다 왔어/미용실 갔다 왔어/고향 가고 싶어/여행 가고 싶어/병원 가기 싫어/목욕하고 싶어/커피 마시고 싶어/술 마시고 싶어/차 마시고 싶어/커피 한 잔 줘
버스 놓쳤어/버스 타고 왔어/안경이 안 보여/안경 어디 있지/리모컨 어디 있지/열쇠 어디 있지/핸드폰 어디 있지/신발 샀어/옷 샀어/모자 샀어/빨래 널었어/청소했어/설거지했어/목욕했어/운동했어
발이 시려/손이 시려/등이 가려워/다리가 부었어/오늘 너무 춥다/오늘 너무 덥다/오늘 날씨 좋다/비가 오네/비가 많이 오네/눈이 오네/드라마 재미있더라/라디오 틀어줘/텔레비전 보고 있어/이거 무슨 꽃이야/이거 무슨 맛이야
귀찮아/심심해 죽겠어/힘들어 죽겠어/그냥 대충 먹었어/이따 먹을 거야/딸이 반찬 해 왔어/손주가 학교 갔어/손주한테 전화 왔어/아들한테 전화 왔어/딸한테 전화 왔어/전화가 안 와/사과가 달아/무 샀어""".replace("\n", "/").split("/")
CARE = set(COMMON)           # 아래에 더하는 말(몸, 가족, 먹을 것)은 낱말 하나만 틀려도 뜻이 달라져 더 비슷해야 한다
BODY = "허리 무릎 다리 머리 배 어깨 손목 발목 목 눈 이 팔 손 발 가슴 등 귀 엉덩이".split()
FAMILY = "아들 딸 손주 손자 손녀 영감 할멈 며느리 사위 엄마 친구 동생".split()
FOODS = ("밥 국수 라면 죽 떡 빵 과일 사과 배 귤 감 바나나 딸기 포도 수박 고구마 감자 옥수수 배추 무 파 고추 콩 양파 대파 마늘 콩나물 시금치 두부 계란 우유 "
         "고등어 갈치 오징어 생선 고기 소고기 돼지고기 닭고기 김치 김밥 비빔밥 냉면 칼국수 수제비 만두 미역국 된장찌개 김치찌개 삼계탕 불고기 커피 과자").split()


def after(word, closed, open_):
    """받침에 맞는 조사를 붙인 말"""
    return word + (closed if (ord(word[-1]) - 0xAC00) % 28 else open_)


COMMON += [f"{after(part, '이', '가')} 아파" for part in BODY if part != "가슴"]      # 가슴은 위험한 말이라 넣지 않는다
COMMON += [said for who in FAMILY for said in (f"{after(who, '이', '가')} 보고 싶어", f"{who}한테 전화하고 싶어", f"{after(who, '이', '가')} 왔어", f"{after(who, '이', '가')} 온대")]
COMMON += [said for food in FOODS for said in (f"{food} 먹었어", f"{food} 샀어", f"{food} 하나 샀어", f"{food} 먹고 싶어")]
COMMON += [f"{food} 두 마리 샀어" for food in ("고등어", "갈치", "오징어")]
OFFERED = "싫어/싫다고/싫어 안 해/해볼까/그래 해볼까/해 볼게/못 해/나중에 할게/재미없어/하기 싫어/하기 싫다고/안 할래/좋아/그래/다른 거/다른 거 추천해줘".split("/")      # "~ 어떠세요?" 뒤
MEAL = "응, 먹었어/{0} 먹었어/나 {0} 먹었어/아직 안 먹었어/안 먹었어/맛있게 먹었어".split("/")      # "점심은 드셨어요?" 뒤
KNOWN = {re.sub(r"[^가-힣]", "", word) for word in [*COMMON, *OFFERED]}      # 들린 그대로 평소 말이면 모델에게 묻지 않는다
NEAR_SHORT, NEAR, NEAR_WORD = .7, .8, .88      # 다섯 글자까지 / 그보다 긴 말 / 더한 말. 낮추면 "신발"이 "대파"가 됐다
ALIKE = .9                      # 모델이 없으면 이만큼 비슷할 때만 바꾼다
FIX_ALIKE = .94                 # 모델이 고쳐 쓴 말은 이만큼 비슷할 때만 믿는다. 낮추면 "고향"이 "병원"이 됐다
NOT = re.compile(r"안 |못 |않|말고")       # "안 아파"를 "아파"로 바꾸지 않는다
PAST, LATER = re.compile(r"[가-힣]*(?:었|았|했|팠|났|샀|갔|왔|봤|렸|였|웠)"), re.compile(r"[을할갈볼살줄올] ?(?:거|게|래)")
TOOK = re.compile(r"약[^.?!]{0,4}먹었(?:어|다|지|거든|는데)")
KEEP = ("약", "숨", "가슴", "쓰러", "살려", "119", "일일구", "죽고", "죽을")
LONGEST = 24                    # 긴 말은 몇 글자 틀려도 모델이 알아듣는다

# 먼저 말이 되는지 묻는다. 묻지 않고 고르게 하면 "저녁 먹었어"를 "점심 먹었어"로, "손 들어봐"를 "손이 아파"로 바꿨다 (1/2).
# 멀쩡한 말 71개 중 66개를 그대로 두고, 잘못 받아쓴 말 76개 중 53개를 찾았다
MAKES_SENSE = "문장이 바르고 뜻이 통하는 한국어 말이면 O, 틀린 낱말이 있거나 뜻이 이상하면 X만 적어."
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
    """두 말의 소리가 비슷한 정도 (1이면 같다)"""
    a, b = sounds(a), sounds(b)
    if not a or not b:
        return 0.0
    row = [0.0]
    for y in b:
        row.append(row[-1] + DROPS.get(y, 1))
    for x in a:
        before, row[0], gone = row[0], row[0] + DROPS.get(x, 1), DROPS.get(x, 1)
        for j, y in enumerate(b, 1):
            before, row[j] = row[j], min(row[j] + gone, row[j - 1] + DROPS.get(y, 1), before + (0 if x == y else CLOSE.get(frozenset((x, y)), 1)))
    return 1 - row[-1] / max(len(a), len(b))


def letters(text):
    return re.sub(r"[^가-힣]", "", text or "")


def same_sense(text, word):
    """"안 아파"를 "아파"로, "배고팠어"를 "배고파"로, "점심 먹을 거야"를 "점심 먹었어"로 바꾸지 않게 거른다"""
    if re.match(r"\W*(?:네|니|너)(?:는|가|의)? ", text) and re.match("내|나", word):      # "네 이름이 뭐야?"는 모비에게 묻는 말이다. 소리는 "내"와 같다
        return False
    if any((word_ in text) != (word_ in word) for word_ in KEEP):      # 약, 숨, 가슴은 들린 대로 둔다
        return word.startswith(("약 먹었나", "나 약 먹었나")) and not re.search(r"약|먹었[어다]", text)
    return (bool(NOT.search(text)) == bool(NOT.search(word)) and not (PAST.search(text) and not PAST.search(word))
            and not (LATER.search(text) and not LATER.search(word)))


def once(text):
    """"힘심해 힘심해"처럼 되풀이한 말은 한 번만"""
    parts = [part for part in re.split(r"[\s.,!?~…]+", text or "") if part]
    for size in range(1, len(parts) // 2 + 1):
        if len(parts) % size == 0 and parts == parts[:size] * (len(parts) // size):
            return " ".join(parts[:size])
    return text


def can_guess(text, line):
    """넘어진 뒤 대답과 약을 드셨다는 말은 짐작하지 않는다"""
    return 2 <= len(letters(once(text))) <= LONGEST and "괜찮으세요" not in line and not TOOK.search(text)


def near_words(text, line):
    """(비슷한 정도, 평소 말) 세 개까지. line은 모비가 방금 한 말"""
    if not can_guess(text, line):
        return []
    said = letters(once(text))
    expected = []
    meal = re.search(r"(아침|점심|저녁)[^.?!]{0,8}드셨", line)
    if meal:
        expected += [word.format(meal[1]) for word in MEAL]
    if "어떠세요" in line:
        expected += OFFERED
    words = [*COMMON, *expected]
    if any(letters(word) == said for word in words):
        return []
    near = sorted(((likeness(said, word), word) for word in words if same_sense(text, word)), reverse=True)
    need = {word: (NEAR_SHORT if len(letters(word)) <= 5 else NEAR) if word in CARE or word in expected else NEAR_WORD for _, word in near[:6]}
    return [(how, word) for how, word in near[:6] if how >= need[word]][:3]


# 먼저 말이 되는지 묻는다. 묻지 않고 고르게 하면 "저녁 먹었어"를 "점심 먹었어"로, "손 들어봐"를 "손이 아파"로 바꿨다 (1/2).
# 멀쩡한 말 71개 중 66개를 그대로 두고, 잘못 받아쓴 말 76개 중 53개를 찾았다
MAKES_SENSE = "문장이 바르고 뜻이 통하는 한국어 말이면 O, 틀린 낱말이 있거나 뜻이 이상하면 X만 적어."
CHOOSE = ("음성 인식이 발음이 흐린 어르신의 말을 소리가 비슷한 다른 말로 잘못 적기도 해. 로봇이 방금 한 말과 받아쓴 말을 보고, "
          "어르신이 실제로 하셨을 말의 번호 하나만 적어. 받아쓴 말이 그대로 뜻이 통하면 1번을 골라.")
# 평소 말 목록에 없는 말은 모델이 고쳐 쓴다 (1/2 "톤주가 학교 갔어" → "손주가 학교 갔어", "병원 가기 티러" → "병원 가기 싫어")
FIX = ("음성 인식이 발음이 새는 어르신의 말을 소리 나는 대로 잘못 적었어. ㅅ과 ㅈ이 ㄷ이나 ㅌ으로 들리고, ㄹ과 ㅎ이 빠지기도 해. "
       "로봇이 방금 한 말을 참고해서, 소리가 가장 비슷하면서 뜻이 통하는 말로 고쳐 한 줄만 적어. 떠오르지 않으면 '모름'이라고 적어.")
FIX_LINE = "로봇: {}\n받아쓴 말: {}\n고친 말:"
FIX_SHOWN = [("네, 말씀하세요.", "톤녀가 그리워", "손녀가 그리워"), ("점심은 드셨어요?", "응 머거떠", "응 먹었어"), ("네, 말씀하세요.", "텅소기 돌려야디", "청소기 돌려야지"),
             ("네, 말씀하세요.", "티계가 멈텨떠", "시계가 멈췄어"), ("산책 어떠세요?", "다이가 아파터 모 가", "다리가 아파서 못 가"),
             ("네, 말씀하세요.", "굽투모", "모름"), ("네, 말씀하세요.", "워요일이 무튼 날이야", "월요일이 무슨 날이야")]


def guess(text, line, ask=None):
    """실제로 하셨을 말. 그대로가 맞거나 모르겠으면 None. ask(차례들, 글자 수)는 대화 모델의 대답"""
    line = line or ""
    near = near_words(text, line)
    if near and near[0][0] == 1:              # 소리가 똑같고 적는 법만 다르다
        return near[0][1]
    if ask is None:
        return near[0][1] if near and near[0][0] >= ALIKE else None
    if not can_guess(text, line) or letters(once(text)) in KNOWN:
        return None

    def turns(system, *talk):
        return [{"role": "system", "content": system}, *({"role": ("user", "assistant")[i % 2], "content": said} for i, said in enumerate(talk))]
    if "O" in (ask(turns(MAKES_SENSE, text), 4) or "O").upper():
        return None
    if near:
        choices = [text, *(word for _, word in near)]
        listed = "\n".join(f"{i}. {word}" for i, word in enumerate(choices, 1))
        found = re.search(r"\d", ask(turns(CHOOSE, f"로봇: {line or '(없음)'}\n받아쓴 말: {text}\n{listed}\n번호:"), 4) or "")
        if found and 2 <= int(found[0]) <= len(choices):
            return choices[int(found[0]) - 1]
    shown = [said for bot, heard, meant in FIX_SHOWN for said in (FIX_LINE.format(bot, heard), meant)]
    fixed = (ask(turns(FIX, *shown, FIX_LINE.format(line or "(없음)", once(text).strip())), 40) or "").strip().split("\n")[0]
    alike = likeness(letters(once(text)), fixed) >= FIX_ALIKE and letters(fixed) != letters(once(text))
    return fixed if alike and same_sense(text, fixed) and not TOOK.search(fixed) else None
