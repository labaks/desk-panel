"""Общие элементы окна: скруглённые карточка, рамка, кнопка и переключатель, подсказка."""
import ctypes
import math
import tkinter as tk
from tkinter import font as tkfont

from .common import BG, BTN_HOVER, CARD, CARD_PAD, CARD_R, FG, MUTED

TIP_BG, TIP_LINE = "#2b2f34", "#41464d"


class Card(tk.Canvas):
    """Скруглённая карточка: холст с фоном-многоугольником и рамкой body внутри.
    Ширина тянется за родителем (pack fill="x"), высота — по содержимому (или фиксированная)."""

    def __init__(self, parent, height=None):
        super().__init__(parent, bg=BG, highlightthickness=0, width=10, height=height or 10)
        self.fixed_h = height
        self.body = tk.Frame(self, bg=CARD)
        px, py = CARD_PAD
        self.win = self.create_window(px, py, window=self.body, anchor="nw")
        self.bind("<Configure>", lambda e: self.redraw())
        self.body.bind("<Configure>", lambda e: self.fit())
        self._last = None

    def fit(self):
        px, py = CARD_PAD
        bw, bh = self.body.winfo_reqwidth(), self.body.winfo_reqheight()
        want = (bw + 2 * px, self.fixed_h or bh + 2 * py)
        if want != self._last:
            self._last = want
            self.config(width=want[0], height=want[1])
        self.redraw()

    def redraw(self):
        px, py = CARD_PAD
        w, h = self.winfo_width(), self.winfo_height()
        if w < 10 or h < 10:
            return
        if self.fixed_h:  # фиксированная высота — содержимое по центру
            self.coords(self.win, px, max((h - self.body.winfo_reqheight()) // 2, 0))
        self.itemconfig(self.win, width=w - 2 * px)
        if (w, h) == getattr(self, "_drawn", None):
            return
        self._drawn = (w, h)
        self.delete("bg")
        self.create_polygon(rr_points(0, 0, w - 1, h - 1, CARD_R, CARD_R, CARD_R, CARD_R),
                            fill=CARD, outline="", tags="bg")
        self.tag_lower("bg")


class Box(tk.Frame):
    """Скруглённая рамка для строк списка и полей ввода: обычная рамка (размер — по содержимому),
    под которой лежит холст с фоном."""

    def __init__(self, parent, pad=(8, 4), line=""):
        super().__init__(parent, bg=CARD, padx=pad[0], pady=pad[1])
        self.line = line
        self.cv = tk.Canvas(self, bg=parent.cget("bg"), highlightthickness=0, width=1, height=1)
        self.cv.place(x=0, y=0, relwidth=1, relheight=1, bordermode="ignore")
        self.cv.bind("<Configure>", lambda e: self.draw(e.width, e.height))

    def draw(self, w, h):
        self.cv.delete("all")
        r = min(CARD_R, h // 2)
        self.cv.create_polygon(rr_points(0, 0, w - 1, h - 1, r, r, r, r), fill=CARD, outline=self.line, tags="bg")

    def outline(self, color):
        self.line = color
        self.cv.itemconfig("bg", outline=color)


class Pill(tk.Canvas):
    """Скруглённая кнопка: подпись и, если задан, значок над ней. Размер — по тексту, тянется за родителем."""

    def __init__(self, parent, text, font, bg=CARD, fg=FG, hover=BTN_HOVER, padx=8, pady=3, icon=""):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, width=1, height=1, cursor="hand2")
        self.look, self.pad, self.hot = {"text": text, "icon": icon, "bg": bg, "fg": fg, "hover": hover}, (padx, pady), False
        self.create_text(0, 0, text=icon, font=("Segoe UI", 15), tags="icon")
        self.create_text(0, 0, text=text, font=font, anchor="n", tags="text")
        f = tkfont.Font(font=font)
        self.ascent, self.cap = f.metrics("ascent"), round(f.actual("size") * self.winfo_fpixels("1p") * 0.7)  # высота заглавных
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self.over(True))
        self.bind("<Leave>", lambda e: self.over(False))
        self.measure()

    def put(self, **look):
        """Сменить подпись, значок или цвета."""
        if any(self.look[k] != v for k, v in look.items()):
            self.look.update(look)
            self.measure()

    def over(self, on):
        self.hot = on
        self.draw()

    def height_of(self, tag):
        if not self.look[tag]:
            return 0
        x1, y1, x2, y2 = self.bbox(tag)
        return y2 - y1

    def measure(self):
        for tag in ("icon", "text"):
            self.itemconfig(tag, text=self.look[tag], fill=self.look["fg"])
        self.hi, self.ht = self.height_of("icon"), self.height_of("text")
        w = max(self.bbox(t)[2] - self.bbox(t)[0] for t in ("icon", "text") if self.look[t])
        self.config(width=w + 2 * self.pad[0], height=self.hi + self.ht + 2 * self.pad[1])
        self.draw()

    def draw(self):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:           # ещё не показана — нарисуется по <Configure>
            return
        self.delete("bg")
        r = min(CARD_R, h // 2, w // 2)
        self.create_polygon(rr_points(0, 0, w - 1, h - 1, r, r, r, r), fill=self.look["hover" if self.hot else "bg"],
                            outline="", tags="bg")
        self.tag_lower("bg")
        top = (h - self.hi - self.ht) / 2
        self.coords("icon", w / 2, top + self.hi / 2)
        # одна подпись — по центру заглавных букв: по высоте строки она выглядит съехавшей вниз
        self.coords("text", w / 2, round(top + self.hi) if self.hi else (h - self.cap) // 2 + self.cap - self.ascent)


class Segments(tk.Canvas):
    """Переключатель: варианты (значение, подпись, цвет выбранного) встык в одной скруглённой рамке."""

    fill = BG                    # фон невыбранных

    def __init__(self, parent, options, now, font, height=26):
        super().__init__(parent, bg=parent.cget("bg"), highlightthickness=0, width=1, height=height, cursor="hand2")
        self.options, self.now, self.font, self.hot = options, now, font, None
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Motion>", lambda e: self.over(self.at(e.x)))
        self.bind("<Leave>", lambda e: self.over(None))

    def at(self, x):
        """Значение варианта под точкой x."""
        n = len(self.options)
        return self.options[max(0, min(int(x * n / max(self.winfo_width(), 1)), n - 1))][0]

    def over(self, value):
        if value != self.hot:
            self.hot = value
            self.draw()

    def draw(self):
        w, h, n = self.winfo_width(), self.winfo_height(), len(self.options)
        if w < 4:
            return
        self.delete("all")
        r = min(CARD_R, h // 2)
        self.create_polygon(rr_points(0, 0, w - 1, h - 1, r, r, r, r), fill=self.fill, outline="")
        for i, (value, text, color) in enumerate(self.options):
            x1, x2 = round(i * w / n), round((i + 1) * w / n) - 1
            on = value == self.now
            if on or value == self.hot:
                left, right = r if i == 0 else 0, r if i == n - 1 else 0
                self.create_polygon(rr_points(x1, 0, x2, h - 1, left, right, right, left), fill=color if on else BTN_HOVER,
                                    outline="")
            if i:
                self.create_line(x1, 0, x1, h, fill=TIP_LINE)
            self.label((x1 + x2) / 2, h / 2, text, "#ffffff" if on else MUTED)

    def label(self, x, y, text, color):
        self.create_text(x, y, text=text, font=self.font, fill=color)


class Tip:
    """Всплывающая подсказка (для кнопок звука на холсте)."""

    def __init__(self, root):
        self.root, self.win, self.job = root, None, None

    def schedule(self, text, widget, span=None):
        """span — (верх, низ) нужной строки внутри widget, если он высокий."""
        self.hide()
        self.job = self.root.after(450, lambda: self.show(text, widget, span))

    def show(self, text, widget, span=None):
        """Текст подсказки: блоки через пустую строку, между ними — тонкая линия. Первая строка —
        заголовок (жирный), если в подсказке больше одной строки. Блок, начатый с «~», — мелкий серый."""
        self.job = None
        top_y, bottom_y = (widget.winfo_rooty() + dy for dy in span or (0, widget.winfo_height()))
        x, y = self.root.winfo_pointerx() + 12, bottom_y + 6
        self.win = t = tk.Toplevel(self.root)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.geometry(f"+{x}+{y}")
        box = tk.Frame(t, bg=TIP_BG, highlightthickness=1, highlightbackground=TIP_LINE, padx=10, pady=7)
        box.pack()
        blocks = [b.strip("\n") for b in text.split("\n\n") if b.strip()]
        if len(blocks) == 1 and "\n" not in blocks[0]:  # одна строка — просто текст
            tk.Label(box, text=blocks[0], bg=TIP_BG, fg=FG, font=("Segoe UI", 10)).pack(anchor="w")
        else:
            head, _, rest = blocks[0].partition("\n")
            tk.Label(box, text=head, bg=TIP_BG, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w")
            blocks[0] = rest  # остаток первого блока идёт сразу под заголовком, без линии
            for i, b in enumerate(blocks):
                if not b:
                    continue
                if i:
                    tk.Frame(box, bg=TIP_LINE, height=1).pack(fill="x", pady=(6, 4))
                muted = b.startswith("~")
                tk.Label(box, text=b.lstrip("~").strip(), bg=TIP_BG, fg=MUTED if muted else FG, justify="left",
                         font=("Segoe UI", 9 if muted else 10)).pack(anchor="w", pady=(2, 0) if not i else 0)
        t.update_idletasks()  # не вылезать за край монитора: вправо — сдвинуть, вниз — показать над элементом
        tw, th = t.winfo_reqwidth(), t.winfo_reqheight()
        left, top, right, bottom = work_area(x, y)
        nx = max(min(x, right - 4 - tw), left)
        ny = y if y + th <= bottom - 4 else max(top_y - th - 6, top)
        if (nx, ny) != (x, y):
            t.geometry(f"+{nx}+{ny}")

    def hide(self):
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None
        if self.win:
            self.win.destroy()
            self.win = None


def work_area(x, y):
    """Рабочая область (без панели задач) монитора, на котором точка x, y."""
    from ctypes import wintypes as wt

    class MI(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("mon", wt.RECT), ("work", wt.RECT), ("flags", wt.DWORD)]
    u = ctypes.windll.user32
    u.MonitorFromPoint.restype = ctypes.c_void_p
    u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    mi = MI()
    mi.cb = ctypes.sizeof(MI)
    if not u.GetMonitorInfoW(u.MonitorFromPoint(wt.POINT(x, y), 2), ctypes.byref(mi)):
        return 0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1)
    w = mi.work
    return w.left, w.top, w.right, w.bottom


def rr_points(x1, y1, x2, y2, rtl, rtr, rbr, rbl, steps=8):
    """Точки многоугольника-прямоугольника со своим радиусом у каждого угла (0 — прямой угол)."""
    pts = []

    def arc(cx, cy, r, a0):
        if r <= 0:
            pts.extend((cx, cy))
            return
        for k in range(steps + 1):
            a = math.radians(a0 + 90 * k / steps)
            pts.extend((cx + r * math.cos(a), cy + r * math.sin(a)))

    arc(x1 + rtl, y1 + rtl, rtl, 180) if rtl else pts.extend((x1, y1))
    arc(x2 - rtr, y1 + rtr, rtr, 270) if rtr else pts.extend((x2, y1))
    arc(x2 - rbr, y2 - rbr, rbr, 0) if rbr else pts.extend((x2, y2))
    arc(x1 + rbl, y2 - rbl, rbl, 90) if rbl else pts.extend((x1, y2))
    return pts
