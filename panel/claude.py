"""Карточка «Claude»: лимиты 5 ч и недели (collector пакета claude-usage-widget).

У адреса лимитов маленький запас запросов, общий с самим Claude Code: 2–3 ответа подряд, потом отказ (429 без срока)
на несколько минут. Поэтому спрашиваем раз в 10 минут, а при отказе показываем последние известные числа.
Они лежат в claude.json — перезапуск Панели лишнего запроса не делает.
"""
import os
import time

from .common import CFG_DIR, load_json, log, save_json

EVERY = 600                      # между запросами, с
STALE = 30 * 60                  # числа старше — тусклые
KEYS = ("session_utilization", "session_reset", "weekly_utilization", "weekly_reset")
STATE = os.path.join(CFG_DIR, "claude.json")


def quiet(err):
    """Отказ по частоте и обрыв сети проходят сами: пока есть последние числа, о них не пишем."""
    return any(w in err for w in ("ate limit", "request failed", "usage error 5"))


def current(last, now=None):
    """Последние числа на сейчас: окно, которое успело сброситься, — ноль без времени сброса."""
    now = now or time.time()
    out = dict(last)
    for w in ("session", "weekly"):
        if out.get(w + "_reset") and out[w + "_reset"] <= now:
            out[w + "_utilization"], out[w + "_reset"] = 0, 0
    return out


def wait(last, now):
    """Сколько ждать до следующего запроса; сброс 5-часового окна — повод спросить сразу после него."""
    reset = last.get("session_reset") or 0
    return min(EVERY, max(reset + 20 - now, 60)) if reset > now else EVERY


def step(fetch, last, now=None):
    """Один запрос -> (что показать, последние числа). «error» — только если ответа не было."""
    try:
        r = fetch()
    except Exception as e:
        r = {"error": str(e) or type(e).__name__}
    now = now or time.time()
    err = str(r.get("error") or "")
    if not err or "session_utilization" in r:
        last, err = {**{k: r.get(k) or 0 for k in KEYS}, "ts": now}, ""
    shown = {**(current(last, now) if last else {}), "next": now + wait(last, now)}
    if err:
        shown["error"] = err
    return shown, last


def claude_worker(put):
    """Те же данные, что у claude-usage-widget (его collector, токен CLI из ~/.claude);
    токен свежим держит задача «Claude Usage token keeper»."""
    try:
        from claude_usage.collector import fetch_rate_limits
    except Exception:
        put(("claude", {"error": "нет пакета claude-usage-widget"}))
        return
    last = load_json(STATE)
    if not all(k in last for k in KEYS + ("ts",)):
        last = {}
    left = last["ts"] + wait(last, last["ts"]) - time.time() if last else 0
    if 0 < left <= EVERY:
        put(("claude", {**current(last), "next": time.time() + left}))
        time.sleep(left)
    failed = ""
    while True:
        r, last = step(lambda: fetch_rate_limits(os.path.expanduser("~/.claude")), last)
        if "error" not in r:
            save_json(STATE, last)
        if r.get("error", "") != failed:
            failed = r.get("error", "")
            log.info("claude limits: %s", failed or "answered again")
        put(("claude", r))
        time.sleep(max(r["next"] - time.time(), 60))
