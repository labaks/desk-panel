"""Звук этого компьютера, пока его экран показывает телевизор: глушит вывод, потом возвращает.

Захват звука (panel/screen.py) при этом идёт дальше: кнопка «без звука», если она есть у самого устройства,
действует после него. Что заглушили мы, записано в muted.json: если трансляцию убили на ходу, звук вернёт
Панель (panel/share.py) — сразу или при следующем запуске. То, что человек заглушил сам, не трогаем; если он
во время показа вернул звук, снова не глушим.
"""
import os
import threading
import time

import comtypes

from .audio import Audio, Volume
from .common import CFG_DIR, load_json, log, save_json

STATE = os.path.join(CFG_DIR, "muted.json")
RETRY_S = 30                         # устройство отключили, не вернув звук, — как часто пробовать снова


def ours():
    """Устройства, заглушённые нами."""
    return load_json(STATE).get("devices", [])


def _save(ids):
    if ids:
        save_json(STATE, {"devices": ids})
    elif os.path.exists(STATE):
        os.remove(STATE)


def _unmute(ids, en):
    """Вернуть звук; что не вышло (устройство отключили) — остаётся в списке до следующего раза."""
    left = []
    for i in ids:
        try:
            Volume(en.GetDevice(i)).mute(False)
            log.info("hush: sound is back")
        except (OSError, comtypes.COMError) as e:
            log.warning("hush: could not unmute: %s", e)
            left.append(i)
    return left


def restore():
    """Вернуть звук всему, что заглушили. Из любого потока."""
    try:
        if ours():
            _save(_unmute(ours(), Audio().en))
    except Exception:
        log.exception("hush: restore")


class Hush:
    def __init__(self):
        self.lock, self.closed = threading.Lock(), False
        self.given = set()               # здесь человек сам вернул звук во время этого показа
        self.later = {}                  # устройство -> когда снова попробовать вернуть ему звук

    def update(self, tv, en, dev, vol):
        """Вызывается всё время: tv — смотрит ли телевизор, dev и vol — устройство по умолчанию."""
        with self.lock:
            if self.closed:
                return
            ids = ours()
            if not tv:
                self.given.clear()
                if ids:
                    self.back(ids, ids, en)
                return
            old = [i for i in ids if i != dev]
            if old:                      # звук переключили на другое устройство
                self.back(old, ids, en)
            if dev in ids:
                if not vol.muted():
                    self.given.add(dev)
                    _save([i for i in ours() if i != dev])
                    log.info("hush: unmuted by hand, leaving it on")
            elif dev not in self.given and vol.can_mute and not vol.muted():
                _save(ours() + [dev])    # сначала запись, потом тишина: иначе сбой оставил бы без звука
                if dev in ours():
                    vol.mute(True)
                    log.info("hush: the TV has the sound, this computer is muted")

    def back(self, which, ids, en):
        now = [i for i in which if self.later.get(i, 0) < time.time()]
        if now:
            left = _unmute(now, en)
            self.later.update({i: time.time() + RETRY_S for i in left})
            _save([i for i in ids if i not in now or i in left])

    def close(self):
        with self.lock:
            self.closed = True
            restore()
