"""Общее для всех частей Панели: папка настроек, лог, цвета, panel.json."""
import json
import logging
import logging.handlers
import os
import sys
import threading

# Не в %LOCALAPPDATA%: процессы из Claude desktop (MSIX) видят подменённую копию AppData, и настройки,
# записанные оттуда, не доходили до Панели из автозагрузки. Имя папки осталось от виджета Домбота.
CFG_DIR = os.path.join(os.path.expanduser("~"), "dombot-widget")
PANEL_CFG = os.path.join(CFG_DIR, "panel.json")
LOG = os.path.join(CFG_DIR, "widget.log")
log = logging.getLogger("widget")

BG, FG, MUTED, OK, BAD, WARN = "#1e2125", "#e8e6e3", "#9aa0a6", "#4ade80", "#f87171", "#fbbf24"
BTN_HOVER, BTN_ACTIVE = "#33383e", "#e8e6e3"
ACCENT, ACCENT_HOVER = "#c2560f", "#d9661a"  # главная кнопка пульта
ICON_FONT = ("Segoe MDL2 Assets", 13)
CLICK_PX = 8                     # сдвиг мыши меньше этого — клик, больше — перетаскивание
RADIUS = 14                      # углы панели
GAP = 6                          # промежуток между карточками
AUDIO_H, AUDIO_R = 34, 10         # строка звука/мыши/геймпада: высота, скругление рамки
CARD, CARD_R, CARD_PAD = "#282c31", 10, (11, 8)  # карточки: фон, скругление, поля (x, y)
AUDIO_BG, AUDIO_LINE = CARD, "#41464d"
BAR_H, BAR_TRACK = 8, "#363b41"  # полосы Claude


def setup_log(tag):
    os.makedirs(CFG_DIR, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(LOG, maxBytes=200_000, backupCount=1, encoding="utf-8")
    h.setFormatter(logging.Formatter(f"%(asctime)s [{tag} %(process)d] %(levelname)s %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    sys.excepthook = lambda *a: log.critical("uncaught", exc_info=a)
    threading.excepthook = lambda a: log.error("thread %s", a.thread,
                                               exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def load_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_json(path, data):
    try:
        os.makedirs(CFG_DIR, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    except OSError:
        log.exception("save %s", path)


def load_panel():
    return load_json(PANEL_CFG)


def save_panel(cfg):
    save_json(PANEL_CFG, cfg)


def level_color(pct):
    """Цвет загрузки (Claude): зелёный, жёлтый с 70 %, красный с 90 %."""
    return BAD if pct >= 90 else WARN if pct >= 70 else OK


def charge_color(pct):
    """Цвет заряда (мышь, геймпад): красный до 15 %, жёлтый до 30 %."""
    return BAD if pct <= 15 else WARN if pct <= 30 else OK
