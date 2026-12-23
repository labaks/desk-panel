"""Страницы Панели (таймеры, будильники, буфер обмена, погода, передача), окно сигнала и уведомление о присланном.
Страница занимает всё окно Панели; выезд сбоку и возврат — Panel.open_page / close_page."""
import datetime
import os
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog
from tkinter import font as tkfont

from . import clipboard, clock, hush, share, weather
from .common import ACCENT, ACCENT_HOVER, BAD, BAR_TRACK, BG, BTN_ACTIVE, BTN_HOVER, CARD, CARD_R, CLICK_PX, FG, MUTED, OK
from .ui import TIP_LINE, Box, Pill, Segments, rr_points, work_area

F, FB, FS, FBIG = ("Segoe UI", 10), ("Segoe UI", 10, "bold"), ("Segoe UI", 9), ("Segoe UI", 14, "bold")
STOP = "#b3261e"                 # «Закончить трансляцию»
HOVER = {ACCENT: ACCENT_HOVER, STOP: "#c9352c", BTN_ACTIVE: "#ffffff"}   # у остальных кнопок — BTN_HOVER


def on_click(w, cmd):
    """Клик без сдвига. Сдвиг мышью пропускаем дальше: окно Панели таскается за любое место."""
    def press(e):
        w._at = (e.x_root, e.y_root)

    def release(e):
        x, y = getattr(w, "_at", (-99, -99))
        if abs(e.x_root - x) < CLICK_PX and abs(e.y_root - y) < CLICK_PX:
            cmd()
            return "break"
    w.bind("<ButtonPress-1>", press)
    w.bind("<ButtonRelease-1>", release)


def button(parent, text, cmd, bg=CARD, fg=FG, font=F, padx=8, pady=3):
    b = Pill(parent, text, font, bg, fg, HOVER.get(bg, BTN_HOVER), padx, pady)
    on_click(b, cmd)
    return b


def entry(parent, width, on_enter, on_esc):
    """Поле ввода в скруглённой рамке; размещать e.box."""
    box = Box(parent, pad=(7, 4), line=TIP_LINE)
    e = tk.Entry(box, width=width, bg=CARD, fg=FG, insertbackground=FG, relief="flat", bd=0, font=F, highlightthickness=0)
    e.box = box
    e.pack(fill="x", expand=True)
    e.bind("<FocusIn>", lambda ev: box.outline(MUTED))
    e.bind("<FocusOut>", lambda ev: box.outline(TIP_LINE))
    e.bind("<Return>", lambda ev: on_enter())
    e.bind("<Escape>", lambda ev: on_esc())
    e.bindtags((str(e), "Entry", "all"))  # без привязок окна: выделение текста мышью не должно его таскать
    return e


class Page:
    """Страница: «Назад» и заголовок, поля ввода (build), ниже — прокручиваемый список (fill)."""
    title = ""
    width = None                 # ширина списка, известна после первого показа

    def __init__(self, panel):
        self.panel = panel
        self.frame = f = tk.Frame(panel.root, bg=BG, padx=8, pady=8)
        self.head = tk.Frame(f, bg=BG)
        self.head.pack(fill="x", pady=(0, 6))
        button(self.head, "‹  Назад", panel.close_page).pack(side="left")
        tk.Label(self.head, text=self.title, bg=BG, fg=FG, font=FB).pack(side="left", padx=8, pady=(0, 2))  # вровень с «Назад»
        self.cv = None
        self.build()
        if not self.cv:
            self.list_in(f)

    def list_in(self, parent):
        """Прокручиваемый список под полями ввода."""
        self.cv = tk.Canvas(parent, bg=BG, highlightthickness=0, width=10, height=10)
        self.cv.pack(fill="both", expand=True)
        self.body = tk.Frame(self.cv, bg=BG)
        self.win = self.cv.create_window(0, 0, window=self.body, anchor="nw")
        self.cv.bind("<Configure>", lambda e: self.resize())
        self.body.bind("<Configure>", lambda e: self.resize())

    def build(self):
        pass

    def focus(self):
        """Куда поставить курсор, когда страница выехала."""

    def fill(self):
        pass

    def resize(self):
        w, h = self.cv.winfo_width(), self.body.winfo_reqheight()
        self.cv.itemconfig(self.win, width=w)
        self.cv.config(scrollregion=(0, 0, w, max(h, self.cv.winfo_height())))
        if w > 10 and w != self.width:  # длина строк зависит от ширины
            self.width = w
            self.refresh()

    def refresh(self):
        pos = self.cv.yview()[0]
        for c in self.body.winfo_children():
            c.destroy()
        self.fill()
        self.body.update_idletasks()
        self.resize()
        self.cv.yview_moveto(pos)

    def tick(self):
        """Дважды в секунду, пока страница открыта."""

    def wheel(self, e):
        if self.body.winfo_reqheight() > self.cv.winfo_height():
            self.cv.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def empty(self, text):
        tk.Label(self.body, text=text, bg=BG, fg=MUTED, font=FS, justify="left", wraplength=250).pack(anchor="w", pady=4)


def cut(text, font, px):
    """Обрезать строку до px пикселей с «…»."""
    f = tkfont.Font(font=font)
    text = text[:200]
    if f.measure(text) <= px:
        return text
    while text and f.measure(text + "…") > px:
        text = text[:-1]
    return text + "…"


class TimerPage(Page):
    title = "⏱  Таймеры"
    HINT = "минуты, «1ч 20м» или «90с»  ·  название"
    PRESETS = ((5, "5 м"), (10, "10"), (15, "15"), (30, "30"), (60, "1 ч"))

    def build(self):
        row = tk.Frame(self.frame, bg=BG)
        row.pack(fill="x")
        for m, name in self.PRESETS:
            button(row, name, lambda m=m: self.start(m * 60)).pack(side="left", padx=(0, 4), fill="x", expand=True)
        row = tk.Frame(self.frame, bg=BG)
        row.pack(fill="x", pady=(6, 0))
        self.e_time = entry(row, 8, self.add, self.panel.close_page)
        self.e_time.box.pack(side="left")
        self.e_label = entry(row, 5, self.add, self.panel.close_page)
        self.e_label.box.pack(side="left", padx=4, fill="x", expand=True)
        button(row, "Пуск", self.add, bg=BTN_ACTIVE, fg=BG).pack(side="right", fill="y")
        self.hint = tk.Label(self.frame, text=self.HINT, bg=BG, fg=MUTED, font=FS)
        self.hint.pack(anchor="w", pady=(2, 4))

    def focus(self):
        self.e_time.focus_set()

    def add(self):
        s = clock.parse_duration(self.e_time.get())
        if s is None:
            self.hint.config(text="Не понимаю время: 10, 1ч 20м, 90с", fg=BAD)
        else:
            self.start(s)

    def start(self, s):
        self.panel.clocks.add_timer(s, self.e_label.get().strip())
        self.e_time.delete(0, "end")
        self.e_label.delete(0, "end")
        self.hint.config(text=self.HINT, fg=MUTED)
        self.panel.draw_tools()
        self.refresh()

    def fill(self):
        self.lefts = []
        c = self.panel.clocks
        if not c.timers:
            self.empty("Таймеров нет")
        for t in sorted(c.timers, key=c.left):
            row = Box(self.body)
            row.pack(fill="x", pady=(0, 4))
            lab = tk.Label(row, text="", bg=CARD, font=FBIG)
            lab.pack(side="left")
            button(row, "✕", lambda t=t: self.act(c.remove, t), fg=MUTED, padx=5).pack(side="right")
            button(row, "▶" if "left" in t else "⏸", lambda t=t: self.act(c.pause_timer, t), padx=5).pack(side="right")
            tk.Label(row, text=t["label"] or f"из {clock.fmt_left(t['total'])}", bg=CARD, fg=MUTED, font=FS,
                     wraplength=90, justify="left").pack(side="left", padx=8)
            self.lefts.append((t, lab))
        self.tick()

    def tick(self):
        for t, lab in self.lefts:
            lab.config(text=clock.fmt_left(self.panel.clocks.left(t)), fg=MUTED if "left" in t else FG)

    def act(self, fn, t):
        fn(t)
        self.panel.draw_tools()
        self.refresh()


class AlarmPage(Page):
    title = "⏰  Будильники"

    def build(self):
        self.days = set()
        row = tk.Frame(self.frame, bg=BG)
        row.pack(fill="x")
        self.e_time = entry(row, 6, self.add, self.panel.close_page)
        self.e_time.box.pack(side="left")
        self.e_label = entry(row, 5, self.add, self.panel.close_page)
        self.e_label.box.pack(side="left", padx=4, fill="x", expand=True)
        button(row, "Добавить", self.add, bg=BTN_ACTIVE, fg=BG).pack(side="right", fill="y")
        self.hint = tk.Label(self.frame, text="", bg=BG, fg=MUTED, font=FS)
        self.hint.pack(anchor="w", pady=(2, 4))
        row = tk.Frame(self.frame, bg=BG)
        row.pack(fill="x", pady=(0, 4))
        self.chips = []
        for i, d in enumerate(clock.DAYS):
            b = button(row, d, lambda i=i: self.toggle_day(i), fg=MUTED, font=FS, padx=4)
            b.pack(side="left", padx=(0, 3), fill="x", expand=True)
            self.chips.append(b)
        self.show_hint()

    def focus(self):
        self.e_time.focus_set()

    def show_hint(self):
        self.hint.config(text=f"7:30  ·  название  ·  {clock.fmt_days(self.days)}", fg=MUTED)

    def toggle_day(self, i):
        self.days ^= {i}
        on = i in self.days
        self.chips[i].put(bg=BTN_ACTIVE if on else CARD, fg=BG if on else MUTED, hover=HOVER[BTN_ACTIVE] if on else BTN_HOVER)
        self.show_hint()

    def add(self):
        t = clock.parse_time(self.e_time.get())
        if t is None:
            self.hint.config(text="Не понимаю время: 7:30, 0730 или 7", fg=BAD)
            return
        self.panel.clocks.add_alarm(t, self.days, self.e_label.get().strip())
        self.e_time.delete(0, "end")
        self.e_label.delete(0, "end")
        for i in list(self.days):
            self.toggle_day(i)
        self.panel.draw_tools()
        self.refresh()

    def fill(self):
        c = self.panel.clocks
        if not c.alarms:
            self.empty("Будильников нет")
        for a in c.alarms:
            row = Box(self.body)
            row.pack(fill="x", pady=(0, 4))
            tk.Label(row, text=a["time"], bg=CARD, fg=FG if a["on"] else MUTED, font=FBIG).pack(side="left")
            button(row, "✕", lambda a=a: self.act(c.remove, a), fg=MUTED, padx=5).pack(side="right")
            button(row, "вкл" if a["on"] else "выкл", lambda a=a: self.act(c.toggle_alarm, a),
                   fg=OK if a["on"] else MUTED, padx=5).pack(side="right")
            sub = clock.fmt_days(a["days"])
            if a["on"] and not a["days"]:
                d = datetime.date.fromtimestamp(a["next"])
                sub = "сегодня" if d == datetime.date.today() else "завтра"
            tk.Label(row, text=(a["label"] + "\n" if a["label"] else "") + sub, bg=CARD, fg=MUTED, font=FS,
                     wraplength=90, justify="left").pack(side="left", padx=8)

    def act(self, fn, a):
        fn(a)
        self.panel.draw_tools()
        self.refresh()


class ClipPage(Page):
    title = "📋  Буфер"

    def build(self):
        button(self.head, "Очистить", self.clear, bg=BG, fg=MUTED, font=FS, padx=2).pack(side="right")
        self.copied, self.job = None, None

    def clear(self):
        self.panel.clips.clear()
        self.refresh()

    def fill(self):
        items = self.panel.clips.view()
        if not items:
            self.empty("Пока пусто. Скопируй любой текст —\nон появится здесь.")
        for c in items:
            self.row(self.body, c)

    def row(self, parent, c):
        row = Box(parent)
        row.pack(fill="x", pady=(0, 4))
        room = (self.width or 255) - 76
        side = tk.Frame(row, bg=CARD)
        side.pack(side="right", anchor="n")
        button(side, "✕", lambda: self.act(self.panel.clips.remove, c), fg=MUTED, padx=3, pady=0).pack(side="right")
        button(side, "📌", lambda: self.act(self.panel.clips.pin, c), fg=OK if c["pin"] else MUTED,
               padx=3, pady=0).pack(side="right")
        lines = [ln.strip() for ln in c["text"][:2000].split("\n") if ln.strip()]
        n = c["text"].strip().count("\n") + 1
        show = "\n".join(cut(ln, F, room) for ln in lines[:3])
        txt = tk.Frame(row, bg=CARD, cursor="hand2")
        txt.pack(side="left", fill="both", expand=True)
        labs = [tk.Label(txt, text=show, bg=CARD, fg=FG, font=F, justify="left", anchor="w", cursor="hand2")]
        if n > 3:
            labs.append(tk.Label(txt, text=f"всего строк: {n}", bg=CARD, fg=MUTED, font=FS, cursor="hand2"))
        if c is self.copied:
            labs.append(tk.Label(txt, text="✓ скопировано", bg=CARD, fg=OK, font=FS, cursor="hand2"))
        for w in labs:
            w.pack(anchor="w")
        for w in labs + [txt]:
            on_click(w, lambda: self.copy(c))

    def copy(self, c):
        if self.panel.clips.copy(c):
            self.copied = c
            self.refresh()
            if self.job:
                self.panel.root.after_cancel(self.job)
            self.job = self.panel.root.after(1500, self.uncopied)

    def uncopied(self):
        self.copied = self.job = None
        if self.panel.page is self:  # страницу могли уже закрыть
            self.refresh()

    def act(self, fn, c):
        if c in self.panel.clips.items:
            fn(c)
        self.refresh()


class WeatherPage(Page):
    """Погода: сверху ряд мини-карточек на сутки (колесо или клик — дальше), ниже — дни."""
    title = "🌤  Погода"
    CELL, GAP, HOUR_H, LINE_H = 38, 4, 68, 3     # мини-карточка часа: мин. ширина, промежуток, высота; полоска прокрутки
    RAIN, RAIN_MIN = "#7ab8ff", 10               # осадки от 10 % — подписью

    def build(self):
        self.city = tk.Label(self.head, bg=BG, fg=MUTED, font=FS)
        self.city.pack(side="right")
        self.hours = tk.Canvas(self.frame, bg=BG, highlightthickness=0, width=10, height=self.HOUR_H, cursor="hand2")
        self.hours.pack(fill="x")
        self.line = tk.Canvas(self.frame, bg=BG, highlightthickness=0, width=10, height=self.LINE_H)
        self.line.pack(fill="x", pady=(4, 6))
        self.cv = tk.Canvas(self.frame, bg=BG, highlightthickness=0, width=10, height=10)
        self.cv.pack(fill="both", expand=True)
        self.at, self.fit, self.step_w, self.job = 0, 1, 1, None    # первый видимый час, сколько видно, шаг в пикселях
        self.cells, self.days, self.hot = [], [], None
        self.hours.bind("<Configure>", lambda e: self.draw_hours())
        self.line.bind("<Configure>", lambda e: self.show_at(self.at * self.step_w))
        self.cv.bind("<Configure>", lambda e: self.draw_days())
        self.hours.bind("<Motion>", lambda e: self.over(self.hours, int(self.hours.canvasx(e.x) // self.step_w)))
        self.cv.bind("<Motion>", lambda e: self.over(self.cv, int(e.y * len(self.days) // max(self.cv.winfo_height(), 1))))
        for w in (self.hours, self.cv):
            w.bind("<Leave>", lambda e: self.over(None, None))
        on_click(self.hours, lambda: self.scroll(self.fit - 1, wrap=True))

    def refresh(self):
        self.panel.tip.hide()
        self.draw_hours()
        self.draw_days()

    def draw_hours(self):
        cv, w, W, H = self.hours, self.panel.weather, self.hours.winfo_width(), self.HOUR_H
        cv.delete("all")
        self.cells, self.hot = [], None
        if W < 10 or not w:
            return
        self.city.config(text=cut(w.get("city", ""), FS, 90))
        self.cells = [("сейчас", weather.icon(w["code"], w["day"]), w["temp"], None, weather.tip(w))]
        for h in w["hours"]:
            day = weather.WEEKDAYS[datetime.date.fromisoformat(h["date"]).weekday()] + " " if h["t"] == "00:00" else ""
            self.cells.append((day + h["t"][:2], weather.icon(h["code"], h["day"]), h["temp"], h.get("rain"), weather.hour_tip(h)))
        self.fit = max(1, (W + self.GAP) // (self.CELL + self.GAP))
        self.step_w = (W + self.GAP) / self.fit
        for i, (label, icon, temp, rain, _) in enumerate(self.cells):
            x1, x2 = round(i * self.step_w), round((i + 1) * self.step_w) - self.GAP - 1
            cx = (x1 + x2) / 2
            cv.create_polygon(rr_points(x1, 0, x2, H - 1, CARD_R, CARD_R, CARD_R, CARD_R), fill=self.fill_of(i), outline="",
                              tags=f"c{i}")
            cv.create_text(cx, 11, text=label, fill=FG if i == 0 or " " in label else MUTED,
                           font=("Segoe UI", 8 if i else 7))
            cv.create_text(cx, 28, text=icon, fill=FG, font=("Segoe UI Emoji", 12))
            cv.create_text(cx, 45, text=weather.deg(temp), fill=FG, font=("Segoe UI", 9, "bold"))
            if rain is not None and rain >= self.RAIN_MIN:
                cv.create_text(cx, 59, text=f"{rain}%", fill=self.RAIN, font=("Segoe UI", 8))
        cv.config(scrollregion=(0, 0, round(len(self.cells) * self.step_w) - self.GAP, H))
        self.at = min(self.at, max(len(self.cells) - self.fit, 0))
        self.show_at(self.at * self.step_w)

    def fill_of(self, i):
        return BTN_HOVER if i == 0 else CARD

    def show_at(self, x):
        """Сдвинуть ряд часов на x пикселей и показать место на полоске под ним."""
        total, W = max(round(len(self.cells) * self.step_w) - self.GAP, 1), self.line.winfo_width()
        self.hours.xview_moveto(x / total)
        self.line.delete("all")
        if len(self.cells) <= self.fit or W < 10:
            return
        k, r = W / total, self.LINE_H // 2
        for x1, x2, color in ((0, W, CARD), (x * k, min((x + self.hours.winfo_width()) * k, W), MUTED)):
            self.line.create_polygon(rr_points(x1, 0, x2 - 1, self.LINE_H - 1, r, r, r, r), fill=color, outline="")

    def scroll(self, by, wrap=False):
        """Перелистнуть часы; wrap — с конца снова в начало."""
        last = max(len(self.cells) - self.fit, 0)
        to = 0 if wrap and self.at >= last else max(0, min(self.at + by, last))
        if to == self.at or self.panel.sliding:
            return
        self.over(None, None)
        if self.job:
            self.panel.root.after_cancel(self.job)
        self.at, start, end, t0 = to, self.hours.canvasx(0), to * self.step_w, time.perf_counter()

        def step():
            k = min((time.perf_counter() - t0) / 0.18, 1)
            self.show_at(start + (end - start) * (1 - (1 - k) ** 3))
            self.job = self.panel.root.after(8, step) if k < 1 else None
        step()

    def wheel(self, e):
        self.scroll(-2 if e.delta > 0 else 2)

    def draw_days(self):
        """Дни одной карточкой: день, значок, осадки, от и до; полоска — место дня в разбросе всей недели."""
        cv, w, W, H = self.cv, self.panel.weather, self.cv.winfo_width(), self.cv.winfo_height()
        cv.delete("all")
        self.days, self.hot = w["days"] if w else [], None
        if W < 10 or not self.days:
            return
        cv.create_polygon(rr_points(0, 0, W - 1, H - 1, CARD_R, CARD_R, CARD_R, CARD_R), fill=CARD, outline="")
        lo, hi = min(d["min"] for d in self.days), max(d["max"] for d in self.days)
        x1, x2, n = 150, W - 42, len(self.days)
        for i, d in enumerate(self.days):
            top, bottom = i * H / n, (i + 1) * H / n
            y = (top + bottom) / 2
            cv.create_polygon(rr_points(0, top, W - 1, bottom - 1, *(CARD_R,) * 4), fill=CARD, outline="", tags=f"c{i}")
            name = weather.day_name(d["date"])
            cv.create_text(10, y, text=name if len(name) > 2 else f"{name} {int(d['date'][8:])}", anchor="w",
                           fill=FG if i == 0 else MUTED, font=FS)
            cv.create_text(74, y, text=weather.icon(d["code"]), fill=FG, font=("Segoe UI Emoji", 11))
            if (d.get("rain") or 0) >= self.RAIN_MIN:
                cv.create_text(116, y, text=f"{d['rain']}%", anchor="e", fill=self.RAIN, font=("Segoe UI", 8))
            cv.create_text(x1 - 6, y, text=weather.deg(d["min"]), anchor="e", fill=MUTED, font=FS)
            cv.create_text(W - 9, y, text=weather.deg(d["max"]), anchor="e", fill=FG, font=("Segoe UI", 9, "bold"))
            self.bar(x1, x2, y, lo, hi, d["min"], d["max"])

    def bar(self, x1, x2, y, lo, hi, t1, t2):
        """Полоска дня: где он между самым холодным (lo) и самым тёплым (hi) за неделю, цвет — по температуре."""
        k = (x2 - x1) / max(hi - lo, 1)
        self.cv.create_line(x1, y, x2, y, fill=BAR_TRACK, width=4, capstyle="round")
        a, b = x1 + (t1 - lo) * k, x1 + (t2 - lo) * k
        n = max(round((b - a) / 3), 1)
        for i in range(n):           # закруглены только концы: соседние куски лежат внахлёст
            p, q = a + (b - a) * i / n, a + (b - a) * (i + 1) / n
            self.cv.create_line(p, y, q, y, fill=weather.temp_color(lo + (q - x1) / k), width=4, capstyle="round")

    def over(self, cv, i):
        """Подсветить час или день под курсором и показать подсказку."""
        items = self.cells if cv is self.hours else self.days if cv is self.cv else []
        hot = (cv, i) if i is not None and 0 <= i < len(items) and not self.panel.sliding else None
        if hot == self.hot:
            return
        if self.hot:
            old, j = self.hot
            old.itemconfig(f"c{j}", fill=self.fill_of(j) if old is self.hours else CARD)
        self.hot = hot
        self.panel.tip.hide()
        if not hot:
            return
        cv.itemconfig(f"c{i}", fill=BTN_HOVER)
        if cv is self.hours:
            self.panel.tip.schedule(items[i][4], cv)
        else:
            H = cv.winfo_height()
            self.panel.tip.schedule(weather.day_tip(items[i]), cv, (round(i * H / len(items)), round((i + 1) * H / len(items))))


def big(parent, icon, text, cmd, main=False, pad=5):
    """Крупная кнопка: значок и под ним подпись."""
    bg = ACCENT if main else CARD
    b = Pill(parent, text, FS, bg, "#ffffff" if main else FG, HOVER.get(bg, BTN_HOVER), 4, pad, icon=icon)
    on_click(b, cmd)
    return b


def in_row(parent, *buttons):
    """Кнопки одной ширины в ряд."""
    for i, b in enumerate(buttons):
        b.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0))
        parent.columnconfigure(i, weight=1, uniform="k")


class SharePage(Page):
    """Передача, три вкладки: пульт телевизора; файлы и буфер на телефон и телевизор; устройства и их роли."""
    title = ""
    TV_S = 3                     # как часто спрашивать телевизор, пока страница открыта
    TYPES = [("Фото, видео, музыка", " ".join("*" + e for e in share.MEDIA)), ("Все файлы", "*.*")]
    STATES = {"idle": "Ничего не идёт", "loading": "Загружает…", "playing": "Играет", "paused": "Пауза"}
    TABS = (("tv", "📺 Пульт"), ("files", "📁 Файлы"), ("devs", "⚙ Устройства"))
    ROLES = (("host", "Хост"), ("client", "Клиент"), ("off", "Выкл"))
    TV_ROLES = (("client", "Вкл"), ("off", "Выкл"))      # принимает ли телевизор экран хоста
    tab = "tv"                   # последняя открытая вкладка

    def build(self):
        self.head.pack_forget()
        self.frame.config(padx=0)    # вкладки перелистываются от края до края окна, поля — внутри листа
        row = tk.Frame(self.frame, bg=BG)
        row.pack(fill="x", padx=8, pady=(0, 6))
        button(row, "‹", self.panel.close_page, font=FB, padx=9, pady=4).pack(side="left", padx=(0, 4))
        self.tabs = {}
        for name, text in self.TABS:
            tab = tk.Frame(row, bg=BG, cursor="hand2")
            tab.pack(side="left", fill="x", expand=True)
            lab = tk.Label(tab, text=text, bg=BG, font=FS, pady=4, cursor="hand2")
            lab.pack(fill="x")
            line = tk.Frame(tab, bg=BG, height=2)    # подчёркивание открытой вкладки
            line.pack(fill="x", padx=4)
            self.tabs[name] = lab, line
            lab.bind("<Enter>", lambda e, w=lab: w.config(fg=FG))
            lab.bind("<Leave>", lambda e, w=lab, n=name: w.config(fg=FG if n == self.tab else MUTED))
            for w in (tab, lab, line):
                on_click(w, lambda n=name: self.open(n))
        self.area = tk.Frame(self.frame, bg=BG)
        self.area.pack(fill="both", expand=True)
        self.sheet, self.want = None, None      # лист открытой вкладки; вкладка, нажатая во время перелистывания
        self.st, self.shown = {}, None
        self.tv_busy, self.tv_at, self.files = False, 0, None
        self.said = self.panel.share_note if self.panel.share.ready else \
            ("error", "Компьютер не подключён: сайт Домбота →\n«Передача» → «Компьютеры»")
        self.open(self.tab)

    def open(self, name):
        """Открыть вкладку: новый лист выезжает с той стороны, где стоит её название."""
        old, was = self.sheet, self.tab
        if old and self.panel.sliding:
            self.want = name
            return
        if old and name == was:
            return
        SharePage.tab, self.shown = name, None
        for n, (lab, line) in self.tabs.items():
            lab.config(fg=FG if n == name else MUTED)
            line.config(bg=ACCENT if n == name else BG)
        self.sheet = s = tk.Frame(self.area, bg=BG, padx=8)
        self.top = tk.Frame(s, bg=BG)
        self.top.pack(fill="x")
        self.note = tk.Label(s, text="", bg=BG, fg=MUTED, font=FS, anchor="w", justify="left", wraplength=250)
        self.list_in(s)
        self.show_note(self.said)
        getattr(self, "build_" + name)()
        w = self.area.winfo_width()
        order = [n for n, _ in self.TABS]
        right = order.index(name) > order.index(was)
        s.place(x=0 if not old else w if right else -w, y=0, relwidth=1, relheight=1)
        if not old:
            return
        self.refresh()
        if right:
            self.panel.slide(old, s, w, 0, 1, lambda: self.opened(old))
        else:
            self.panel.slide(s, old, w, 1, 0, lambda: self.opened(old))

    def opened(self, old):
        old.destroy()
        self.focus()

    def focus(self):
        """Перелистывание закончилось: открыть вкладку, которую успели нажать за это время."""
        name, self.want = self.want, None
        if name:
            self.open(name)

    def show_note(self, note):
        self.said = note
        kind, text = note or ("", "")
        self.note.config(text=text, fg={"error": BAD, "done": OK, "screen": OK}.get(kind, MUTED))
        if text:
            self.note.pack(fill="x", pady=(4, 2), after=self.top)
        else:
            self.note.pack_forget()

    # ----- пульт
    def build_tv(self):
        box = tk.Frame(self.top, bg=BG)
        box.pack(fill="x")
        self.now_l = tk.Label(box, text="…", bg=BG, fg=FG, font=FB, anchor="w")
        self.now_l.pack(fill="x")
        self.sub_l = tk.Label(box, text="", bg=BG, fg=MUTED, font=FS, anchor="w")
        self.sub_l.pack(fill="x")
        self.live_l = tk.Label(self.top, text="", bg=BG, fg=MUTED, font=FS, anchor="w", justify="left", wraplength=250)
        self.rows = {n: tk.Frame(self.top, bg=BG) for n in ("start", "end", "onair", "play", "vol", "link", "stop")}
        for n, text, color, what in (("start", "▶  Начать трансляцию", ACCENT, "start"), ("end", "⏹  Закончить трансляцию", STOP, "stop")):
            button(self.rows[n], text, lambda w=what: self.cast(w), bg=color, fg="#ffffff", font=FB, pady=9).pack(fill="x")
        button(self.rows["onair"], "📺  Вернуть на телевизор", lambda: self.cast("show"), pady=4).pack(fill="x")
        self.play_b = big(self.rows["play"], "⏸", "Пауза", lambda: self.tv(cmd="toggle"), main=True)
        in_row(self.rows["play"], big(self.rows["play"], "⏪", "−30 с", lambda: self.tv(cmd="seek", value=-30)), self.play_b,
               big(self.rows["play"], "⏩", "+30 с", lambda: self.tv(cmd="seek", value=30)))
        button(self.rows["link"], "🌐  Открыть ссылку из буфера", self.link, pady=4).pack(fill="x")
        self.mute_b = big(self.rows["vol"], "🔇", "Без звука", lambda: self.tv(cmd="mute"), pad=2)
        in_row(self.rows["vol"], big(self.rows["vol"], "🔉", "Тише", lambda: self.tv(cmd="quieter"), pad=2), self.mute_b,
               big(self.rows["vol"], "🔊", "Громче", lambda: self.tv(cmd="louder"), pad=2))
        button(self.rows["stop"], "⏹  Убрать с экрана", lambda: self.tv(cmd="stop"), fg=BAD, pady=4).pack(fill="x")
        self.draw_tv()

    def draw_tv(self):
        st = self.st
        ok, state, live = st.get("ok"), st.get("state", ""), st.get("live") or {}
        playing, can = bool(ok and state in ("playing", "paused", "loading")), live.get("can") or []
        busy = ok and state != "idle" and not live.get("on_tv")
        # пока идёт фильм, место нужно его кнопкам: начать трансляцию можно, убрав его с экрана
        rows = tuple(n for n, on in (("start", "start" in can and not playing), ("end", "stop" in can), ("onair", "show" in can and not playing),
                                     ("play", playing and st.get("kind") != "image"), ("vol", ok), ("link", not busy), ("stop", busy)) if on)
        if rows != self.shown:           # только нужные сейчас кнопки
            self.shown = rows
            for f in self.rows.values():
                f.pack_forget()
            self.live_l.pack_forget()
            for n in rows:
                self.rows[n].pack(fill="x", pady=(5, 0))
            if not playing:
                self.live_l.pack(fill="x", pady=(4, 0), **({"before": self.rows[rows[0]]} if rows else {}))
        quiet = "\nКомп молчит, звук идёт на телевизор" if live.get("state") == "on" and hush.ours() else ""
        self.live_l.config(text=live.get("text", "") + quiet, fg=OK if live.get("state") == "on" else MUTED)
        sub = f"Громкость {st['volume']} %" + (" · без звука" if st.get("muted") else "") if ok else ""
        if not ok:
            now = st.get("error", "…")
        elif state == "other":
            now, sub = st["app"], "запущено не отсюда"
        elif state == "page":
            now = st["title"]
            if st.get("kind") == "screen" and live.get("playing"):
                sub = f"Идёт, задержка {max(live.get('late') or 0, 0) / 1000:.1f} с".replace(".", ",") + " · " + sub
        elif state == "idle":
            now = self.STATES["idle"]
        else:
            now = st["title"] or "Без названия"
            pos = f" {clock.fmt_left(st['pos'])} из {clock.fmt_left(st['dur'])}" if st.get("dur") else ""
            sub = self.STATES[state] + pos + " · " + sub.lower()
        w = (self.width or 255) - 4
        self.now_l.config(text=cut(now, FB, w))
        self.sub_l.config(text=cut(sub, FS, w))
        self.play_b.put(icon="▶" if state == "paused" else "⏸", text="Дальше" if state == "paused" else "Пауза")
        self.mute_b.put(text="Вернуть звук" if st.get("muted") else "Без звука")

    def cast(self, what):
        self.show_note(("busy", {"start": "Начинаю…", "stop": "Заканчиваю…"}.get(what, "Открываю на телевизоре…")))
        self.tv(screen=what)

    def link(self):
        ok, text = clipboard.read()
        text = (text or "").strip()
        if not ok or not share.is_link(text):
            return self.show_note(("error", "Скопируй адрес сайта или ссылку на видео и нажми ещё раз"))
        self.show_note(("busy", cut("Открываю: " + text, FS, 250)))
        self.tv(url=text)

    def tv(self, **what):
        if self.tv_busy and not what:
            return
        self.tv_busy, self.tv_at = True, time.time()

        def work():
            st = self.panel.share.tv(**what)
            self.panel.q.put(("tv", {**st, "done": bool(what)}))
        threading.Thread(target=work, daemon=True).start()

    def show_tv(self, st):
        self.tv_busy, self.tv_at = False, time.time()
        old, self.st = self.st, st
        if st.get("done") and self.panel.share_note and self.panel.share_note[0] != "error" or st.get("done") and \
                self.note.cget("fg") == MUTED:
            self.show_note(None)
        if self.tab == "tv":
            self.draw_tv()
        elif self.tab == "devs" and st.get("devices") != old.get("devices"):
            self.refresh()

    def tick(self):
        fast = (self.st.get("live") or {}).get("state") == "starting"
        if self.panel.share.ready and time.time() - self.tv_at > (45 if self.tv_busy else 1 if fast else self.TV_S):
            self.tv_busy = False
            self.tv()
        if self.tab == "files" and self.files is not None and self.files != self.panel.share.recent():
            self.refresh()

    # ----- файлы
    def build_files(self):
        row = tk.Frame(self.top, bg=BG)
        row.pack(fill="x", pady=(0, 6))
        in_row(row, big(row, "📱", "Файл → 📱", lambda: self.pick("phone")), big(row, "📋", "Буфер → 📱", self.clip),
               big(row, "📺", "Файл → 📺", lambda: self.pick("tv")))

    def pick(self, to):
        paths = filedialog.askopenfilenames(parent=self.panel.root, title="На телевизор" if to == "tv" else "На телефон",
                                            filetypes=self.TYPES if to == "tv" else self.TYPES[1:])
        if paths:
            self.panel.share.send(to, [os.path.normpath(p) for p in paths])

    def clip(self):
        ok, text = clipboard.read()
        if ok and text and text.strip():
            self.panel.share.send_text(text)
        else:
            self.show_note(("error", "В буфере нет текста"))

    def folder(self):
        os.makedirs(self.panel.share.dir, exist_ok=True)
        os.startfile(self.panel.share.dir)

    def fill(self):
        if self.tab == "files":
            self.fill_files()
        elif self.tab == "devs":
            self.fill_devs()

    def fill_files(self):
        self.files = self.panel.share.recent()
        if not self.files:
            self.empty("Пришли файл боту или «Поделиться» →\nДомбот — он появится здесь.")
        for path, at in self.files:
            row = Box(self.body, pad=(8, 3))
            row.pack(fill="x", pady=(0, 4))
            button(row, "📂", lambda p=path: share.show_in_folder(p), fg=MUTED, font=FS, padx=3, pady=0).pack(side="right")
            if path.lower().endswith(share.MEDIA):
                button(row, "📺", lambda p=path: self.panel.share.send("tv", [p]), fg=MUTED, font=FS, padx=3,
                       pady=0).pack(side="right")
            t = datetime.datetime.fromtimestamp(at)
            when = t.strftime("%H:%M" if t.date() == datetime.date.today() else "%d.%m")
            lab = tk.Label(row, text=cut(os.path.basename(path), FS, (self.width or 255) - 108), bg=CARD, fg=FG, font=FS,
                           anchor="w", cursor="hand2")
            lab.pack(side="left")
            tk.Label(row, text=when, bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=4)
            on_click(lab, lambda p=path: share.open_file(p))
        button(self.body, "Открыть папку", self.folder, bg=BG, fg=MUTED, font=FS).pack(anchor="w")

    # ----- устройства
    def build_devs(self):
        """Только список."""

    def switch(self, parent, options, now, cmd):
        """Переключатель: варианты встык, выбранный подсвечен."""
        colors = {"host": ACCENT, "client": "#2f6b45"}
        w = Segments(parent, [(v, t, colors.get(v, "#4a5058")) for v, t in options], now, FS)
        w.pack(fill="x", pady=(4, 0))

        def click():
            value = w.at(w._at[0] - w.winfo_rootx())
            if value != now:
                cmd(value)
        on_click(w, click)

    def fill_devs(self):
        devs = self.st.get("devices")
        if not devs:
            return self.empty(self.st.get("error") or "Спрашиваю сервер…")
        for d in devs:
            f = Box(self.body, pad=(8, 6))
            f.pack(fill="x", pady=(0, 5))
            row = tk.Frame(f, bg=CARD)
            row.pack(fill="x")
            tk.Label(row, text={"phone": "📱  ", "tv": "📺  "}.get(d["kind"], "💻  ") + d["name"], bg=CARD, fg=FG, font=FB).pack(side="left")
            state = "этот компьютер" if d["me"] else "" if d["kind"] == "phone" else "в сети" if d["online"] else "не в сети"
            tk.Label(row, text=state, bg=CARD, fg=OK if d["online"] else MUTED, font=("Segoe UI", 8)).pack(side="right")
            self.switch(f, self.TV_ROLES if d["kind"] == "tv" else self.ROLES, d["role"], lambda v, i=d["id"]: self.tv(role=f"{i}:{v}"))
            if d["role"] == "host" and len(d["monitors"]) > 1:
                self.switch(f, [(m["i"], m["name"]) for m in d["monitors"]], d["monitor"],
                            lambda v, i=d["id"]: self.tv(monitor=f"{i}:{v}"))
        self.empty("Хост — чей экран показываем, он один. Клиент — управляет и смотрит. Выключенный телевизор "
                   "экран хоста не принимает, но файлы и сайты на него слать можно.")


class Toast:
    """Уведомление о присланном: внизу монитора с Панелью, само исчезает. Ничего само не открывает."""
    SHOW_S, KEEP = 12, 4

    def __init__(self, panel):
        self.panel, self.win, self.items, self.job = panel, None, [], None

    def add(self, e):
        self.items = (self.items + [e])[-self.KEEP:]
        if self.win:
            self.win.destroy()
        self.win = w = tk.Toplevel(self.panel.root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=BG, highlightthickness=1, highlightbackground=TIP_LINE)
        for it in self.items:
            row = tk.Frame(w, bg=BG, padx=12, pady=8)
            row.pack(fill="x")
            text = it.get("text", "").strip()
            link = share.is_link(text)
            head = {"file": "📥  Пришёл файл", "text": "📋  Ссылка в буфере" if link else "📋  Текст в буфере",
                    "error": "⚠  Передача", "done": "✓  Передача", "screen": "🖥  Трансляция экрана"}[it["kind"]]
            tk.Label(row, text=head, bg=BG, fg=BAD if it["kind"] == "error" else MUTED, font=FS).pack(anchor="w")
            tk.Label(row, text=cut(it.get("name") or " ".join(text.split()), F, 320), bg=BG, fg=FG, font=F).pack(anchor="w")
            if it["kind"] == "file" or link:
                b = tk.Frame(row, bg=BG)
                b.pack(anchor="w", pady=(5, 0))
                if link:
                    button(b, "Открыть", lambda t=text: self.do(webbrowser.open, t)).pack(side="left")
                else:
                    button(b, "Открыть", lambda p=it["path"]: self.do(share.open_file, p)).pack(side="left")
                    button(b, "Папка", lambda p=it["path"]: self.do(share.show_in_folder, p)).pack(side="left", padx=6)
        on_click(w, self.hide)
        w.update_idletasks()
        r = self.panel.root
        left, top, right, bottom = work_area(r.winfo_x() + r.winfo_width() // 2, r.winfo_y() + 10)
        x = r.winfo_x() - w.winfo_reqwidth() - 12    # рядом с Панелью, не поверх неё
        if x < left:
            x = r.winfo_x() + r.winfo_width() + 12
        w.geometry(f"+{max(min(x, right - w.winfo_reqwidth() - 12), left)}+{bottom - w.winfo_reqheight() - 12}")
        w.deiconify()
        if self.job:
            r.after_cancel(self.job)
        self.job = r.after(self.SHOW_S * 1000, self.hide)

    def do(self, fn, arg):
        try:
            fn(arg)
        except OSError:              # файл уже убрали или для него нет программы
            self.panel.root.bell()
        self.hide()

    def hide(self):
        if self.job:
            self.panel.root.after_cancel(self.job)
            self.job = None
        self.items = []
        if self.win:
            self.win.destroy()
            self.win = None


class Ring:
    """Сигнал: одно окно поверх всех на всё, что сработало; звук до нажатия (не дольше SOUND_MAX_S)."""

    def __init__(self, panel):
        self.panel, self.win, self.items, self.job = panel, None, [], None

    def add(self, events):
        self.items += events
        if any(not e["late"] for e in events):
            clock.sound(True)
            if self.job:
                self.panel.root.after_cancel(self.job)
            self.job = self.panel.root.after(clock.SOUND_MAX_S * 1000, lambda: clock.sound(False))
        self.show()

    def show(self):
        if self.win:
            self.win.destroy()
        self.win = w = tk.Toplevel(self.panel.root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=BG, highlightthickness=2, highlightbackground=OK)
        box = tk.Frame(w, bg=BG, padx=24, pady=16)
        box.pack()
        for e in self.items:
            tk.Label(box, text=("⏰  " if e["kind"] == "alarm" else "⏱  ") + e["title"], bg=BG, fg=FG,
                     font=FBIG).pack()
            sub = [e["label"]] if e["label"] else []
            if e["late"]:
                sub.append("пропущен, был " + datetime.datetime.fromtimestamp(e["at"]).strftime("%d.%m в %H:%M"))
            if sub:
                tk.Label(box, text="\n".join(sub), bg=BG, fg=MUTED, font=F, wraplength=320).pack()
        row = tk.Frame(box, bg=BG)
        row.pack(pady=(14, 0))
        button(row, "Стоп", self.stop, bg=BTN_ACTIVE, fg=BG, font=FB, padx=20, pady=6).pack(side="left")
        button(row, "Ещё 5 минут", self.snooze, padx=12, pady=6).pack(side="left", padx=(8, 0))
        w.update_idletasks()
        r = self.panel.root
        left, top, right, bottom = work_area(r.winfo_x() + r.winfo_width() // 2, r.winfo_y() + 10)
        w.geometry(f"+{(left + right - w.winfo_reqwidth()) // 2}+{top + (bottom - top) // 3}")
        w.deiconify()
        w.lift()

    def stop(self):
        clock.sound(False)
        if self.job:
            self.panel.root.after_cancel(self.job)
            self.job = None
        self.items = []
        if self.win:
            self.win.destroy()
            self.win = None

    def snooze(self):
        for e in self.items:
            self.panel.clocks.add_timer(300, e["label"] or e["title"])
        self.stop()
        self.panel.draw_tools()
        if isinstance(self.panel.page, TimerPage):
            self.panel.page.refresh()


def now_hint(clocks):
    """Подсказки к кнопкам (формат блоков — ui.Tip)."""
    t = [f"{t['label'] or 'таймер'}: {clock.fmt_left(clocks.left(t))}" + (" (пауза)" if "left" in t else "")
         for t in sorted(clocks.timers, key=clocks.left)]
    a = [f"{a['time']}  {a['label'] or clock.fmt_days(a['days'])}" for a in clocks.alarms
         if a["on"] and a["next"] > time.time()]
    return "Таймеры" + ("\n\n" + "\n".join(t) if t else ""), "Будильники" + ("\n\n" + "\n".join(a) if a else "")
