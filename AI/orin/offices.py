"""지금 대통령과 국무총리 이름. 하루에 한 번 위키데이터에서 확인해 파일에 적어 두고, 대답할 때는 적어 둔 것만 읽는다.

- 대답하는 동안 인터넷을 기다리지 않는다. 확인은 뒤에서 하고, 못 하면 마지막으로 확인한 이름을 KEEP_DAYS일까지 쓴다
- 위키데이터는 누구나 고칠 수 있어서, 이름이 바뀌면 SURE_HOURS시간 넘게 지나 다시 봐도 같을 때만 믿는다. 그사이에는 모른다고 한다
- 밖으로 나가는 정보는 "대한민국의 대통령, 총리"를 묻는 것뿐이다

시험:  python offices.py
"""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import threading
import time
import urllib.parse
import urllib.request

API = "https://www.wikidata.org/w/api.php?format=json&"
AGENT = {"User-Agent": "mobi-care-robot/1.0 (https://github.com/carebot-team/care-robot)"}
KOREA = "Q884"
OFFICES = {"대통령": "P35", "총리": "P6"}          # 국가원수, 행정부 수반
CHECKED = {"대통령": "이재명", "총리": "한성숙"}      # 2027-01-02에 신년사 기사와 국무총리비서실 누리집에서 직접 확인
CHECKED_AT = "2027-01-02T00:00:00"
FILE = Path(os.environ.get("MOBI_OFFICES_FILE") or Path.home() / ".cache/mobi/offices.json")
CHECK_HOURS, RETRY_MIN, SURE_HOURS, KEEP_DAYS, TIMEOUT_SEC = 24, 30, 20, 60, 10
_lock = threading.Lock()
_state = {"data": None, "trying": False, "tried": float("-inf")}


def get(**query):
    with urllib.request.urlopen(urllib.request.Request(API + urllib.parse.urlencode(query), headers=AGENT), timeout=TIMEOUT_SEC) as reply:
        return json.load(reply)


def in_office(claims):
    """지금 자리에 있는 한 사람의 번호. 끝난 날이 없는 사람이 하나가 아니면 None"""
    now = [claim for claim in claims if claim.get("rank") != "deprecated" and "P582" not in claim.get("qualifiers", {})
           and claim["mainsnak"].get("snaktype") == "value"]
    now = [claim for claim in now if claim["rank"] == "preferred"] or now
    found = {claim["mainsnak"]["datavalue"]["value"]["id"] for claim in now}
    return found.pop() if len(found) == 1 else None


def look_up(office):
    """위키데이터에 적힌 이름. 한글 이름이 아니거나 분명하지 않으면 None"""
    code = OFFICES[office]
    who = in_office(get(action="wbgetclaims", entity=KOREA, property=code).get("claims", {}).get(code, []))
    if not who:
        return None
    name = get(action="wbgetentities", ids=who, props="labels", languages="ko")["entities"][who].get("labels", {}).get("ko", {}).get("value", "")
    return name if re.fullmatch(r"[가-힣]{2,5}", name) else None


def load():
    if _state["data"] is None:
        try:
            _state["data"] = json.loads(FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _state["data"] = {}
        for office, name in CHECKED.items():
            kept = _state["data"].get(office)
            if not isinstance(kept, dict) or kept.get("at", "") < CHECKED_AT:
                _state["data"][office] = {"name": name, "at": CHECKED_AT}
    return _state["data"]


def note(office, seen, now):
    """확인한 이름을 적는다. 처음 보는 이름이면 시간을 두고 한 번 더 같을 때까지 기다린다"""
    kept, at = load()[office], now.isoformat(timespec="seconds")
    if not seen:
        return
    if seen == kept["name"]:
        load()[office] = {"name": seen, "at": at}
    elif kept.get("new") != seen:
        kept.update(new=seen, new_at=at)
    elif now - datetime.fromisoformat(kept["new_at"]) >= timedelta(hours=SURE_HOURS):
        print(f"[자리] {office}이 바뀜 · {kept['name']} → {seen}", flush=True)
        load()[office] = {"name": seen, "at": at}


def check():
    try:
        for office in OFFICES:
            seen = look_up(office)
            with _lock:
                note(office, seen, datetime.now())
        with _lock:
            load()["checked"] = datetime.now().isoformat(timespec="seconds")
            FILE.parent.mkdir(parents=True, exist_ok=True)
            part = FILE.with_suffix(".part")
            part.write_text(json.dumps(load(), ensure_ascii=False), encoding="utf-8")
            part.replace(FILE)
    except Exception as error:                # 인터넷이 없어도 대화는 계속
        print(f"[자리] 확인하지 못함 · {type(error).__name__}", flush=True)
    finally:
        _state["trying"] = False


def refresh():
    """확인한 지 하루가 지났으면 뒤에서 다시 확인한다. 부른 쪽은 기다리지 않는다"""
    with _lock:
        checked = load().get("checked", "")
        fresh = checked and datetime.now() - datetime.fromisoformat(checked) < timedelta(hours=CHECK_HOURS)
        if fresh or _state["trying"] or time.monotonic() - _state["tried"] < RETRY_MIN * 60:
            return
        _state.update(trying=True, tried=time.monotonic())
    threading.Thread(target=check, daemon=True).start()


def who(office):
    """지금 그 자리에 있는 분의 이름. 바뀌는 중이거나 오래 확인하지 못했으면 None"""
    with _lock:
        kept = load()[office]
        if kept.get("new") or datetime.now() - datetime.fromisoformat(kept["at"]) > timedelta(days=KEEP_DAYS):
            return None
        return kept["name"]


if __name__ == "__main__":
    for office in OFFICES:
        print(office, look_up(office))
