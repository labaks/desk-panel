"""История буфера обмена (только текст). Обычные записи живут в памяти до перезапуска Панели,
закреплённые — в clips.json. То, что менеджеры паролей помечают как секретное, не запоминается."""
import ctypes
import os
from ctypes import wintypes as wt

from .common import CFG_DIR, load_json, log, save_json

FILE = os.path.join(CFG_DIR, "clips.json")
MAX_CLIPS = 50           # без закреплённых
MAX_CHARS = 200_000      # длиннее — не запоминать
CF_UNICODETEXT, GMEM_MOVEABLE = 13, 2

# свои экземпляры DLL: argtypes не пересекаются с ctypes.windll в других модулях
u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
u.OpenClipboard.argtypes = [wt.HWND]
u.GetClipboardData.argtypes, u.GetClipboardData.restype = [wt.UINT], wt.HANDLE
u.SetClipboardData.argtypes, u.SetClipboardData.restype = [wt.UINT, wt.HANDLE], wt.HANDLE
u.RegisterClipboardFormatW.argtypes = [wt.LPCWSTR]
u.IsClipboardFormatAvailable.argtypes = [wt.UINT]
u.GetClipboardSequenceNumber.restype = wt.DWORD
k.GlobalAlloc.argtypes, k.GlobalAlloc.restype = [wt.UINT, ctypes.c_size_t], wt.HANDLE
k.GlobalLock.argtypes, k.GlobalLock.restype = [wt.HANDLE], ctypes.c_void_p
k.GlobalUnlock.argtypes = k.GlobalFree.argtypes = [wt.HANDLE]
k.GlobalSize.argtypes, k.GlobalSize.restype = [wt.HANDLE], ctypes.c_size_t

F_EXCLUDE = u.RegisterClipboardFormatW("ExcludeClipboardContentFromMonitorProcessing")
F_IGNORE = u.RegisterClipboardFormatW("Clipboard Viewer Ignore")
F_HISTORY = u.RegisterClipboardFormatW("CanIncludeInClipboardHistory")


def _bytes(fmt):
    h = u.GetClipboardData(fmt)
    p = k.GlobalLock(h) if h else None
    if not p:
        return None
    try:
        return ctypes.string_at(p, min(k.GlobalSize(h), MAX_CHARS * 2 + 4))
    finally:
        k.GlobalUnlock(h)


def read():
    """(прочитано ли, текст | None). Не прочитано — буфер занят другой программой, повторить."""
    if not u.OpenClipboard(None):
        return False, None
    try:
        if u.IsClipboardFormatAvailable(F_EXCLUDE) or u.IsClipboardFormatAvailable(F_IGNORE):
            return True, None
        if u.IsClipboardFormatAvailable(F_HISTORY) and not any((_bytes(F_HISTORY) or b"\0")[:4]):
            return True, None
        if not u.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return True, None
        raw = _bytes(CF_UNICODETEXT)
        if raw is None:
            return True, None
        s = raw[:len(raw) // 2 * 2].decode("utf-16-le", "replace").split("\0", 1)[0]
        return True, s if len(s) <= MAX_CHARS else None
    finally:
        u.CloseClipboard()


def write(text):
    data = (text + "\0").encode("utf-16-le", "surrogatepass")
    if not u.OpenClipboard(None):
        return False
    try:
        h = k.GlobalAlloc(GMEM_MOVEABLE, len(data))
        p = k.GlobalLock(h) if h else None
        if not p:
            return False
        ctypes.memmove(p, data, len(data))
        k.GlobalUnlock(h)
        u.EmptyClipboard()
        if not u.SetClipboardData(CF_UNICODETEXT, h):
            k.GlobalFree(h)
            return False
        return True
    finally:
        u.CloseClipboard()


class Clips:
    """items — новые сверху: {"text", "pin"}."""

    def __init__(self, path=FILE):
        self.path = path
        self.items = [{"text": t, "pin": True} for t in load_json(path).get("pinned", [])]
        self.seq = None

    def poll(self):
        """Вызывать раз в полсекунды; True — список изменился."""
        n = u.GetClipboardSequenceNumber()
        if n == self.seq:
            return False
        ok, text = read()
        if not ok:
            return False
        self.seq = n
        return self.add(text) if text and text.strip() else False

    def add(self, text):
        # Windows отдаёт \r\n; для сравнения одинаковых записей и показа — \n
        text = text.replace("\r\n", "\n")
        if self.items and self.items[0]["text"] == text:
            return False
        old = next((c for c in self.items if c["text"] == text), None)
        if old:
            self.items.remove(old)
        self.items.insert(0, old or {"text": text, "pin": False})
        for c in [c for c in self.items if not c["pin"]][MAX_CLIPS:]:
            self.items.remove(c)
        return True

    def view(self):
        """Закреплённые сверху, потом остальные."""
        return [c for c in self.items if c["pin"]] + [c for c in self.items if not c["pin"]]

    def copy(self, c):
        ok = write(c["text"].replace("\n", "\r\n"))
        if not ok:
            log.warning("clipboard busy, not copied")
        return ok

    def pin(self, c):
        c["pin"] = not c["pin"]
        self.save()

    def remove(self, c):
        self.items.remove(c)
        if c["pin"]:
            self.save()

    def clear(self):
        self.items = [c for c in self.items if c["pin"]]

    def save(self):
        save_json(self.path, {"pinned": [c["text"] for c in self.items if c["pin"]]})
