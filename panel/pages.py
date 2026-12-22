"""Страницы Панели (таймеры, будильники, буфер обмена, передача), окно сигнала и уведомление о присланном.
Страница занимает всё окно Панели; выезд сбоку и возврат — Panel.open_page / close_page."""
import datetime
import os
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog
from tkinter import font as tkfont

from . import clipboard, clock, share
from .common import ACCENT, ACCENT_HOVER, BAD, BG, BTN_ACTIVE, BTN_HOVER, CARD, CLICK_PX, FG, MUTED, OK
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
    width = None                 # ширина списка, известна после первого показа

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


def big(parent, icon, text, cmd, main=False, pad=5):
    """Крупная кнопка: значок и под ним подпись."""
    bg, fg = (ACCENT, "#ffffff") if main else (CARD, FG)
    f = tk.Frame(parent, bg=bg, pady=pad, cursor="hand2")
    f.icon = tk.Label(f, text=icon, bg=bg, fg=fg, font=("Segoe UI", 15), pady=0)
    f.icon.pack()
    f.text = tk.Label(f, text=text, bg=bg, fg=fg, font=FS, pady=0)
    f.text.pack()

    def paint(color):
        for w in (f, f.icon, f.text):
            w.config(bg=color)
    f.bind("<Enter>", lambda e: paint(ACCENT_HOVER if main else BTN_HOVER))
    f.bind("<Leave>", lambda e: paint(bg))
    for w in (f, f.icon, f.text):
        on_click(w, cmd)
    return f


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
        row = tk.Frame(self.frame, bg=BG)
        row.pack(fill="x", pady=(0, 6))
        button(row, "‹", self.panel.close_page, font=FB, padx=9, pady=4).pack(side="left", padx=(0, 4))
        self.tabs = {}
        for name, text in self.TABS:
            self.tabs[name] = b = tk.Label(row, text=text, font=FS, pady=5, cursor="hand2")
            b.pack(side="left", fill="x", expand=True)
            on_click(b, lambda n=name: self.open(n))
        self.top = tk.Frame(self.frame, bg=BG)
        self.top.pack(fill="x")
        self.note = tk.Label(self.frame, text="", bg=BG, fg=MUTED, font=FS, anchor="w", justify="left", wraplength=250)
        self.st, self.shown = {}, None
        self.tv_busy, self.tv_at, self.files = False, 0, None
        self.show_note(self.panel.share_note if self.panel.share.ready else
                       ("error", "Компьютер не подключён: сайт Домбота →\n«Передача» → «Компьютеры»"))
        self.open(self.tab, first=True)

    def open(self, name, first=False):
        SharePage.tab, self.shown = name, None
        for n, b in self.tabs.items():
            b.config(bg=BTN_HOVER if n == name else BG, fg=FG if n == name else MUTED)
        for c in self.top.winfo_children():
            c.destroy()
        getattr(self, "build_" + name)()
        if not first:
            self.refresh()

    def show_note(self, note):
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
        for n, text, color, what in (("start", "▶  Начать трансляцию", ACCENT, "start"), ("end", "⏹  Закончить трансляцию", "#b3261e", "stop")):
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
        self.live_l.config(text=live.get("text", ""), fg=OK if live.get("state") == "on" else MUTED)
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
        self.play_b.icon.config(text="▶" if state == "paused" else "⏸")
        self.play_b.text.config(text="Дальше" if state == "paused" else "Пауза")
        self.mute_b.text.config(text="Вернуть звук" if st.get("muted") else "Без звука")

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
            row = tk.Frame(self.body, bg=CARD, padx=8, pady=3)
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
        tk.Frame(self.top, bg=BG, height=1).pack()   # пустая рамка сама не сжимается

    def switch(self, parent, options, now, cmd):
        """Переключатель: варианты встык, выбранный подсвечен."""
        row = tk.Frame(parent, bg=TIP_LINE, padx=1, pady=1)
        row.pack(fill="x", pady=(4, 0))
        for i, (value, text) in enumerate(options):
            on = value == now
            color = {"host": ACCENT, "client": "#2f6b45"}.get(value, "#4a5058") if on else BG
            b = tk.Label(row, text=text, bg=color, fg="#ffffff" if on else MUTED, font=FS, pady=4, cursor="hand2")
            b.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 1, 0))
            row.columnconfigure(i, weight=1, uniform="s")
            if not on:
                on_click(b, lambda v=value: cmd(v))

    def fill_devs(self):
        devs = self.st.get("devices")
        if not devs:
            return self.empty(self.st.get("error") or "Спрашиваю сервер…")
        for d in devs:
            f = tk.Frame(self.body, bg=CARD, padx=8, pady=6)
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
