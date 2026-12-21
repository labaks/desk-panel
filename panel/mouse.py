"""Карточка «Мышь»: заряд 8BitDo Retro R8 через её 2.4G-адаптер (hidapi)."""
import threading
import time

from .common import log

class MouseReader(threading.Thread):
    """Служебный HID-интерфейс 2.4G-адаптера (2DC8:5206, usage page FF00). Раз в секунду шлём
    26 03 0A 01 … [41]=14 [63]=CC («программа на связи», так делает 8BitDo Ultimate Software) —
    без этого мышь молчит. Мышь сама присылает 0B 0B 01 <мВ lo> <мВ hi> <проценты> <на станции>
    при постановке/снятии со станции и при изменении процента. Запросом заряд не узнать."""

    def __init__(self, put):
        super().__init__(daemon=True)
        self.put = put

    def run(self):
        try:
            import hid
        except ImportError:
            self.put(("mouse", "nohid"))
            return
        while True:
            h = None
            try:
                path = next((d["path"] for d in hid.enumerate(0x2DC8, 0x5206) if d["usage_page"] == 0xFF00), None)
                if not path:
                    self.put(("mouse", None))
                    time.sleep(10)
                    continue
                h = hid.device()
                h.open_path(path)
                h.set_nonblocking(1)
                self.put(("mouse", "ok"))
                beat = 0
                while True:
                    if time.time() >= beat:
                        m = bytearray(64)
                        m[0], m[1], m[2], m[3], m[41], m[63] = 0x26, 0x03, 0x0A, 0x01, 0x14, 0xCC
                        if h.write(b"\x00" + bytes(m)) < 0:
                            raise OSError("adapter gone")
                        beat = time.time() + 1
                    r = h.read(64)
                    if r and len(r) >= 7 and r[0] == 0x0B and r[1] == 0x0B:
                        # пишем сырой отчёт: флаг станции однажды пришёл, когда мышь на станцию не ставили
                        log.info("mouse report: %s", bytes(r[:12]).hex(" "))
                        if r[2] == 0x01:
                            self.put(("mouse", {"pct": r[5], "charging": bool(r[6]), "mv": r[3] | (r[4] << 8)}))
                    elif not r:
                        time.sleep(0.1)
            except Exception as e:
                log.info("mouse reader: %s", e)
                self.put(("mouse", None))
                time.sleep(5)
            finally:
                if h:
                    try:
                        h.close()
                    except Exception:
                        pass
