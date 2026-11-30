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
  - 방문 약속   "딸이 주말에 온대"                   → events(visit, 딸|주말에)     7일 보관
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

VISIT_SAY = re.compile(rf"({REL})(?:이|가|네|네 식구|네 가족)?\s*"
                       r"(오늘|내일|모레|이번 주말에?|주말에?|다음 주에?|[월화수목금토일]요일에?|이따가?|저녁에|오후에)\s*"
                       r"(?:온대|온데|온다|온다고|온다네|온다더라|오신대|오신데|오신다|오기로|올 거|올거|들른대|들른데|들른다|놀러 온)")
VISIT_ASK = re.compile(r"누가 온다|누가 오기로|언제 온다|언제 오기로|온다고 했")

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
        for table in ("facts", "events"):
            columns = {row[1] for row in _con.execute(f"PRAGMA table_info({table})")}
            if "user_id" not in columns:
                # 기존 기억은 지금까지 등록 사용자 한 명이 사용했으므로 user_001에 귀속한다.
                _con.execute(
                    f"ALTER TABLE {table} ADD COLUMN user_id TEXT NOT NULL DEFAULT 'user_001'")
        _con.execute("CREATE INDEX IF NOT EXISTS facts_user ON facts(user_id, kind, key)")
        _con.execute("CREATE INDEX IF NOT EXISTS events_user ON events(user_id, kind, at)")
        _con.commit()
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
    m = VISIT_SAY.search(text)
    if m:
        add_event("visit", f"{m.group(1)}|{m.group(2)}", text, VISIT_KEEP_DAYS,
                  replace_same=True, user_id=user_id)
        return f"방문 약속: {m.group(1)}, {m.group(2)}"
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
    if VISIT_ASK.search(text):
        rows = events("visit", _now() - timedelta(days=VISIT_KEEP_DAYS), user_id=user_id)
        if not rows:
            return "누가 오신다는 말씀은 아직 못 들었어요."
        detail, at = rows[-1]
        who, when = detail.split("|")
        said_day = datetime.fromisoformat(at).date()
        prefix = "" if said_day == _now().date() else f"{said_day.month}월 {said_day.day}일에 "
        return f"{prefix}{REL_KO.get(who, who)}께서 {when} 오신다고 하셨어요."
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
    visits = events("visit", _now() - timedelta(days=VISIT_KEEP_DAYS), user_id=user_id)
    if visits:
        who, when = visits[-1][0].split("|")
        parts.append(f"방문 약속: {REL_KO.get(who, who)} {when}")
    return "[기억] " + " / ".join(parts) if parts else None


def opener_summary_line(user_id="user_001"):
    """먼저 말 걸 때 쓸 근거 있는 기억. 이름·약 기록은 임의 추측을 막기 위해 제외."""
    visits = events("visit", _now() - timedelta(days=VISIT_KEEP_DAYS), user_id=user_id)
    if not visits:
        return None
    who, when = visits[-1][0].split("|")
    return f"[기억] 방문 약속: {REL_KO.get(who, who)} {when}"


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
            "SELECT id,kind,detail,said,at,expires_at FROM events WHERE user_id=? ORDER BY id",
            (user_id,)).fetchall()
    items = [{"table": "facts", "id": row[0], "kind": row[1],
              "label": f"{REL_KO.get(row[2], row[2])} 이름: {row[3]}", "said": row[4]}
             for row in facts]
    for row in event_rows:
        if row[1] == "visit" and "|" in row[2]:
            who, when = row[2].split("|", 1)
            label = f"방문 약속: {REL_KO.get(who, who)} {when}"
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
