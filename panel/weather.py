"""Карточка «Погода»: сейчас, по часам и по дням из Open-Meteo (бесплатно, без ключа).

Город и координаты — в panel.json: "weather": {"city": "...", "lat": 0.0, "lon": 0.0}.
Без них карточки нет.
"""
import datetime
import json
import time
import urllib.parse
import urllib.request

from .common import BAD, OK, WARN, log

WEATHER_EVERY = 30 * 60
URL = "https://api.open-meteo.com/v1/forecast?"

# коды погоды WMO -> (значок днём, ночью, подпись)
CODES = {
    0: ("☀", "🌙", "ясно"), 1: ("🌤", "🌙", "почти ясно"), 2: ("⛅", "☁", "переменная облачность"),
    3: ("☁", "☁", "пасмурно"), 45: ("🌫", "🌫", "туман"), 48: ("🌫", "🌫", "изморозь"),
    51: ("🌦", "🌧", "морось"), 53: ("🌦", "🌧", "морось"), 55: ("🌧", "🌧", "сильная морось"),
    56: ("🌧", "🌧", "ледяная морось"), 57: ("🌧", "🌧", "ледяная морось"),
    61: ("🌦", "🌧", "небольшой дождь"), 63: ("🌧", "🌧", "дождь"), 65: ("🌧", "🌧", "ливень"),
    66: ("🌧", "🌧", "ледяной дождь"), 67: ("🌧", "🌧", "ледяной дождь"),
    71: ("🌨", "🌨", "небольшой снег"), 73: ("🌨", "🌨", "снег"), 75: ("❄", "❄", "сильный снег"),
    77: ("🌨", "🌨", "снежная крупа"), 80: ("🌦", "🌧", "ливни"), 81: ("🌧", "🌧", "ливни"),
    82: ("⛈", "⛈", "сильные ливни"), 85: ("🌨", "🌨", "снегопад"), 86: ("❄", "❄", "сильный снегопад"),
    95: ("⛈", "⛈", "гроза"), 96: ("⛈", "⛈", "гроза с градом"), 99: ("⛈", "⛈", "гроза с градом"),
}
WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")


def icon(code, day=True):
    c = CODES.get(code, ("·", "·", "?"))
    return c[0] if day else c[1]


def text(code):
    return CODES.get(code, ("", "", "?"))[2]


def deg(t):
    return f"{round(t)}°"  # не :.0f — тот пишет «-0°»


def temp_color(t):
    """Цвет температуры: от синего (мороз) через зелёный и жёлтый к красному (жара)."""
    stops = ((0, "#60a5fa"), (12, OK), (22, WARN), (33, BAD))
    if t <= stops[0][0]:
        return stops[0][1]
    for (t1, c1), (t2, c2) in zip(stops, stops[1:]):
        if t <= t2:
            k = (t - t1) / (t2 - t1)
            return "#" + "".join(f"{round(int(c1[i:i + 2], 16) * (1 - k) + int(c2[i:i + 2], 16) * k):02x}" for i in (1, 3, 5))
    return stops[-1][1]


def fetch(lat, lon):
    q = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 8, "wind_speed_unit": "ms",
        "current": "temperature_2m,apparent_temperature,weather_code,is_day,wind_speed_10m,relative_humidity_2m",
        "hourly": "temperature_2m,apparent_temperature,weather_code,precipitation_probability,is_day,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset",
    })
    with urllib.request.urlopen(URL + q, timeout=15) as r:
        d = json.load(r)
    cur, hr, dl = d["current"], d["hourly"], d["daily"]
    now = cur["time"][:13]  # "YYYY-MM-DDTHH"
    start = next((i for i, t in enumerate(hr["time"]) if t[:13] >= now), 0)
    hours = [{"t": hr["time"][i][11:16], "date": hr["time"][i][:10], "temp": hr["temperature_2m"][i],
              "feels": hr["apparent_temperature"][i], "code": hr["weather_code"][i], "day": bool(hr["is_day"][i]),
              "rain": hr["precipitation_probability"][i], "wind": hr["wind_speed_10m"][i]}
             for i in range(start + 1, min(start + 25, len(hr["time"])))]  # следующие 24 часа
    days = [{"date": dl["time"][i], "code": dl["weather_code"][i], "min": dl["temperature_2m_min"][i],
             "max": dl["temperature_2m_max"][i], "rain": dl["precipitation_probability_max"][i],
             "sunrise": dl["sunrise"][i][11:16], "sunset": dl["sunset"][i][11:16]} for i in range(len(dl["time"]))]
    return {"temp": cur["temperature_2m"], "feels": cur["apparent_temperature"], "code": cur["weather_code"],
            "day": bool(cur["is_day"]), "wind": cur["wind_speed_10m"], "hum": cur["relative_humidity_2m"],
            "hours": hours, "days": days, "ts": time.time()}


WEEKDAYS_FULL = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")


def day_name(date, today=None, full=False):
    d = datetime.date.fromisoformat(date)
    today = today or datetime.date.today()
    if d == today:
        return "сегодня"
    if d == today + datetime.timedelta(days=1):
        return "завтра"
    return (WEEKDAYS_FULL if full else WEEKDAYS)[d.weekday()]


def updated(w):
    age = (time.time() - w.get("ts", 0)) / 60
    return f"обновлено {int(age)} мин назад" if age >= 1 else "обновлено только что"


def tip(w, city=""):
    """Подсказка к «сейчас» (формат блоков — ui.Tip)."""
    out = [f"{city + ' · ' if city else ''}сейчас\n"
           f"{icon(w['code'], w['day'])}  {text(w['code']).capitalize()}, {deg(w['temp'])}\n"
           f"ощущается как {deg(w['feels'])}",
           f"💨  ветер {w['wind']:.0f} м/с\n💧  влажность {w['hum']:.0f} %"]
    if w["days"]:
        d = w["days"][0]
        out.append(f"сегодня {round(d['min'])}…{deg(d['max'])}\n🌅  восход {d['sunrise']}   🌇  закат {d['sunset']}")
    out.append(f"~{updated(w)}\nклик — по часам и дням")
    return "\n\n".join(out)


def hour_tip(h):
    out = [f"{day_name(h['date'])}, {h['t']}\n{icon(h['code'], h['day'])}  {text(h['code']).capitalize()}, "
           f"{deg(h['temp'])}\nощущается как {deg(h['feels'])}",
           f"💨  ветер {h['wind']:.0f} м/с" + (f"\n☔  осадки {h['rain']} %" if h.get("rain") else "")]
    return "\n\n".join(out)


def day_tip(d):
    out = [f"{day_name(d['date'], full=True).capitalize()}, {d['date'][8:10]}.{d['date'][5:7]}\n"
           f"{icon(d['code'])}  {text(d['code']).capitalize()}\n{round(d['min'])}…{deg(d['max'])}"]
    if d.get("rain"):
        out.append(f"☔  осадки до {d['rain']} %")
    out.append(f"🌅  восход {d['sunrise']}\n🌇  закат {d['sunset']}")
    return "\n\n".join(out)


def weather_worker(put, get_place):
    """get_place() -> (city, lat, lon) или None; данные — ("weather", dict | None)."""
    while True:
        place = get_place()
        if not place:
            put(("weather", None))
            time.sleep(60)
            continue
        city, lat, lon = place
        try:
            put(("weather", dict(fetch(lat, lon), city=city)))
            time.sleep(WEATHER_EVERY)
        except Exception as e:
            log.info("weather: %s", e)
            time.sleep(300)
