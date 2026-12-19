"""Общие элементы окна: скруглённая карточка, подсказка, скруглённый прямоугольник."""
import math
import tkinter as tk

from .common import BG, CARD, CARD_PAD, CARD_R, FG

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


class Tip:
    """Всплывающая подсказка (для кнопок звука на холсте)."""

    def __init__(self, root):
        self.root, self.win, self.job = root, None, None

    def schedule(self, text, widget):
        self.hide()
        self.job = self.root.after(450, lambda: self.show(text, widget))

    def show(self, text, widget):
        self.job = None
        x, y = self.root.winfo_pointerx() + 12, widget.winfo_rooty() + widget.winfo_height() + 6
        self.win = t = tk.Toplevel(self.root)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.geometry(f"+{x}+{y}")
        tk.Label(t, text=text, bg="#2b2f34", fg=FG, font=("Segoe UI", 9), padx=6, pady=2).pack()

    def hide(self):
        if self.job:
            self.root.after_cancel(self.job)
            self.job = None
        if self.win:
            self.win.destroy()
            self.win = None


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
