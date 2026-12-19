"""Карточка «Сервер»: опрос /api/status домашнего сервера (Домбот) и тревога в Телеграм.

Адреса по порядку — сначала домашняя сеть, потом Tailscale: config.json {"key": "...", "urls": [...]}.
Если сервер молчит ALERT_AFTER_MIN (дольше в окно плановой перезагрузки 04:25–05:00), Панель сама
пишет в Телеграм от бота (бот не может сообщить, что телефон умер), повторяет раз в REMIND_MIN и
сообщает, когда сервер вернулся. Нужны "tg_token" и "tg_chat". Роутер не отвечает — значит, без сети
сам ПК, и это не считается. Состояние — alert.json (переживает перезапуск).

Ключи:  python -m panel.server --set-key KEY
        python -m panel.server --set-telegram TOKEN CHAT_ID
        python -m panel.server --set-urls http://дом:8080 http://tailscale:8080
"""
import datetime
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request

from .common import CFG_DIR, log

CFG = os.path.join(CFG_DIR, "config.json")
ALERT_STATE = os.path.join(CFG_DIR, "alert.json")
REFRESH_MS = 60_000
ALERT_AFTER_MIN = 5         # сервер молчит столько -> тревога
REBOOT_WINDOW = (4, 25, 5, 0)  # 04:25-05:00 плановая перезагрузка: ждать дольше
REBOOT_AFTER_MIN = 15
REMIND_MIN = 180            # повтор, пока не ответит
ROUTER = ("192.168.1.1", 80)


def load_cfg():
    try:
        with open(CFG, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_cfg(cfg):
    os.makedirs(CFG_DIR, exist_ok=True)
    with open(CFG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)


def fetch(cfg):
    """(status dict, base url) or (None, error text)."""
    err = "нет ключа в config.json" if cfg.get("urls") else "нет адреса в config.json"
    for base in cfg.get("urls") or []:
        if not cfg.get("key"):
            break
        try:
            req = urllib.request.Request(f"{base}/api/status", headers={"X-Status-Key": cfg["key"]})
            with urllib.request.urlopen(req, timeout=6) as r:
                return json.load(r), base
        except Exception as e:  # try the next address
            err = "нет связи с сервером" if not isinstance(e, urllib.error.HTTPError) else f"ошибка {e.code}"
    return None, err


def router_ok():
    """False when the PC itself has no home network (then a silent server proves nothing)."""
    try:
        socket.create_connection(ROUTER, timeout=3).close()
        return True
    except OSError:
        return False


def tg_send(cfg, text):
    data = json.dumps({"chat_id": cfg["tg_chat"], "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{cfg['tg_token']}/sendMessage", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r).get("ok", False)


def fmt_min(sec):
    m = int(sec // 60)
    return f"{m // 60} ч {m % 60} мин" if m >= 60 else f"{m} мин"


class Guard:
    """Tracks server reachability and sends the Telegram alarm / all-clear. Called from worker threads."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        try:
            with open(ALERT_STATE, encoding="utf-8") as f:
                self.st = json.load(f)
        except (OSError, ValueError):
            self.st = {}

    def _save(self):
        with open(ALERT_STATE, "w", encoding="utf-8") as f:
            json.dump(self.st, f)

    def _send(self, text):
        if not (self.cfg.get("tg_token") and self.cfg.get("tg_chat")):
            return False
        try:
            ok = tg_send(self.cfg, text)
            log.info("telegram sent: %s", text.splitlines()[0])
            return ok
        except Exception as e:  # PC offline / Telegram down -> retry on the next poll
            log.warning("telegram failed: %s", e)
            return False

    @staticmethod
    def _limit(now):
        t = datetime.datetime.fromtimestamp(now)
        h1, m1, h2, m2 = REBOOT_WINDOW
        in_win = (h1, m1) <= (t.hour, t.minute) < (h2, m2)
        return (REBOOT_AFTER_MIN if in_win else ALERT_AFTER_MIN) * 60

    def update(self, up, now=None):
        """up: True/False. Returns the down-since timestamp (or None) for the widget."""
        now = now or time.time()
        with self.lock:
            st = self.st
            if up:
                if st.get("down_since"):
                    since = st["down_since"]
                    if st.get("alerted"):
                        hm = lambda t: datetime.datetime.fromtimestamp(t).strftime("%H:%M")
                        self._send(f"🟢 Сервер снова в сети.\nНе было связи {fmt_min(now - since)} "
                                   f"(с {hm(since)} до {hm(now)}).")
                    log.info("server back after %s", fmt_min(now - since))
                    self.st = {}
                    self._save()
                return None
            if not router_ok():
                log.info("router unreachable too: PC offline, not counting")
                return st.get("down_since")
            if not st.get("down_since"):
                st["down_since"] = now
                log.warning("server not answering")
                self._save()
            down = now - st["down_since"]
            last = st.get("last_alert")
            due = (not st.get("alerted") and down >= self._limit(st["down_since"])) or \
                  (st.get("alerted") and last and now - last >= REMIND_MIN * 60)
            if due:
                since = datetime.datetime.fromtimestamp(st["down_since"]).strftime("%H:%M")
                head = "🔴 Сервер не отвечает" if not st.get("alerted") else "🔴 Сервер всё ещё не отвечает"
                if self._send(f"{head} с {since} ({fmt_min(down)}).\n"
                              f"Ни дома, ни через Tailscale. Проверь телефон: питание, Wi-Fi.\n"
                              f"(Пишет виджет на ПК — сам бот сейчас недоступен.)"):
                    st["alerted"] = True
                    st["last_alert"] = now
                    self._save()
            return st["down_since"]


def reload_cfg(self):
    """self — объект с полем cfg (Панель): перечитать config.json, если он изменился."""
    """Re-read config.json when it changed on disk or the key is missing: a copy started with an
    empty/unreadable config (2026-12-02 21:37) kept saying «нет ключа» forever, without Telegram alarms."""
    try:
        mtime = os.path.getmtime(CFG)
    except OSError:
        mtime = None
    if self.cfg.get("key") and mtime == getattr(self, "_cfg_mtime", mtime):
        self._cfg_mtime = mtime
        return
    new = load_cfg()
    if new.get("key"):
        if not self.cfg.get("key"):
            log.info("config reloaded, key found")
        pos = self.cfg.get("pos")
        self.cfg.clear()
        self.cfg.update(new)
        if pos and "pos" not in new:
            self.cfg["pos"] = pos
        self._cfg_mtime = mtime
    elif not getattr(self, "_nokey_logged", False):
        log.warning("no key in %s (exists: %s)", CFG, mtime is not None)
        self._nokey_logged = True


if __name__ == "__main__":
    c = load_cfg()
    a = sys.argv
    if "--set-key" in a:
        c["key"] = a[a.index("--set-key") + 1]
    elif "--set-telegram" in a:
        i = a.index("--set-telegram")
        c["tg_token"], c["tg_chat"] = a[i + 1], int(a[i + 2])
    elif "--set-urls" in a:
        c["urls"] = a[a.index("--set-urls") + 1:]
    else:
        print(__doc__)
        sys.exit(1)
    save_cfg(c)
    print("saved", CFG)
