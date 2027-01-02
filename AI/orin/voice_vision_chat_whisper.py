#!/usr/bin/env python3
"""Run the existing Orin robot with Whisper and spoken command clarification."""

import argparse
import base64
import importlib
import inspect
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.request import Request, urlopen

from guess_heard import letters, likeness
from stt_command_preview import (
    CLOCK_TIME,
    CONTACT_HINT,
    MEDICATION_HINT,
    MEDICATION_TERM,
    REMINDER_BLOCK,
    classify,
    compact,
    medication_time,
)

TV_HINT = "전원 켜기, 전원 끄기. TV 켜 줘, TV 꺼 줘."
MEDICATION_REMINDER_HINT = MEDICATION_HINT + " 약 먹으라고, 복약 알림."
TV = r"(?<![a-z0-9])(?:tv(?![a-z0-9])|티브이|텔레비전|테레비|티비)"
TV_POWER = re.compile(
    TV + r"(?:를|을|는|은|가|이)?(?:좀|바로|지금|그만)*"
    r"(?:(?P<off>꺼)(?:줘|주세요|줘요|줄래|주실래요|주시겠어요|봐|놔)|"
    r"(?P<on>켜)(?:줘|주세요|줘요|줄래|주실래요|주시겠어요|봐|놔))$"
)
TV_UNCERTAIN = re.compile(TV + r"(?:를|을|는|은|가|이|에)?(?:좀|바로|지금|그만)*(?:넣어줘|놓고줘)$")
PHONE = re.compile(
    r"(?:전화|통화)(?:를|을|는)?(?:좀|지금|바로)*"
    r"(?:(?:걸어|넣어|해)(?:줘|주세요|줘요|줄래|주실래요|주시겠어요|주시오|봐)?|부탁해|하자)$"
)
FAMILY_TERMS = r"(아드님|따님|아들|딸|아내|남편|어머니|아버지|엄마|아빠|손주)"
FAMILY = re.compile(FAMILY_TERMS + r"(?:에게|한테|께)")
FAMILY_ANSWER = re.compile(FAMILY_TERMS + r"(?:에게|한테|께)?(?:이?요)?")
FAMILY_NAME = {"아들": "아드님", "딸": "따님", "엄마": "어머님", "아빠": "아버님"}
NEGATIVE = re.compile(r"지(?:는|도)?마|지말아|하지않|말라고|취소|안할래")
MEDICINE_REQUEST = re.compile(r"알림|알람|알려(?:줘|주세요|줘요|줄래|주렴|주시오|다오)")
MEDICINE_UNCLEAR = re.compile(r"양(?:을|은|이)?먹|약목")
MEDICINE_QUESTION = re.compile(
    r"(?:이(?:아들|야들|안을|여덩|어금)|양)(?:은|이|을)?(?:먹으면|먹어도)"
    r".*(?:어디가좋|어디에좋|효과)"
)
TIME_ANSWER = re.compile(
    r"(?:그럼)?(?:(?:" + CLOCK_TIME.pattern + r")|정오|자정)"
    r"(?:에|으로|로)?(?:요|해줘|해주세요)?"
)
YES = {"네", "예", "응", "맞아", "맞아요", "그래", "그래요", "해주세요", "해줘"}
NO = {"아니", "아니요", "그만", "취소", "하지마", "됐어", "됐어요"}
UNCONNECTED = {
    "tv": "TV 전원 제어는 아직 연결되지 않았어요.",
    "contact": "전화 연결 기능은 아직 준비 중이에요.",
    "reminder": "약 알림을 예약하는 기능은 아직 준비 중이에요.",
}


def normalize(text):
    return compact(unicodedata.normalize("NFKC", text).strip().casefold())


@dataclass(frozen=True)
class Reply:
    text: str
    next_step: Optional[str] = None
    recurrence: str = ""


def television_request(line):
    match = TV_POWER.search(line)
    if match:
        return "끔" if match["off"] else "켬"
    return None


def family_recipient(line):
    match = FAMILY.search(line)
    if not match:
        return None
    person = match[1]
    return FAMILY_NAME.get(person, person)


def medicine_mentioned(line):
    return bool(MEDICATION_TERM.search(line))


def reminder_reply(line, recurrence):
    when, question = medication_time(line)
    if question:
        return Reply(question, "reminder_time", recurrence)
    return Reply(f"{recurrence}{when}에 약 알림을 원하세요?", "reminder")


def follow_up(line, previous):
    if line in NO:
        return Reply("네, 요청은 취소할게요.")
    step = previous.next_step
    if step in UNCONNECTED and line in YES:
        return Reply(UNCONNECTED[step])
    if step == "reminder_time" and TIME_ANSWER.fullmatch(line):
        return reminder_reply(line, previous.recurrence)
    if step == "contact_recipient":
        person = FAMILY_ANSWER.fullmatch(line)
        if person:
            name = FAMILY_NAME.get(person[1], person[1])
            return Reply(f"{name}께 전화할까요?", "contact")
    return None


def choose_reply(text, retry):
    """Use a hint only for a recognizable request with a missing or unclear part."""
    line = normalize(text)
    decision, message = classify(text)

    # Opposite actions in one turn must not be inferred from its last clause.
    if NEGATIVE.search(line):
        if re.search(TV, line) and re.search(r"끄|꺼|켜", line):
            return Reply("네, TV 전원은 그대로 둘게요.")
        if PHONE.search(line) or re.search(r"(?:전화|통화).{0,5}(?:지마|취소)", line):
            return Reply("네, 전화를 걸지 않을게요.")
        if medicine_mentioned(line) and MEDICINE_REQUEST.search(line):
            return Reply("네, 새 약 알림을 설정하지 않을게요.")
        return None

    power = television_request(line)
    if power or decision in ("tv_off_request", "tv_on_request"):
        return Reply(UNCONNECTED["tv"])
    if decision == "confirm" and message.startswith("TV를"):
        return Reply(message, "tv")
    if TV_UNCERTAIN.search(line):
        power = television_request(normalize(retry(TV_HINT)))
        if power:
            return Reply("TV를 끌까요?" if power == "끔" else "TV를 켤까요?", "tv")
        return Reply("TV를 켜거나 끄는 요청인지 한 번 더 말씀해 주세요.")

    if PHONE.search(line):
        recipient = family_recipient(line)
        if not recipient:
            candidate = normalize(retry(CONTACT_HINT))
            if PHONE.search(candidate) and not NEGATIVE.search(candidate):
                recipient = family_recipient(candidate)
        if recipient:
            return Reply(f"{recipient}께 전화할까요?", "contact")
        return Reply("누구에게 전화할까요?", "contact_recipient")

    if MEDICINE_REQUEST.search(line) and (medicine_mentioned(line) or MEDICINE_UNCLEAR.search(line)):
        if REMINDER_BLOCK.search(line):
            return Reply("네, 새 약 알림을 설정하지 않을게요.")
        candidate = line
        if not medicine_mentioned(line):
            candidate = normalize(retry(MEDICATION_REMINDER_HINT))
            if not (medicine_mentioned(candidate) and MEDICINE_REQUEST.search(candidate)):
                return Reply("어떤 알림을 말씀하시는지 다시 알려 주세요.")
            if REMINDER_BLOCK.search(candidate) or NEGATIVE.search(candidate):
                return Reply("약 알림을 원하시면 내용을 한 번 더 말씀해 주세요.")
        day = "매일 " if "매일" in candidate else ("내일 " if "내일" in candidate else "")
        return reminder_reply(candidate, day)

    if not medicine_mentioned(line) and MEDICINE_QUESTION.search(line):
        candidate = normalize(retry(MEDICATION_HINT))
        if medicine_mentioned(candidate):
            return Reply("어떤 약을 말씀하시는지 약 이름을 다시 알려 주세요.")
    return None


# Whisper는 말이 아닌 소리에서 같은 말을 끝없이 지어낼 때가 있다 ("일상에 일상에 일상에…", "3. 면을 만들고, 4. 면을 만들고, …")
LOOP_REPEATS = 5        # 같은 말이 이만큼 이어지고
LOOP_SHARE = 0.6        # 전체의 이만큼을 차지하면 지어낸 말로 봄
LOOP_MAX_WORDS = 6
# 사람이 정말 되풀이해 말할 수 있는 말은 버리지 않는다
SAID_AGAIN = re.compile(r"아파|아퍼|아야|아이고|도와|살려|구해|괜찮|모비|넘어|쓰러|못\s*일어|숨|안\s*돼|119")

# 방송과 유튜브 자막으로 배워서, 말이 없는 소리에서 자주 지어내는 말. 문장 전체가 이런 말일 때만 버린다
CAPTION = re.compile(
    r"(?:mbc|kbs|sbs|ytn|jtbc|tvn)?뉴스[가-힣]{2,4}입니다|(?:mbc|kbs|sbs|ytn|jtbc|연합)뉴스|"
    r"(?:오늘도|지금까지|끝까지|영상)*(?:시청|구독)해?주셔서(?:대단히|정말)?감사합니다|"
    r"(?:영상을?|이영상이)?(?:구독|좋아요|알림설정)(?:과|와|및|,|버튼|을|를)*(?:구독|좋아요|알림설정)[가-힣]{0,12}|"
    r"다음(?:영상|시간)에(?:서)?(?:또)?(?:만나요|봬요|뵙겠습니다|뵐게요)|"
    r"(?:잠시후?)+|(?:아멘)+|"      # 1/2 소음만 들려주니 이렇게 받아썼다. 가빈이 말하지 않은 "잠시 후, 잠시 후, 잠시 후"에 대답했다
    r"(?:한글|한국어)?자막(?:제공|제작|by)[a-z가-힣]{0,20}"
)


def made_up_caption(text):
    return bool(CAPTION.fullmatch(re.sub(r"[\W_]+", "", text).casefold()))


def short_laugh(text):
    """웃음소리를 "ㅋ" 수백 개로, 앓는 소리를 "으" 수십 개로 받아쓰면 셋으로 줄인다 (12/30, 1/2)"""
    text = re.sub(r"([ㅋㅎ])(?:[\s\ufffd]*\1){3,}[\s\ufffd]*", r"\1\1\1 ", text).strip() if text else text
    return re.sub(r"([으아어흐하히호])(?:\s*\1){3,}", r"\1\1\1", text) if text else text


# 어르신 발음이 흐리면 Whisper가 소리 나는 대로 쓰거나 비슷한 다른 말로 바꾼다. 다른 뜻으로 쓰이지 않는 꼴만 바로잡는다.
# 1/2에 흐린 발음 34개를 PC Whisper에 넣어 나온 꼴이다. "차려줘, 알려줘, 빌려줘, 사료 줘"는 흐려도 아래 꼴이 되지 않았다
_END = r"(?=[\s.,!?~…]*$)"
_ALONE = r"^(\W*(?:모비[야아]\W*)?(?:아이고\W*|아이구\W*|아유\W*)?(?:나 ?|나 ?좀 ?|좀 ?)?)"
_HATE = r"(?:혀어|혀러|히로|히어로|힐러|힐아|힐어|히러|히라|시로|시러|실러|실로|실어|씨러|씨로|티로|티러|싫어)"
SLURRED = [(re.compile(said), meant) for said, meant in (
    (r"(?<![가-힣])(?:사려|살여|사여|살러|샤려) ?(?:줘|저|져|조|죠)(?:요)?" + _END, "살려줘"),
    (r"(?<![가-힣])(?:도와|도아|도화|또와|토와) ?(?:저|져|조|죠|줘)(?:요)?" + _END, "도와줘"),
    (r"(?<![가-힣])(?:숨|쑴)(?:을|이|은)? ?(?:못|모|몬) ?(?:쉬|시|씨|찌)(?=[가-힣])", "숨을 못 쉬"),
    (r"(?<![가-힣])(?:숨이?|쑤미|수미) ?(?:맞혀|맞춰|막켜|마켜|마쳐|막여)" + _END, "숨이 막혀"),
    (r"(?<![가-힣])가스미(?!터)", "가슴이"),
    (r"(?<=가슴이 )답다[패배](?=\W|$)", "답답해"),
    (r"(?<![가-힣])너머(?:졌|저|져|줬)|(?<![가-힣])넘어(?:저|줬)(?=[써서어])", "넘어졌"),
    (_ALONE + r"(?:못|모|몬|뭐) ?(?:일어나|이러나|일나|일 나|일라|닐라) ?(?:겠|게|됐)(?:어|써|다|네|소)(?:요)?" + _END, r"\1못 일어나겠어"),
    (r"(?<![가-힣])(?:스러졌|스러저|쓰러저|쓰러줬)", "쓰러졌"),
    (_ALONE + r"어지(?:어|라|러|러어)" + _END, r"\1어지러워"),
    (r"일 ?일 ?구(?= ?(?:불러|에|로|전화|좀|번)|[\s.,!?]*$)", "119"),
    (_ALONE + r"목(?:마|매)(?:이다|라|나)" + _END, r"\1목말라"),
    (r"화장(?:시|씨|신)(?= ?(?:가|어디|에|좀))", "화장실"),
    (r"(?<=고) ?(?:씹어|습어|시버|시퍼|십어|싶퍼)" + _END, " 싶어"),
    (r"^(\W*(?:모비[야아]\W*)?)오[는느] ?날[씨시]", r"\1오늘 날씨"),
    (r"심시(?:매|해|마)(?=\W|$)", "심심해"),
    # 1/2 권한 것에 "싫어"라고 하신 말을 번번이 이렇게 받아썼다. 이 말만 하셨거나 "다른 거"가 이어질 때만 고친다
    # "싫어 싫어"는 "히러 히러", "히로 히로 히로"가 됐다
    (r"^\W*(?:(?:아니|아이|아|에이|나|난)\W+)?(?:" + _HATE + r"(?:요|라|다)?\W*)+$", "싫어."),
    (r"^\W*(?:" + _HATE + r"(?:요)?\W+)+(?=(?:다른|딴|그거|안 |하기|됐어|그만))", "싫어. "),
    # 1/2 "내 손에 있는 거 뭐게?"를 세 번 다 "먹에", "먹여"로 받아써서 카메라를 보지 않았다
    (r"((?:손에|들고)[^.,?!]{0,10}(?:거|것|게|건) ?)(?:먹[에애여게개]|[머모][게개에]|뭐[에개])" + _END, r"\1뭐게?"),
    # 1/2 "이름이 뭐게?"를 "이름 오게"로 받아썼다
    (r"(이름이?) ?(?:오게|오개|모게|모개|머게|머개|뭐개|무게|먹게|먹에|먹개|뭐 게|보게)" + _END, r"\1 뭐게?"),
    # 1/2 "수수께끼 내줘"를 "소속 깨끼내죠", "수수 깨기", "수수 깨깨"로 받아썼다
    (r"(?<![가-힣])(?:수수|소수|수소|소소|소속|수속|스스) ?[깨께게개꺠][끼기깨키]", "수수께끼"),
    (r"(?<=수수께끼) ?(?:하나(?:만)? ?)?내(?:죠|저|져|조|주라)" + _END, " 내줘"),
    (r"(?:뭐|머|모) ?들고 ?(?:빌게|이게|잇게|이께|있개)" + _END, "뭐 들고 있게?"),
    (r"^(\W*(?:모비[야아]\W*)?)야\W+먹었(?=나|는지|던가)", r"\1약 먹었"),
)]


def unslur(text):
    """흐린 발음으로 잘못 받아쓴 말을 뜻대로 고친 글"""
    for said, meant in SLURRED:
        text = said.sub(meant, text or "")
    return text


# 평소에 자주 하는 말을 미리 알려 주면 흐린 발음을 더 잘 알아듣는다 (1/2 "목마이다" → "목말라", "화장실 가고 씹어" → "싶어").
# "살려줘" 같은 말은 넣지 않는다. 넣으면 흐린 "심심해"를 "숨이 안 쉬어"로 들었다
LISTEN_HINT = "모비야, 오늘 날씨 어때? 배고파. 목말라. 심심해. 졸려. 화장실 가고 싶어. 다시 말해 줘."


# 모비가 방금 여쭌 말과 나올 만한 대답을 힌트 뒤에 붙인다. "점심 먹었어"를 "좀 힘 먹었어", "배고파고"로 들었다 (1/2)
# 흐린 소리로 비교해 가장 덜 틀렸다. 낙상 안부("괜찮으세요?")에는 붙이지 않는다. 소음을 "괜찮아"로 들으면 위험하다.
# "잘 주무셨어요?"에도 붙이지 않는다. 소음만 들려줬더니 6번 중 3번 "잘 잤어"로 들었다
ASKED_HINTS = [(re.compile(r"(아침|점심|저녁)[^.?!]{0,8}드셨"), "응, 먹었어. {0} 먹었어. 아직 안 먹었어."),
               (re.compile(r"(?:어떠세요|보실래요|볼까요)"), "좋아. 싫어. 하기 싫어. 다른 거 추천해 줘."),      # "싫어"를 "히로"로 들었다 (1/2)
               (re.compile(r"다녀오셨어요"), "산책 갔다 왔어. 안 나갔어.")]
ASKED_S = 25.0       # 여쭌 뒤 이 시간 동안만 쓴다
_asked = ["", float("-inf")]


def remember_asked(line):
    """모비가 방금 한 말. 대답을 받아쓸 때 쓴다"""
    _asked[:] = [line or "", time.monotonic()]


def listening_hint():
    line, at = _asked
    if time.monotonic() - at > ASKED_S or "괜찮으세요" in line:
        return LISTEN_HINT
    for asked, answers in ASKED_HINTS:
        found = asked.search(line)
        if found:
            question = next(s for s in re.findall(r"[^.?!]+[.?!]*", line) if found[0] in s).strip()
            return f"{LISTEN_HINT} {question} {answers.format(*found.groups())}"
    return LISTEN_HINT


def echoed_hint(text):
    """소음에서 미리 알려 준 말을 그대로 두 마디 넘게 읊은 것이면 True"""
    parts = [part for part in re.split(r"[.,?!]\s*", text) if part.strip()]
    return len(parts) >= 3 and " ".join(parts) in " ".join(part for part in re.split(r"[.,?!]\s*", listening_hint()) if part)


# 힌트의 한 마디만 들렸으면 힌트 없이 다시 받아써서 소리가 이만큼은 비슷해야 믿는다.
# 불분명한 소리를 "화장실 가고 싶어"로 지어냈다 (1/2 가빈 "말한 적 없는데?")
HINT_ALIKE = .5
PLAIN_HINT = "모비야."


def only_hint(text):
    """받아쓴 말이 평소 말 힌트의 한 마디 그대로인지"""
    return letters(text) in {letters(part) for part in re.split(r"[.,?!]", listening_hint())} - {"", "모비야"}


def made_up_loop(text):
    """받아쓴 말이 같은 말의 되풀이뿐이면 True."""
    words = re.sub(r"[\d\W_]+", " ", text).split()
    for size in range(1, LOOP_MAX_WORDS + 1):
        start = 0
        while start + size * LOOP_REPEATS <= len(words):
            unit, end = words[start:start + size], start + size
            while words[end:end + size] == unit:
                end += size
            if (end - start) // size >= LOOP_REPEATS and end - start >= LOOP_SHARE * len(words):
                return not SAID_AGAIN.search(" ".join(unit))
            start += 1
    return False


# Whisper가 스스로 매긴 확신(avg_logprob)이 이보다 낮으면 소음에서 지어낸 말로 보고 버린다. 1/2에 쟀다:
# 또렷한 말과 일부러 흐린 말 40개는 모두 -0.73 이상, 멀리서 웅성거리는 소리로 지어낸 말 5개는 모두 -1.31 이하였다
# (가빈이 아무 말도 안 했는데 "김희인님"에 대답했다)
LOW_SURE = -1.0
KEEP_HEARD = re.compile(r"모비|도와|살려|아파|넘어|쓰러|못 ?일어|숨|119|일일구")      # 놓치면 안 되는 말은 확신이 낮아도 듣는다

STT_MAX_SAMPLES = 16000 * 12
STT_MAX_NEW_TOKENS = 128    # 12초 안에 할 수 있는 말보다 넉넉한 길이. 지어낸 말을 오래 받아쓰지 않게 끊는다
STT_MAX_HINT_CHARS = 512


BACKUP_EAR = (Path.home() / "voicevenv/bin/python", Path(__file__).resolve().with_name("backup_ear.py"))


class BackupEar:
    """Orin에서 따로 도는 받아쓰기(backup_ear.py). 설치하지 않았거나 켜지 못하면 OSError"""

    def __init__(self):
        self.lock = threading.Lock()
        self.process = subprocess.Popen([str(part) for part in BACKUP_EAR], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, text=True)
        if self.ask(None, 60).get("ready") is not True:
            raise OSError("backup_ear.py가 준비되지 않음")

    def ask(self, order, timeout):
        """한 줄 보내고 한 줄 받기. 멈추면 끄고 OSError"""
        with self.lock:
            stuck = threading.Timer(timeout, self.process.kill)
            stuck.start()
            try:
                if order is not None:
                    self.process.stdin.write(json.dumps(order) + "\n")
                    self.process.stdin.flush()
                line = self.process.stdout.readline()
            finally:
                stuck.cancel()
        if not line:
            raise OSError("backup_ear.py가 꺼짐")
        return json.loads(line)

    def transcribe(self, audio):
        import numpy as np
        sound = np.asarray(audio, dtype="<f4").tobytes()
        return self.ask({"audio": base64.b64encode(sound).decode("ascii")}, 10)["text"]


class WhisperEngine:
    model = None        # 이 기기에서 돌리는 모델. 외부 STT만 쓰면 없음
    ear = None          # 끊겼을 때 쓸 가벼운 받아쓰기
    sure = None         # 방금 받아쓴 말의 확신. 모르면 None
    keep_unsure = staticmethod(lambda: False)      # 확신이 낮아도 들어야 할 때인지 (넘어지신 뒤). 대화 노드가 넣는다

    def __init__(self, model, *, remote_url=None, log_transcript=True, cpu_threads=0, device="cpu"):
        self.remote_url = (os.environ.get("STT_URL", "") if remote_url is None else remote_url).strip()
        self.log_transcript = log_transcript
        self.last_remote_warning = float("-inf")
        if self.remote_url:
            if os.environ.get("MOBI_BACKUP", "1") == "0":
                print("[Whisper] 외부 STT 사용 · 오린 로컬 모델 미로드", flush=True)
                return
            print("[Whisper] 외부 STT 사용 · 끊길 때 쓸 모델을 뒤에서 준비", flush=True)
            threading.Thread(target=self.load_backup, args=(model,), daemon=True).start()
            return
        self.load(model, device, cpu_threads)

    def load_backup(self, model):
        """PC와 끊겼을 때 Orin CPU로 받아쓸 모델. 안 되면 예전처럼 끊긴 동안 듣지 못한다"""
        try:
            self.ear = BackupEar()
            print("[받아쓰기] 끊길 때 쓸 모델 준비됨 (SenseVoice)", flush=True)
            return
        except (OSError, ValueError) as error:
            print(f"[받아쓰기] SenseVoice를 쓰지 못함 · {error} → 느린 Whisper로 대신함", flush=True)
        try:
            self.load(model, "cpu", 4)
            print("[Whisper] 끊길 때 쓸 모델 준비됨", flush=True)
        except (SystemExit, Exception) as error:
            self.model = None
            print(f"[Whisper] 끊길 때 쓸 모델을 준비하지 못함 · {error}", flush=True)

    def remote_alive(self):
        """PC의 받아쓰기 서버가 1초 안에 답하는지 (끊긴 곳에 소리를 보내고 8초 기다리지 않게)"""
        try:
            with urlopen(f"{self.remote_url.rstrip('/')}/health", timeout=1.0) as response:
                return response.status == 200
        except (OSError, ValueError):
            return False

    def load(self, model, device, cpu_threads):
        try:
            from faster_whisper import WhisperModel
        except ImportError as error:
            raise SystemExit("현재 Python 환경에 faster-whisper가 필요합니다.") from error
        self.device = device
        loaded = WhisperModel(model, device=device, cpu_threads=cpu_threads,
                                  compute_type="int8_float16" if device == "cuda" else "int8")
        # 예전 faster-whisper에는 없는 설정이라 있을 때만 쓴다
        limited = "max_new_tokens" in inspect.signature(loaded.transcribe).parameters
        self.limit = {"max_new_tokens": STT_MAX_NEW_TOKENS} if limited else {}
        self.model = loaded

    def transcribe(self, audio, hint=None):
        started = time.monotonic()
        self.sure = None
        remote = bool(self.remote_url) and (self.model is None and self.ear is None or self.remote_alive())
        text = self.transcribe_remotely(audio, hint or listening_hint()) if remote else None
        if text and not hint and only_hint(text):
            sure = self.sure
            plain = self.transcribe_remotely(audio, PLAIN_HINT)
            if plain is not None and likeness(text, unslur(plain)) < HINT_ALIKE:
                print("  [Whisper] 힌트에서 지어낸 말로 보고 힌트 없이 다시 받아씀", flush=True)
                text = plain
            else:
                self.sure = sure
        if text is None:                       # 외부가 없거나 끊김
            remote = False
            text = self.transcribe_with_ear(audio) if self.ear else None
            if text is None:
                text = self.transcribe_locally(audio, hint) if self.model is not None else ""
        if self.log_transcript:
            stage = "문맥 재인식" if hint else "기본 인식"
            backend = "외부 STT" if remote else "SenseVoice" if self.ear else "Whisper"
            shown = "" if self.log_transcript == "time" else f" {text}"   # "time": 시간만 남기고 내용은 숨김
            print(f"  [{backend} {stage} {time.monotonic() - started:.2f}s]{shown}", flush=True)
        return text

    def transcribe_with_ear(self, audio):
        try:
            return self.ear.transcribe(audio)
        except (OSError, ValueError) as error:
            print(f"[받아쓰기] {error}", flush=True)
            self.ear = None
            return None

    def transcribe_locally(self, audio, hint):
        segments, _ = self.model.transcribe(
            audio, language="ko", task="transcribe", beam_size=1,
            temperature=0.0, condition_on_previous_text=False,
            without_timestamps=True, vad_filter=False, initial_prompt=hint, **self.limit,
        )
        segments = list(segments)
        self.sure = min((segment.avg_logprob for segment in segments), default=None)
        return " ".join(segment.text.strip() for segment in segments).strip()

    def transcribe_remotely(self, audio, hint):
        import numpy as np

        samples = np.asarray(audio, dtype="<f4")
        if samples.ndim != 1 or not 0 < samples.size <= STT_MAX_SAMPLES:
            raise ValueError("외부 STT에는 12초 이하의 16kHz 단일 채널 음성이 필요합니다.")
        body = json.dumps({
            "audio_f32le": base64.b64encode(samples.tobytes()).decode("ascii"),
            "hint": hint,
        }).encode("utf-8")
        try:
            request = Request(f"{self.remote_url.rstrip('/')}/transcribe", data=body,
                              headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=8.0) as response:
                result = json.loads(response.read(65536))
            if not isinstance(result, dict) or not isinstance(result.get("text"), str):
                raise ValueError("외부 STT 응답에 텍스트가 없습니다.")
            sure = result.get("sure")         # 예전 PC 서버는 보내지 않는다
            self.sure = float(sure) if isinstance(sure, (int, float)) else None
            return result["text"].strip()
        except (OSError, ValueError) as error:
            now = time.monotonic()
            if now - self.last_remote_warning >= 15.0:
                print(f"[외부 STT] 받아쓰기 요청 실패 · {error}", flush=True)
                self.last_remote_warning = now
            return None


def install_whisper(runtime, engine, audio_only=False, accept=None):
    """Connect to the existing recorder and reply hook in the current robot app.

    accept(text, urgent): 받아쓴 말 중 대답할 말만 돌려주는 함수 (호출어 확인용). ''이면 못 들은 것으로 한다.
    """
    recorder = runtime.Listener
    original_make_line = runtime.make_line
    if not all(callable(getattr(recorder, method, None)) for method in (
        "_start_recorder", "_record_utterance", "_stop_recorder",
    )):
        raise RuntimeError("현재 로봇 Listener의 녹음 API가 Whisper 실행본과 맞지 않습니다.")
    handled_turn = None
    pending = None

    def emergency_text(text):
        past = getattr(runtime, "EMERG_PAST", None)
        return not (past and past.search(text)) and any(
            rule[2].search(text) for rule in getattr(runtime, "EMERGENCY", ())
        )

    def heard(text):
        text = unslur(short_laugh(text))
        if text and (made_up_loop(text) or made_up_caption(text) or echoed_hint(text)) and not emergency_text(text):
            print("  [Whisper] 소음에서 지어낸 말로 보고 버림", flush=True)
            return ""
        sure = getattr(engine, "sure", None)
        if text and sure is not None and sure < LOW_SURE and not emergency_text(text) and not KEEP_HEARD.search(text) \
                and not getattr(engine, "keep_unsure", lambda: False)():
            print(f"  [Whisper] 확신이 낮아 버림 ({sure:.2f})", flush=True)
            return ""
        return accept(text, emergency_text(text)) if accept and text else text

    def transcribe_turn(audio):
        nonlocal handled_turn
        handled_turn = None
        if audio is None:
            return ""
        text = heard(engine.transcribe(audio))
        if text and not emergency_text(text):
            handled_turn = (text, choose_reply(text, lambda hint: engine.transcribe(audio, hint)))
        return text

    def default_line(kind, st, text, image, history, opener):
        line = original_make_line(kind, st, text, image, history, opener=opener)
        if audio_only and kind == "reply" and runtime.REPLY_MODE == "slm":
            # The original entry point selects a template when a camera frame is absent.
            return runtime.slm_line(kind, st, text, history, line)
        return line

    class WhisperListener(recorder):
        def __init__(self, mode):
            if mode not in ("mic", "keyboard", "off"):
                raise ValueError(f"LISTEN_MODE 값 확인: {mode}")
            super().__init__("keyboard")
            self.mode = mode
            self.unavailable = "듣기 꺼짐" if mode == "off" else None   # 대시보드에 보여줄 마이크 상태
            self.ahead = None     # 받아쓰는 동안 미리 듣는 다음 녹음 (스레드, 결과)
            self.heard_tap = None   # 방금 돌려준 말의 소리 정보 (방향)

        def record(self):
            """(녹음, 그 녹음의 소리 정보). 다음 녹음과 섞이지 않게 함께 돌려준다."""
            self.tap = None
            self._start_recorder()
            try:
                audio = self._record_utterance()
            finally:
                self._stop_recorder()
                if self.tap:
                    self.tap.end()
            return audio, self.tap

        def listen_ahead(self):
            """받아쓰기를 기다리는 동안 한 말을 놓치지 않게 다음 녹음을 미리 시작한다."""
            result = {}

            def run():
                try:
                    result["audio"] = self.record()
                except Exception as error:
                    result["error"] = error

            thread = threading.Thread(target=run, daemon=True)
            self.ahead = (thread, result)
            thread.start()

        def discard(self):
            """미리 들은 녹음을 버린다. 로봇이 말하기 전에 불러 자기 목소리를 듣지 않게 한다."""
            ahead, self.ahead = self.ahead, None
            while ahead and ahead[0].is_alive():
                recorder_process = getattr(self, "rec", None)
                if recorder_process is not None:
                    recorder_process.terminate()
                ahead[0].join(0.05)

        def close(self):
            self.discard()
            super().close()

        def listen(self):
            nonlocal handled_turn
            handled_turn = None
            self.heard_tap = None
            if self.mode == "keyboard":
                text = heard(super().listen())
                if text and not emergency_text(text):
                    handled_turn = (text, choose_reply(text, lambda _: ""))
                return text

            if self.mode == "off":
                time.sleep(runtime.LISTEN_SEC)
                return ""
            ahead, self.ahead = self.ahead, None
            try:
                if ahead:
                    ahead[0].join()
                    if "error" in ahead[1]:
                        raise ahead[1]["error"]
                    audio, self.heard_tap = ahead[1]["audio"]
                else:
                    audio, self.heard_tap = self.record()
            except RuntimeError as error:   # 마이크가 없거나 끊겨도 대화 노드는 살아 있게 함
                if not self.unavailable:
                    print(f"[경고] {error} · 마이크 없이 계속 ({runtime.MIC_DEVICE})")
                self.unavailable = "마이크 없음"
                time.sleep(runtime.LISTEN_SEC)
                return ""
            self.unavailable = None
            if audio is None:
                return transcribe_turn(None)
            self.listen_ahead()
            text = transcribe_turn(audio)
            if text:              # 곧 대답하므로 그사이 녹음은 쓰지 않는다
                self.discard()
            return text

    def make_line(kind, st, text, image, history, opener=None):
        nonlocal handled_turn, pending
        if kind != "reply":
            return default_line(kind, st, text, image, history, opener)
        turn, handled_turn = handled_turn, None
        if emergency_text(text):
            pending = None
            return default_line(kind, st, text, image, history, opener)

        owner = getattr(runtime, "current_user_id", lambda _: None)(st)
        previous, pending = pending, None
        reply = None
        if previous and previous[0] == owner and time.monotonic() <= previous[1]:
            reply = follow_up(normalize(text), previous[2])

        if reply is None and turn and turn[0] == text:
            reply = turn[1]
        if reply:
            if reply.next_step:
                pending = (owner, time.monotonic() + 20, reply)
            return reply.text
        return default_line(kind, st, text, image, history, opener)

    runtime.Listener = WhisperListener
    runtime.make_line = make_line
    return transcribe_turn


def run_wav(runtime, transcribe_turn, wav):
    from faster_whisper.audio import decode_audio

    if runtime.TTS_MODE == "print":
        raise SystemExit("스피커를 시험하려면 기존 로봇의 TTS_MODE에 음성 출력 방식이 필요합니다.")
    audio = decode_audio(str(wav), sampling_rate=16000)
    if not audio.size:
        raise SystemExit("WAV에 읽을 음성이 없습니다.")

    speaker = runtime.Speaker(runtime.TTS_MODE)
    print(f"[WAV 시험] {wav.name}", flush=True)
    text = transcribe_turn(audio)
    if not text:
        raise SystemExit("말을 인식하지 못했습니다.")
    reply = runtime.make_line("reply", None, text, None, [])
    speaker.say(reply)


def main():
    parser = argparse.ArgumentParser(description="Whisper로 감정 돌봄 로봇을 실행합니다.")
    parser.add_argument("--model", default="small", help="Whisper 모델 이름 또는 로컬 모델 폴더")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="카메라 없이 Whisper와 로봇 파일 읽기 확인")
    mode.add_argument("--wav", type=Path, help="WAV 한 개를 받아쓰고 스피커로 한 번 대답")
    args = parser.parse_args()
    if args.wav and (args.wav.suffix.lower() != ".wav" or not args.wav.is_file()):
        parser.error(f"WAV 파일을 확인해 주세요: {args.wav}")
    runtime = importlib.import_module("robot_runtime")
    remote_url = os.environ.get("STT_URL", "").strip()
    print("[Whisper] 외부 STT 설정 중..." if remote_url else
          f"[Whisper] {args.model} 모델 로딩 중...", flush=True)
    load_started = time.monotonic()
    engine = WhisperEngine(args.model)
    if args.check and remote_url:
        try:
            with urlopen(f"{remote_url.rstrip('/')}/health", timeout=3.0) as response:
                status = json.loads(response.read(1024))
            if status != {"status": "ok"}:
                raise ValueError("외부 STT 서버가 준비되지 않았습니다.")
        except (OSError, ValueError) as error:
            raise SystemExit(f"외부 STT 서버 확인 실패: {error}") from error
    backend = "외부 STT (로컬 모델 미사용)" if remote_url else f"Whisper {args.model} / CPU INT8"
    print(f"[Whisper] {backend} 준비 ({time.monotonic() - load_started:.2f}s)", flush=True)
    transcribe_turn = install_whisper(runtime, engine, audio_only=args.wav is not None)
    if args.check:
        return
    if args.wav:
        run_wav(runtime, transcribe_turn, args.wav)
        return
    print(f"STT: {backend}")
    runtime.main()


if __name__ == "__main__":
    main()

