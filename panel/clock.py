"""Таймеры и будильники: разбор ввода, хранение (clocks.json), расчёт срабатываний. Страницы и окно сигнала — в pages.py."""
import datetime
import os
import re
import time
import winsound

from .common import CFG_DIR, load_json, log, save_json

FILE = os.path.join(CFG_DIR, "clocks.json")
SOUND = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Media", "Alarm01.wav")
SOUND_MAX_S = 120      # дольше не звенеть, окно остаётся
LATE_S = 10 * 60       # опоздали больше (ПК спал/был выключен) — показать без звука
MAX_TIMER_S = 99 * 3600
DAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")


def parse_duration(text):
    """«10» — минуты; «1ч 20м», «90с», «1,5ч». Секунды или None."""
    t = text.strip().lower().replace(",", ".")
    if re.fullmatch(r"\d+(\.\d+)?", t):
        s = float(t) * 60
    else:
        part = r"(\d+(?:\.\d+)?)\s*(ч|м|с|h|m|s)[а-яa-z]*\.?\s*"
        if not re.fullmatch(f"(?:{part})+", t):
            return None
        mult = {"ч": 3600, "h": 3600, "м": 60, "m": 60, "с": 1, "s": 1}
        s = sum(float(n) * mult[u] for n, u in re.findall(part, t))
    s = round(s)
    return s if 1 <= s <= MAX_TIMER_S else None


def parse_time(text):
    """«7:30», «7.30», «730», «7» -> "07:30" или None."""
    m = re.fullmatch(r"(\d{1,2})(?:[:. ]?(\d{2}))?", text.strip())
    if not m:
        return None
    h, mi = int(m[1]), int(m[2] or 0)
    return f"{h:02d}:{mi:02d}" if h < 24 and mi < 60 else None


def next_time(hhmm, days, now=None):
    """Ближайшее срабатывание строго после now; days — дни недели (0 = пн), пусто — один раз."""
    now = datetime.datetime.fromtimestamp(time.time() if now is None else now)
    h, m = map(int, hhmm.split(":"))
    for i in range(8):
        d = (now + datetime.timedelta(days=i)).replace(hour=h, minute=m, second=0, microsecond=0)
        if d > now and (not days or d.weekday() in days):
            return d.timestamp()


def fmt_left(s):
    s = max(0, int(s + 0.999))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_days(days):
    d = sorted(days)
    return {(): "один раз", (0, 1, 2, 3, 4): "по будням", (5, 6): "по выходным",
            tuple(range(7)): "каждый день"}.get(tuple(d)) or " ".join(DAYS[i] for i in d)


class Clocks:
    """timers: {id, label, total, end | left (на паузе)}; alarms: {id, time, days, label, on, next}."""

    def __init__(self, path=FILE):
        self.path = path
        d = load_json(path)
        self.timers, self.alarms = d.get("timers", []), d.get("alarms", [])
        self._id = max([x["id"] for x in self.timers + self.alarms], default=0)

    def save(self):
        save_json(self.path, {"timers": self.timers, "alarms": self.alarms})

    def new_id(self):
        self._id += 1
        return self._id

    def add_timer(self, seconds, label=""):
        self.timers.append({"id": self.new_id(), "label": label, "total": seconds, "end": time.time() + seconds})
        self.save()

    def pause_timer(self, t):
        if "end" in t:
            t["left"] = max(1, t.pop("end") - time.time())
        else:
            t["end"] = time.time() + t.pop("left")
        self.save()

    @staticmethod
    def left(t):
        return t["left"] if "left" in t else t["end"] - time.time()

    def add_alarm(self, hhmm, days, label=""):
        self.alarms.append({"id": self.new_id(), "time": hhmm, "days": sorted(days), "label": label,
                            "on": True, "next": next_time(hhmm, days)})
        self.alarms.sort(key=lambda a: a["time"])
        self.save()

    def toggle_alarm(self, a):
        a["on"] = not a["on"]
        if a["on"]:
            a["next"] = next_time(a["time"], a["days"])
        self.save()

    def remove(self, x):
        self.timers = [t for t in self.timers if t["id"] != x["id"]]
        self.alarms = [a for a in self.alarms if a["id"] != x["id"]]
        self.save()

    def nearest_timer(self):
        run = [t for t in self.timers if "end" in t]
        return min(run, key=lambda t: t["end"]) if run else self.timers[0] if self.timers else None

    def nearest_alarm(self):
        return min((a for a in self.alarms if a["on"]), key=lambda a: a["next"], default=None)

    def due(self, now=None):
        """Что сработало: [{kind, title, label, late}]. Таймер удаляется, разовый будильник выключается."""
        now = time.time() if now is None else now
        out = []
        for t in [t for t in self.timers if "end" in t and t["end"] <= now]:
            self.timers.remove(t)
            out.append({"kind": "timer", "title": f"Таймер {fmt_left(t['total'])}", "label": t["label"],
                        "at": t["end"], "late": now - t["end"] > LATE_S})
        for a in self.alarms:
            if a["on"] and a["next"] <= now:
                out.append({"kind": "alarm", "title": f"Будильник {a['time']}", "label": a["label"],
                            "at": a["next"], "late": now - a["next"] > LATE_S})
                if a["days"]:
                    a["next"] = next_time(a["time"], a["days"], now)
                else:
                    a["on"] = False
        if out:
            self.save()
        return out


def sound(on):
    try:
        if on:
            winsound.PlaySound(SOUND, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_LOOP)
        else:
            winsound.PlaySound(None, 0)
    except RuntimeError as e:
        log.error("alarm sound: %s", e)
