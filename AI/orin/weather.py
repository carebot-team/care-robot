"""
weather.py — 현재 날씨를 가져와서 sLM용 [참고] 힌트 한 줄로 만들기 (Open-Meteo, API 키 없음)

- 위치: 아래 LAT/LON (기본: 서울 강서구 화곡동)
- 3초 안에 응답이 없으면 포기, 10분 동안 결과를 저장해 두고 재사용
- 오늘 + 내일 예보 (내일: 하늘, 최저·최고, 강수확률). 모레부터는 안 가져옴 → "모른다"
- 인터넷이 안 되면 None → 대화 코드가 "날씨는 모른다고 말해" 힌트를 대신 씀
- 밖으로 나가는 정보는 위도·경도뿐 (영상·대화·감정은 보내지 않음)

단독 테스트:  python weather.py
"""
import json
import threading
import time
import urllib.request

LAT, LON = 37.54, 126.84          # 서울 강서구 화곡동 (로봇 위치가 바뀌면 여기만 수정)
PLACE = "서울 강서구"
TIMEOUT_SEC = 3
CACHE_SEC = 900

URL = ("https://previous-runs-api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"   # 센터 회선에서 api 서버가 막혀서 (11/18)
       "&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,precipitation,wind_speed_10m"
       "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=2"
       "&timezone=Asia%2FSeoul")

_cache = {"t": 0.0, "data": None, "fail_t": 0.0}
FAIL_WAIT_SEC = 60      # 실패하면 60초 동안 다시 안 부름 (인터넷이 끊겼을 때 매번 3초씩 기다리지 않게)


def describe(code):
    """WMO 날씨 코드 → 한국어"""
    if code == 0:
        return "맑음"
    if code == 1:
        return "대체로 맑음"
    if code == 2:
        return "구름 조금"
    if code == 3:
        return "흐림"
    if code in (45, 48):
        return "안개"
    if 51 <= code <= 57:
        return "이슬비"
    if 61 <= code <= 67:
        return "비"
    if 71 <= code <= 77:
        return "눈"
    if 80 <= code <= 82:
        return "소나기"
    if code in (85, 86):
        return "눈 소나기"
    if 95 <= code <= 99:
        return "천둥번개"
    return "알 수 없음"


def wind_text(kmh):
    if kmh < 10:
        return "약함"
    if kmh < 25:
        return "조금 붊"
    return "강함"


def get_weather():
    """현재 날씨 dict (실패하면 None). 10분 캐시."""
    now = time.time()
    if _cache["data"] and now - _cache["t"] < CACHE_SEC:
        return _cache["data"]
    if now - _cache["fail_t"] < FAIL_WAIT_SEC:
        return None
    try:
        with urllib.request.urlopen(URL.format(lat=LAT, lon=LON), timeout=TIMEOUT_SEC) as r:
            res = json.load(r)
        cur, day = res["current"], res.get("daily", {})
        first = lambda k, d=None: (day.get(k) or [d])[0]
        data = {
            "sky": describe(int(cur["weather_code"])),
            "temp": round(float(cur["temperature_2m"])),
            "feels": round(float(cur["apparent_temperature"])),
            "rain": float(cur["precipitation"]),
            "wind": wind_text(float(cur["wind_speed_10m"])),
            "humid": round(float(cur["relative_humidity_2m"])),
            "tmax": round(float(first("temperature_2m_max", cur["temperature_2m"]))),
            "tmin": round(float(first("temperature_2m_min", cur["temperature_2m"]))),
            "pop": int(first("precipitation_probability_max", 0) or 0),
            "tomorrow": None,
        }
        days = day.get("temperature_2m_max") or []
        if len(days) >= 2:                     # 내일 예보 (없으면 None → 내일 날씨는 "모른다")
            data["tomorrow"] = {
                "sky": describe(int((day.get("weather_code") or [0, 0])[1])),
                "tmax": round(float(day["temperature_2m_max"][1])),
                "tmin": round(float(day["temperature_2m_min"][1])),
                "pop": int((day.get("precipitation_probability_max") or [0, 0])[1] or 0),
            }
    except Exception as e:                     # 인터넷 끊김·차단·응답 이상 → 모름
        print(f"  [날씨 실패] {type(e).__name__}: {e}")
        _cache["fail_t"] = now
        return None
    _cache.update(t=now, data=data)
    return data


_fetching = threading.Lock()


def known_weather():
    """이미 받아 둔 날씨만. 없거나 오래됐으면 뒤에서 새로 받고, 기다리지 않는다"""
    if not _cache.get("data") or time.time() - _cache.get("t", 0) >= CACHE_SEC:
        if _fetching.acquire(blocking=False):            # 받는 중이면 또 받지 않는다
            def fetch():
                try:
                    get_weather()
                finally:
                    _fetching.release()

            threading.Thread(target=fetch, daemon=True).start()
    return _cache.get("data")


def advice(w):
    """기온·습도·비·바람 → 추천 (규칙, 모델이 지어내지 않게 코드가 정함)"""
    tips = []
    f = w["feels"]
    if f < 0:
        tips.append("두꺼운 외투와 장갑")
    elif f < 10:
        tips.append("따뜻한 외투")
    elif f < 17:
        tips.append("얇은 겉옷")
    elif f < 23:
        tips.append("가벼운 옷")
    elif f < 28:
        tips.append("시원한 옷")
    else:
        tips.append("시원한 옷과 물 자주 마시기")
    if w["tmax"] - w["tmin"] >= 10:
        tips.append("일교차가 커서 겉옷 챙기기")
    if w["rain"] > 0 or w["pop"] >= 50:
        tips.append("우산 챙기기")
    if w["humid"] >= 80:
        tips.append("습해서 통풍 잘 되는 옷")
    elif w["humid"] <= 30:
        tips.append("건조해서 물 자주 마시기")
    if w["wind"] == "강함":
        tips.append("바람막이")
    return ", ".join(tips)


def weather_hint():
    """sLM에 넣을 [참고] 본문 (실패하면 None). 대화 코드가 앞에 '[참고] '를 붙임"""
    w = get_weather()
    if w is None:
        return None
    rain = "지금 비 없음" if w["rain"] == 0 else f"지금 비 {w['rain']:.1f}mm"
    return (f"지금 {PLACE} 날씨: {w['sky']}, 기온 {w['temp']}도(체감 {w['feels']}도), 습도 {w['humid']}%, "
            f"{rain}, 오늘 강수확률 {w['pop']}%, 최저 {w['tmin']}도 최고 {w['tmax']}도, 바람 {w['wind']}. "
            f"추천: {advice(w)}. 기온과 습도를 말하고, 추천에 맞게 말해. 이 값만 사용해.")


def clothes_for(temp):
    """기온 → 옷 (weather_sentence와 같은 기준)"""
    return ("두꺼운 외투랑 장갑" if temp < 0 else "따뜻한 외투" if temp < 10 else "얇은 겉옷" if temp < 17
            else "가벼운 옷" if temp < 23 else "시원한 옷")


def tomorrow_hint():
    """내일 이야기일 때 sLM에 넣을 [참고] 본문 (실패하면 None)"""
    w = get_weather()
    t = w and w.get("tomorrow")
    if not t:
        return None
    umbrella = ", 우산 챙기기" if t["pop"] >= 50 else ""
    return (f"내일 {PLACE} 예보: {t['sky']}, 최저 {t['tmin']}도 최고 {t['tmax']}도, 강수확률 {t['pop']}%. "
            f"추천: {clothes_for((t['tmin'] + t['tmax']) / 2)}{umbrella}. 내일 이야기에는 이 값만 사용해. "
            f"모레부터는 모른다고 해.")


def tomorrow_sentence():
    """'내일 날씨'만 묻는 질문에 바로 쓸 대답 (실패하면 None)"""
    w = get_weather()
    t = w and w.get("tomorrow")
    if not t:
        return None
    sky = SKY_PHRASE.get(t["sky"], f"{t['sky']}이고")
    rain = (f" 비 올 확률이 {t['pop']}%라 우산 꼭 챙기세요." if t["pop"] >= 50
            else f" 비 올 확률은 {t['pop']}%예요.")
    return (f"내일 {PLACE}는 {sky} 최저 {t['tmin']}도, 최고 {t['tmax']}도예요."
            f"{rain} {clothes_for((t['tmin'] + t['tmax']) / 2)} 준비하시면 좋겠어요.")


def weather_short():
    """[지금 상황] 줄에 넣을 짧은 날씨 (실패하면 None). 예: '서울 강서구 대체로 맑음 16도'"""
    w = get_weather()
    return None if w is None else f"{PLACE} {w['sky']} {w['temp']}도"


def daily_range_phrase(w, hour=None):
    """일교차가 클 때 지금 시각에 맞는 한 문장 (숫자는 API 값)"""
    if hour is None:
        hour = time.localtime().tm_hour
    if 5 <= hour < 10:
        return f"낮에는 {w['tmax']}도까지 올라서 일교차가 커요. 얇은 옷을 겹쳐 입으시면 좋아요."
    if 10 <= hour < 15:
        return f"아침저녁으로는 {w['tmin']}도까지 떨어지니까, 나가실 땐 겉옷 꼭 챙기세요."
    if 15 <= hour < 18:
        return "해 지면 금방 쌀쌀해져요. 나가시려면 겉옷 하나 챙기세요."
    if 18 <= hour < 22:
        return "밤이 되면서 점점 쌀쌀해지고 있어요. 따뜻하게 계세요."
    t = w.get("tomorrow")
    if t:                                            # 밤 10시~새벽: 내일 아침 최저
        return f"내일 아침엔 {t['tmin']}도까지 내려가요. 이불 따뜻하게 덮고 주무세요."
    return "밤사이 더 쌀쌀해질 수 있어요. 따뜻하게 주무세요."


SKY_PHRASE = {"맑음": "맑고", "대체로 맑음": "대체로 맑고", "구름 조금": "구름이 조금 있고", "흐림": "흐리고",
              "안개": "안개가 끼고", "이슬비": "이슬비가 내리고", "비": "비가 오고", "눈": "눈이 오고",
              "소나기": "소나기가 오고", "눈 소나기": "눈이 날리고", "천둥번개": "천둥번개가 치고"}


def weather_sentence(ask_rain=False):
    """날씨만 묻는 질문에 바로 쓸 대답 (숫자 포함, 실패하면 None). ask_rain: 비·우산을 물었는지"""
    w = get_weather()
    if w is None:
        return None
    if ask_rain and w["rain"] == 0 and w["pop"] >= 50:      # 우산을 물었는데 기온과 옷부터 말하지 않게
        return f"네, 지금은 안 오지만 오늘 {'눈이나 비' if w['tmin'] <= 2 else '비'} 올 확률이 {w['pop']}%예요. 우산 챙기세요."
    f = w["feels"]
    clothes = ("두꺼운 외투랑 장갑" if f < 0 else "따뜻한 외투" if f < 10 else "얇은 겉옷" if f < 17
               else "가벼운 옷" if f < 23 else "시원한 옷")
    extra = ""                                   # 덧붙일 말은 하나만 (우선순위: 비 > 바람 > 일교차 > 습도)
    if w["rain"] > 0:
        extra = " 우산도 꼭 챙기세요."
    elif w["pop"] >= 50:                         # 맑은데 우산 이야기만 하면 엉뚱하게 들린다
        extra = f" 오늘 {'눈이나 비' if w['tmin'] <= 2 else '비'} 올 확률이 {w['pop']}%라 우산도 챙기세요."
    elif ask_rain:
        extra = f" 오늘 비 소식은 없어요(강수확률 {w['pop']}%)."
    elif w["wind"] == "강함":
        extra = " 바람이 세니 바람막이도 챙기세요."
    elif w["tmax"] - w["tmin"] >= 10:
        extra = " " + daily_range_phrase(w)
    elif w["humid"] >= 80:
        extra = " 습하니 통풍 잘 되는 옷이 좋아요."
    elif w["humid"] <= 30:
        extra = " 건조하니 물 자주 드세요."
    if f >= 28:
        extra += " 물도 자주 드세요."
    sky = SKY_PHRASE.get(w["sky"], f"{w['sky']}이고")
    return (f"지금 {PLACE}는 {sky} {w['temp']}도예요. 체감 {f}도에 습도 {w['humid']}%라, "
            f"{clothes.replace('외투랑 장갑', '외투 입고 장갑도 끼') + '시면' if '장갑' in clothes else clothes + ' 입으시면'} 좋겠어요.{extra}")


if __name__ == "__main__":
    t0 = time.time()
    print(weather_hint())
    print(weather_sentence())
    print(tomorrow_hint())
    print(tomorrow_sentence())
    print(f"({time.time() - t0:.2f}s)")
    t0 = time.time()
    weather_hint()
    print(f"두 번째 호출(캐시): {time.time() - t0:.3f}s")
