"""
memory_store.py — 로봇 기억 저장 (SQLite, Orin 안에만 저장). voice_vision_chat.py가 불러 씀

① 관찰 기록 (observations): VLM 판단 결과(사람 수·감정·행동)만. 사진·장면 설명은 저장 안 함
   - 지금은 사람이 1명일 때만 저장 (나중에 얼굴 등록이 붙으면 "등록된 어르신일 때만")
   - 감정 흐름 계산에 씀 → 프로그램을 껐다 켜도 최근 흐름이 이어짐. OBS_KEEP_DAYS일 지나면 삭제
② 대화 기억 (facts, events)
A단계 (이 파일): 정해진 문장 패턴으로만 기억 → 틀린 기억이 들어갈 일이 거의 없음
  - 가족 이름   "우리 아들 이름은 민수야"            → facts(person, 아들, 민수)
  - 고쳐 말하기 "아들 이름 민수 아니고 민호야"        → 덮어쓰기
  - 약 먹음     "아침 약 먹었어"                     → events(med, 아침 약)        3일 보관
  - 방문 약속   "딸이 내일 오후 2시에 집에 온대"       → 방문 날짜·시각·장소 저장   7일 보관
  - 묻기        "아들 이름 뭐였지?" / "누가 온다고 했지?" → 코드가 바로 대답 (모르면 모른다고)
B단계 (나중): 8B로 좋아하는 것·취미 등을 뽑아 facts(source="B")에 추가 — person은 B가 못 바꿈

저장하지 않는 것: 사진, 대화 전체, 감정 기록, 건강 정보(병명·증상)
직접 보기:  sqlite3 memory.db "select * from facts; select * from events;"
전부 지우기: memory.db 파일 삭제
"""
import json
import re
import sqlite3
import threading
from datetime import datetime, timedelta

DB_FILE = "memory.db"
OBS_KEEP_DAYS = 7
MED_KEEP_DAYS = 3
VISIT_KEEP_DAYS = 7

REL = r"큰아들|작은아들|막내아들|큰딸|작은딸|막내딸|아들|딸|며느리|사위|손자|손녀|남편|영감|아내|할멈|동생|언니|누나|오빠|형|친구"
REL_KO = {"아들": "아드님", "딸": "따님", "큰아들": "큰아드님", "작은아들": "작은아드님", "막내아들": "막내아드님",
          "큰딸": "큰따님", "작은딸": "작은따님", "막내딸": "막내따님", "며느리": "며느님", "사위": "사위분",
          "손자": "손자분", "손녀": "손녀분", "남편": "남편분", "영감": "영감님", "아내": "아내분", "할멈": "할머님",
          "동생": "동생분", "언니": "언니분", "누나": "누님", "오빠": "오빠분", "형": "형님", "친구": "친구분"}
NAME_END = r"(?:이었어|였어|이었지|였지|이었다|였다|이에요|예요|에요|이야|야|이다|다|이라고|라고|이란다|란다|이고|고)"
NAME_INTRO = re.compile(rf"({REL})\s*(?:의\s*)?이름(?:은|이|)\s*([가-힣]{{1,4}}?){NAME_END}(?![가-힣])")
NAME_FIX = re.compile(rf"({REL}).*?(?:아니고|아니라|아니야,?)\s*([가-힣]{{1,4}}?){NAME_END}(?![가-힣])")
NAME_ASK = re.compile(rf"({REL})\s*(?:의\s*)?이름(?:이|은|)\s*(?:뭐|무엇|뭔|기억)")
NOT_NAME = {"뭐", "누구", "무엇", "아니", "그거", "이거"}

MED_DONE = re.compile(r"약\s*(?:을|은|를)?\s*(?:다\s*)?(?:먹었|먹엇|먹고 왔|챙겨 먹었|드셨)")
MED_UNSURE = re.compile(r"기억|모르|헷갈|했나|었나|었는지|었는가|\?|먹었지")
MED_WHEN = re.compile(r"아침|점심|저녁|자기 전|식후|식전")

VISIT_PERSON = re.compile(rf"(?<![가-힣])({REL})(?:께서|이랑|하고|이|가|랑|은|는|와|과|네(?: 식구| 가족)?)?(?![가-힣])")
VISIT_DAY = re.compile(r"(?<![가-힣\d])(?:(?:\d{4}년\s*)?\d{1,2}월\s*\d{1,2}일|"
                       r"(?:(?:이번|다음)\s*주\s*)?[월화수목금토일]요일|"
                       r"오늘|내일|모레|(?:이번|다음)\s*주말|주말|다음\s*주|이따가?|(?:아침|점심|저녁|오전|오후)에)")
VISIT_TIME = re.compile(r"(?<!\d)(?:(오전|오후|아침|저녁)\s*)?(2[0-3]|[01]?\d)\s*시(?!간)"
                        r"(?:\s*(반|[0-5]?\d\s*분))?(?!\d)")
VISIT_PLAN = re.compile(r"온대|온데|온다|오는\s*(?:건|게|것|일)|오신대|오신데|오신다|오기로|올\s*거|올\s*예정|"
                        r"들른대|들른데|들른다|놀러\s*온|만나기로|보기로|뵙기로|방문하기로")
VISIT_SCOPE = re.compile(r"방문|그\s*약속|만남|봐요|만나요|뵈어요|뵈요")
VISIT_CHANGE = re.compile(r"대신|말고|아니라|(?:시간|장소|날짜)만|같은\s*(?:시간|장소|날짜)|"
                          r"바뀌|바꿨|변경|옮겼|미뤘|취소하고")
VISIT_ABSENT = r"(?:못|안)\s*(?:온대|온다|오신대|와요|와\b)"
VISIT_CANCEL = re.compile(rf"취소(?:됐|되었|했|한대)|{VISIT_ABSENT}")
VISIT_UNSURE = re.compile(r"\?|까요|올\s*수도|일\s*수도|취소될\s*수도|"
                           r"바뀔\s*수도|변경될\s*수도|(?:취소|변경)\s*안\s*(?:됐|했)|"
                           r"(?:아직\s*)?미정|모르겠|취소(?:되면|하면)|아니래|아니에요")
VISIT_ASK = re.compile(r"(?:누가|언제|어디(?:서|에)?|몇\s*시(?:에)?)\s*(?:온다|오기로|만나|보기로)|"
                       r"온다고\s*했(?:지|나|나요|었지)|(?:방문|약속)\s*(?:이|은|는)?\s*(?:언제|어디|몇\s*시)")
VISIT_FIELDS = ("visit_date", "visit_time", "visit_place", "visit_status")
VISIT_PLACE = re.compile(r"([가-힣\d][가-힣\d ·-]{0,38}?)(?:에서|으로|로|에)\s*"
                         r"(?=만나|보기|뵙|온|오시|들르|놀러|바뀌|변경|옮겼)")

_lock = threading.Lock()
_con = None


def _db():
    global _con
    if _con is None:
        _con = sqlite3.connect(DB_FILE, check_same_thread=False)
        _con.executescript("""
            CREATE TABLE IF NOT EXISTS facts(
                id INTEGER PRIMARY KEY, user_id TEXT NOT NULL DEFAULT 'user_001',
                kind TEXT, key TEXT, value TEXT, source TEXT,
                said TEXT, created_at TEXT, updated_at TEXT);
            CREATE TABLE IF NOT EXISTS events(
                id INTEGER PRIMARY KEY, user_id TEXT NOT NULL DEFAULT 'user_001',
                kind TEXT, detail TEXT, said TEXT, at TEXT, expires_at TEXT);
            CREATE TABLE IF NOT EXISTS observations(
                id INTEGER PRIMARY KEY, t REAL, at TEXT, n_people INTEGER, emotion TEXT, action TEXT);
            CREATE TABLE IF NOT EXISTS memory_trash(
                id INTEGER PRIMARY KEY, user_id TEXT, source_table TEXT,
                source_id INTEGER, payload TEXT, deleted_at TEXT);
            CREATE INDEX IF NOT EXISTS obs_t ON observations(t);
        """)
        with _con:
            _con.execute("BEGIN IMMEDIATE")
            for table in ("facts", "events"):
                columns = {row[1] for row in _con.execute(f"PRAGMA table_info({table})")}
                if "user_id" not in columns:
                    # 기존 기억은 지금까지 등록 사용자 한 명이 사용했으므로 user_001에 귀속한다.
                    _con.execute(
                        f"ALTER TABLE {table} ADD COLUMN user_id TEXT NOT NULL DEFAULT 'user_001'")
            for field in VISIT_FIELDS:
                if field not in columns:
                    _con.execute(f"ALTER TABLE events ADD COLUMN {field} TEXT")
            _con.execute("CREATE INDEX IF NOT EXISTS facts_user ON facts(user_id, kind, key)")
            _con.execute("CREATE INDEX IF NOT EXISTS events_user ON events(user_id, kind, at)")
    return _con


def _now():
    return datetime.now()


def cleanup():
    """기한 지난 기록 지우기 (시작할 때 한 번)"""
    with _lock:
        con = _db()
        con.execute("DELETE FROM events WHERE expires_at < ?", (_now().isoformat(timespec="seconds"),))
        con.execute("DELETE FROM observations WHERE t < ?", (_now().timestamp() - OBS_KEEP_DAYS * 86400,))
        con.commit()


# ---------- ① 관찰 기록 ----------
def add_observation(t, n_people, emotion, action):
    with _lock:
        con = _db()
        con.execute("INSERT INTO observations(t,at,n_people,emotion,action) VALUES(?,?,?,?,?)",
                    (t, datetime.fromtimestamp(t).isoformat(timespec="seconds"), n_people, emotion, action))
        con.commit()


def recent_observations(seconds):
    """최근 seconds초 관찰 → [(시각, 사람 수, 감정, 행동)] (감정 흐름 계산과 같은 모양)"""
    with _lock:
        return [tuple(r) for r in _db().execute(
            "SELECT t, n_people, emotion, action FROM observations WHERE t >= ? ORDER BY t",
            (_now().timestamp() - seconds,)).fetchall()]


def set_person(rel, name, said, source="A", user_id="user_001"):
    with _lock:
        con = _db()
        now = _now().isoformat(timespec="seconds")
        con.execute("DELETE FROM facts WHERE user_id=? AND kind='person' AND key=?",
                    (user_id, rel))
        con.execute("INSERT INTO facts(user_id,kind,key,value,source,said,created_at,updated_at) VALUES(?,'person',?,?,?,?,?,?)",
                    (user_id, rel, name, source, said, now, now))
        con.commit()


def get_person(rel, user_id="user_001"):
    with _lock:
        row = _db().execute(
            "SELECT value FROM facts WHERE user_id=? AND kind='person' AND key=?",
            (user_id, rel)).fetchone()
    return row[0] if row else None


def all_people(user_id="user_001"):
    with _lock:
        return _db().execute(
            "SELECT key, value FROM facts WHERE user_id=? AND kind='person' ORDER BY id",
            (user_id,)).fetchall()


def add_event(kind, detail, said, keep_days, replace_same=False, user_id="user_001"):
    with _lock:
        con = _db()
        now = _now()
        at = now.isoformat(timespec="seconds")
        expires_at = (now + timedelta(days=keep_days)).isoformat(timespec="seconds")
        if replace_same:
            cur = con.execute(
                "UPDATE events SET said=?, at=?, expires_at=? WHERE user_id=? AND kind=? AND detail=?",
                (said, at, expires_at, user_id, kind, detail))
            if cur.rowcount:
                con.commit()
                return
        con.execute("INSERT INTO events(user_id,kind,detail,said,at,expires_at) VALUES(?,?,?,?,?,?)",
                    (user_id, kind, detail, said, at, expires_at))
        con.commit()


def events(kind, since, user_id="user_001"):
    with _lock:
        return _db().execute(
            "SELECT detail, at FROM events WHERE user_id=? AND kind=? AND at>=? ORDER BY at",
            (user_id, kind, since.isoformat(timespec="seconds"))).fetchall()


def _visit_date(label, reference):
    label = label.replace(" ", "")
    relative = {"오늘": 0, "내일": 1, "모레": 2}
    if label in relative:
        return (reference + timedelta(days=relative[label])).isoformat()
    weekday = re.fullmatch(r"(?:(이번|다음)주)?([월화수목금토일])요일", label)
    if weekday:
        week, day = weekday.groups()
        delta = "월화수목금토일".index(day) - reference.weekday()
        delta = {"이번": delta, "다음": delta + 7}.get(week, delta % 7)
        return (reference + timedelta(days=delta)).isoformat()
    calendar = re.fullmatch(r"(?:(\d{4})년)?(\d{1,2})월(\d{1,2})일", label)
    if calendar:
        year, month, day = calendar.groups()
        try:
            return reference.replace(year=int(year or reference.year), month=int(month), day=int(day)).isoformat()
        except ValueError:
            return None
    return None


def _visit_time(match):
    if match is None:
        return None
    period, hour, minute = match.groups()
    hour = int(hour)
    minute = 30 if minute == "반" else int(minute.replace("분", "")) if minute else 0
    if period and hour > 12:
        return None
    if period or hour > 12 or hour == 0:
        if period:
            hour = hour % 12 + (12 if period in ("오후", "저녁") else 0)
        return f"{hour:02d}:{minute:02d}"
    return f"{hour}시" + (f" {minute}분" if minute else "")


def _active_visits(con, user_id, now):
    cursor = con.cursor()
    cursor.row_factory = sqlite3.Row
    rows = cursor.execute(
        "SELECT id, detail, at, visit_date, visit_time, visit_place FROM events "
        "WHERE user_id=? AND kind='visit' AND expires_at>=? "
        "AND COALESCE(visit_status, 'scheduled')='scheduled' ORDER BY at, id",
        (user_id, now.isoformat(timespec="seconds")),
    )
    visits = []
    for row in rows:
        who, _, label = row["detail"].partition("|")
        date = row["visit_date"] or _visit_date(label.rstrip("에"), datetime.fromisoformat(row["at"]).date())
        if date is None or date >= now.date().isoformat():
            visits.append(dict(row, who=who, label=label, visit_date=date))
    return visits


def _save_visit(text, user_id):
    people = list(VISIT_PERSON.finditer(text))
    names = {match[1] for match in people}
    if VISIT_UNSURE.search(text) or len(names) > 1:
        return None
    who = next(iter(names), None)
    plan = VISIT_PLAN.search(text)
    change = VISIT_CHANGE.search(text)
    cancel = VISIT_CANCEL.search(text)
    if not (plan or VISIT_SCOPE.search(text) or re.search(VISIT_ABSENT, text)):
        return None

    days = list(VISIT_DAY.finditer(text))
    times = list(VISIT_TIME.finditer(text))
    if len(days) > 2 or len(times) > 2 or (not change and (len(days) > 1 or len(times) > 1)):
        return None
    day = days[-1][0].rstrip("에") if days else ""
    time = _visit_time(times[-1] if times else None)
    # 날짜·시간 뒤에 장소 조사와 방문·변경 동사가 이어질 때만 장소를 저장한다.
    anchors = [match.end() for match in people + days + times]
    tail = text[max(anchors, default=0):]
    tail = re.sub(r"^\s*(?:에|부터|까지|로|으로)?\s*(?:(?:장소만|같은 시간에)\s*)?", "", tail)
    place_match = VISIT_PLACE.match(tail)
    place = place_match[1].strip() if place_match else None
    whole_cancel = bool(cancel and (not change or cancel.start() > change.start()))
    if whole_cancel and re.search(r"(?:시간|장소|날짜)만", text):
        return None
    if not (whole_cancel or change or (plan and who and (day or time))):
        return None

    now = _now()
    stamp = now.isoformat(timespec="seconds")
    expires = (now + timedelta(days=VISIT_KEEP_DAYS)).isoformat(timespec="seconds")
    date = _visit_date(day, now.date())
    old_day = days[0][0].rstrip("에") if len(days) > 1 else ""
    date_change = bool(old_day or (day and change and ("날짜" in text or not (time or place))))
    if day[:1].isdigit() and date is None:
        return None
    if date and date < now.date().isoformat() and not whole_cancel:
        return None

    with _lock:
        con = _db()
        with con:
            con.execute("BEGIN IMMEDIATE")
            visits = [visit for visit in _active_visits(con, user_id, now) if who is None or visit["who"] == who]
            target_day = old_day if date_change else day
            if target_day:
                target_date = _visit_date(target_day, now.date())
                visits = [visit for visit in visits if (
                    visit["visit_date"] == target_date if target_date else visit["label"].rstrip("에") == target_day
                )]
            if len(times) > 1:
                old_time = _visit_time(times[0])
                visits = [visit for visit in visits if visit["visit_time"] == old_time]
            if whole_cancel:
                if time:
                    visits = [visit for visit in visits if visit["visit_time"] == time]
                if len(visits) == 1:
                    con.execute("UPDATE events SET visit_status='cancelled' WHERE id=? AND user_id=?",
                                (visits[0]["id"], user_id))
                    return "방문 약속 취소"
                return None
            if change:
                if len(visits) != 1 or not (time or place or (date_change and date)):
                    return None
            else:
                visits = [visit for visit in visits if day and (not time or visit["visit_time"] in (None, time))]
                if len(visits) > 1:
                    return None
            if visits:
                previous = visits[0]
                schedule_day = day if date_change else previous["label"]
                con.execute(
                    "UPDATE events SET detail=?, said=?, expires_at=?, visit_date=?, visit_time=?, visit_place=? "
                    "WHERE id=? AND user_id=?",
                    (f"{previous['who']}|{schedule_day}", text, expires,
                     date if date_change else previous["visit_date"], time or previous["visit_time"],
                     place or previous["visit_place"], previous["id"], user_id),
                )
                return "방문 약속 변경" if change else "방문 약속 저장"
            con.execute(
                "INSERT INTO events(user_id,kind,detail,said,at,expires_at,visit_date,visit_time,visit_place,visit_status) "
                "VALUES(?,'visit',?,?,?,?,?,?,?,'scheduled')",
                (user_id, f"{who}|{day}", text, stamp, expires, date, time, place),
            )
            return "방문 약속 저장"


def _visit_details(label, date, time, place):
    if date:
        day = datetime.fromisoformat(date)
        label = f"{day.month}월 {day.day}일"
    return " · ".join(part for part in (label, time, place) if part)


def _visit_summary(user_id):
    with _lock:
        visits = _active_visits(_db(), user_id, _now())
    if not visits:
        return None
    visit = visits[-1]
    who = REL_KO.get(visit["who"], visit["who"])
    details = _visit_details(visit["label"], visit["visit_date"], visit["visit_time"], visit["visit_place"])
    return f"방문 약속: {who} {details}"


def _clock(iso):
    t = datetime.fromisoformat(iso)
    ampm = "오전" if t.hour < 12 else "오후"
    return f"{ampm} {t.hour % 12 or 12}시 {t.minute}분"


def _call(rel, name):
    """부를 때 붙이는 말: 아들·딸 → 씨, 영감·남편 → 님, 손주·동생 → 그대로"""
    if rel in ("손자", "손녀", "동생", "친구"):
        return name
    if rel in ("영감", "남편", "아내", "할멈"):
        return f"{name} 님"
    return f"{name} 씨"


# ---------- 말 → 기억 (A단계 패턴) ----------
def capture(text, user_id="user_001"):
    """어르신 말에서 기억할 것을 찾아 저장. 저장한 내용을 짧게 돌려줌 (화면 표시용, 없으면 None)"""
    if not text:
        return None
    if (VISIT_CHANGE.search(text) or VISIT_CANCEL.search(text)) and (
        VISIT_PLAN.search(text) or VISIT_SCOPE.search(text)
    ):
        return _save_visit(text, user_id)
    m = NAME_FIX.search(text)
    if m and m.group(2) not in NOT_NAME:
        set_person(m.group(1), m.group(2), text, user_id=user_id)
        return f"{m.group(1)} 이름 → {m.group(2)} (고쳐 말함)"
    m = NAME_INTRO.search(text)
    if m and m.group(2) not in NOT_NAME and not NAME_ASK.search(text):
        set_person(m.group(1), m.group(2), text, user_id=user_id)
        return f"{m.group(1)} 이름 = {m.group(2)}"
    if MED_DONE.search(text) and not MED_UNSURE.search(text):
        when = MED_WHEN.search(text)
        add_event("med", f"{when.group(0)} 약" if when else "약", text,
                  MED_KEEP_DAYS, user_id=user_id)
        return f"약 먹음 ({when.group(0) if when else '시간 언급 없음'})"
    if not VISIT_ASK.search(text):
        return _save_visit(text, user_id)
    return None


# ---------- 기억으로 바로 대답 ----------
def answer(text, user_id="user_001"):
    """이름·방문 약속을 묻는 말이면 기억으로 바로 대답 (모르면 모른다고). 아니면 None"""
    if not text:
        return None
    m = NAME_ASK.search(text)
    if m:
        rel = m.group(1)
        name = get_person(rel, user_id=user_id)
        if name:
            return f"{_call(rel, name)}라고 하셨어요."
        return f"{REL_KO.get(rel, rel)} 성함은 아직 말씀 안 해 주셨어요. 알려 주시면 기억할게요."
    if VISIT_ASK.search(text) and not (VISIT_CANCEL.search(text) or VISIT_CHANGE.search(text)):
        with _lock:
            visits = _active_visits(_db(), user_id, _now())
        person = VISIT_PERSON.search(text)
        if person:
            visits = [visit for visit in visits if visit["who"] == person[1]]
        if not visits:
            return "누가 오신다는 말씀은 아직 못 들었어요."
        if len(visits) > 1 and re.search(r"어디|몇\s*시|언제", text):
            return "어느 방문 약속을 말씀하시나요?"
        visit = visits[-1]
        if "어디" in text and not visit["visit_place"]:
            return "방문 약속의 장소는 아직 기억에 없어요."
        if re.search(r"몇\s*시", text) and not visit["visit_time"]:
            return "방문 약속의 정확한 시간은 아직 기억에 없어요."
        who = REL_KO.get(visit["who"], visit["who"])
        details = _visit_details(visit["label"], visit["visit_date"], visit["visit_time"], visit["visit_place"])
        return f"{who} 방문 약속 정보는 {details}로 기록되어 있어요."
    return None


def med_today(user_id="user_001"):
    """오늘 약 먹었다고 말한 기록 → '오전 9시 10분' 형태 목록"""
    start = _now().replace(hour=0, minute=0, second=0, microsecond=0)
    return [(_clock(at), detail) for detail, at in events("med", start, user_id=user_id)]


def summary_line(user_id="user_001"):
    """대화 모델에 같이 넘길 한 줄 (없으면 None). 예: [기억] 아드님 이름: 민수 / 오늘 약: 오전 9시 10분"""
    parts = []
    people = all_people(user_id=user_id)
    if people:
        parts.append(", ".join(f"{REL_KO.get(k, k)} 이름: {v}" for k, v in people))
    meds = med_today(user_id=user_id)
    if meds:
        parts.append("오늘 약 먹었다고 하심: " + ", ".join(c for c, _ in meds))
    visit = _visit_summary(user_id)
    if visit:
        parts.append(visit)
    return "[기억] " + " / ".join(parts) if parts else None


def opener_summary_line(user_id="user_001"):
    """먼저 말 걸 때 쓸 근거 있는 기억. 이름·약 기록은 임의 추측을 막기 위해 제외."""
    visit = _visit_summary(user_id)
    return f"[기억] {visit}" if visit else None


def is_personal_question(text):
    """얼굴 ID가 없을 때 개인 기억을 추측해서 답하지 않도록 질문 여부를 확인."""
    return bool(text and (NAME_ASK.search(text) or VISIT_ASK.search(text)))


def memory_items(user_id):
    """관리 화면용 사용자별 기억 목록. 원문 전체 대화는 저장·반환하지 않음."""
    with _lock:
        con = _db()
        facts = con.execute(
            "SELECT id,kind,key,value,said FROM facts WHERE user_id=? ORDER BY id",
            (user_id,)).fetchall()
        event_rows = con.execute(
            "SELECT id,kind,detail,said,at,expires_at,visit_date,visit_time,visit_place,visit_status "
            "FROM events WHERE user_id=? ORDER BY id",
            (user_id,)).fetchall()
    items = [{"table": "facts", "id": row[0], "kind": row[1],
              "label": f"{REL_KO.get(row[2], row[2])} 이름: {row[3]}", "said": row[4]}
             for row in facts]
    for row in event_rows:
        if row[1] == "visit" and "|" in row[2]:
            who, when = row[2].split("|", 1)
            details = _visit_details(when, row[6], row[7], row[8])
            label = f"방문 약속: {REL_KO.get(who, who)} {details}"
            if row[9] == "cancelled":
                label += " (취소됨)"
        elif row[1] == "med":
            label = f"복약 기록: {row[2]}"
        else:
            label = f"{row[1]}: {row[2]}"
        items.append({"table": "events", "id": row[0], "kind": row[1],
                      "label": label, "said": row[3], "at": row[4],
                      "expires_at": row[5]})
    return items


def trash_memory_item(user_id, source_table, item_id):
    """기억 한 건을 복구 가능한 휴지통으로 이동."""
    if source_table not in ("facts", "events"):
        raise ValueError("삭제 가능한 기억 종류가 아님")
    with _lock:
        con = _db()
        columns = [row[1] for row in con.execute(f"PRAGMA table_info({source_table})")]
        row = con.execute(
            f"SELECT * FROM {source_table} WHERE id=? AND user_id=?",
            (int(item_id), user_id)).fetchone()
        if row is None:
            raise KeyError("기억 항목을 찾을 수 없음")
        payload = json.dumps(dict(zip(columns, row)), ensure_ascii=False)
        con.execute(
            "INSERT INTO memory_trash(user_id,source_table,source_id,payload,deleted_at) "
            "VALUES(?,?,?,?,?)",
            (user_id, source_table, int(item_id), payload,
             _now().isoformat(timespec="seconds")))
        con.execute(f"DELETE FROM {source_table} WHERE id=? AND user_id=?",
                    (int(item_id), user_id))
        con.commit()
    return True
