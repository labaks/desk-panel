"""Карточка «Claude»: лимиты 5 ч и недели (collector пакета claude-usage-widget)."""
import os
import time

CLAUDE_EVERY = 300


def claude_worker(put):
    """Те же данные, что у claude-usage-widget (его collector, токен CLI из ~/.claude);
    токен свежим держит задача «Claude Usage token keeper»."""
    try:
        from claude_usage.collector import fetch_rate_limits
    except Exception:
        put(("claude", {"error": "нет пакета claude-usage-widget"}))
        return
    while True:
        try:
            put(("claude", fetch_rate_limits(os.path.expanduser("~/.claude"))))
        except Exception as e:
            put(("claude", {"error": str(e)}))
        time.sleep(CLAUDE_EVERY)
