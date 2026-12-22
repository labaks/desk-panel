"""Страницы Панели (таймеры, будильники, буфер обмена) и окно сигнала сработавшего таймера/будильника.
Страница занимает всё окно Панели; выезд сбоку и возврат — Panel.open_page / close_page."""
import datetime
import time
import tkinter as tk
from tkinter import font as tkfont

from . import clock
from .common import BAD, BG, BTN_ACTIVE, BTN_HOVER, CARD, CLICK_PX, FG, MUTED, OK
from .ui import TIP_LINE, work_area

F, FB, FS, FBIG = ("Segoe UI", 10), ("Segoe UI", 10, "bold"), ("Segoe UI", 9), ("Segoe UI", 14, "bold")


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
    b = tk.Label(parent, text=text, bg=bg, fg=fg, font=font, padx=padx, pady=pady, cursor="hand2")
    b.bind("<Enter>", lambda e: b.config(bg=BTN_HOVER if bg != BTN_ACTIVE else bg))
    b.bind("<Leave>", lambda e: b.config(bg=bg))
    on_click(b, cmd)
    return b


def entry(parent, width, on_enter, on_esc):
    e = tk.Entry(parent, width=width, bg=CARD, fg=FG, insertbackground=FG, relief="flat", font=F,
                 highlightthickness=1, highlightbackground=TIP_LINE, highlightcolor=MUTED)
    e.bind("<Return>", lambda ev: on_enter())
    e.bind("<Escape>", lambda ev: on_esc())
    e.bindtags((str(e), "Entry", "all"))  # без привязок окна: выделение текста мышью не должно его таскать
    return e


class Page:
    """Страница: «Назад» и заголовок, поля ввода (build), ниже — прокручиваемый список (fill)."""
    title = ""

    def __init__(self, panel):
        self.panel = panel
        self.frame = f = tk.Frame(panel.root, bg=BG, padx=8, pady=8)
        self.head = tk.Frame(f, bg=BG)
        self.head.pack(fill="x", pady=(0, 6))
        button(self.head, "‹  Назад", panel.close_page).pack(side="left")
        tk.Label(self.head, text=self.title, bg=BG, fg=FG, font=FB).pack(side="left", padx=8)
        self.build()
        self.cv = tk.Canvas(f, bg=BG, highlightthickness=0, width=10, height=10)
        self.cv.pack(fill="both", expand=True)
        self.body = tk.Frame(self.cv, bg=BG)
        self.win = self.cv.create_window(0, 0, window=self.body, anchor="nw")
        self.cv.bind("<Configure>", lambda e: self.resize())
        self.body.bind("<Configure>", lambda e: self.resize())
        self.width = None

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
        tk.Label(self.body, text=text, bg=BG, fg=MUTED, font=FS, justify="left").pack(anchor="w", pady=4)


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
        self.e_time.pack(side="left", ipady=3)
        self.e_label = entry(row, 5, self.add, self.panel.close_page)
        self.e_label.pack(side="left", ipady=3, padx=4, fill="x", expand=True)
        button(row, "Пуск", self.add, bg=BTN_ACTIVE, fg=BG).pack(side="right")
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
            row = tk.Frame(self.body, bg=CARD, padx=8, pady=4)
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
        self.e_time.pack(side="left", ipady=3)
        self.e_label = entry(row, 5, self.add, self.panel.close_page)
        self.e_label.pack(side="left", ipady=3, padx=4, fill="x", expand=True)
        button(row, "Добавить", self.add, bg=BTN_ACTIVE, fg=BG).pack(side="right")
        self.hint = tk.Label(self.frame, text="", bg=BG, fg=MUTED, font=FS)
        self.hint.pack(anchor="w", pady=(2, 4))
        row = tk.Frame(self.frame, bg=BG)
        row.pack(fill="x", pady=(0, 4))
        self.chips = []
        for i, d in enumerate(clock.DAYS):
            b = tk.Label(row, text=d, bg=CARD, fg=MUTED, font=FS, width=2, pady=3, cursor="hand2")
            b.pack(side="left", padx=(0, 3), fill="x", expand=True)
            on_click(b, lambda i=i: self.toggle_day(i))
            self.chips.append(b)
        self.show_hint()

    def focus(self):
        self.e_time.focus_set()

    def show_hint(self):
        self.hint.config(text=f"7:30  ·  название  ·  {clock.fmt_days(self.days)}", fg=MUTED)

    def toggle_day(self, i):
        self.days ^= {i}
        self.chips[i].config(bg=BTN_ACTIVE if i in self.days else CARD, fg=BG if i in self.days else MUTED)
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
            row = tk.Frame(self.body, bg=CARD, padx=8, pady=4)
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
        row = tk.Frame(parent, bg=CARD, padx=8, pady=4)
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
