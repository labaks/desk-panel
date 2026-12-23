"""Панель рабочего стола: карточки сервера Домбота, звука, заряда мыши и геймпада, лимитов Claude.

Запуск без аргументов — сторож (перезапускает панель при падении), --child — сама панель.
Перетаскивание за любое место, клик по блоку сервера — сайт, клик по кнопке звука — переключить
устройство, правый клик — меню (разделы, иконки звука, поверх окон, закрыть).
Настройки: %USERPROFILE%\\dombot-widget\\ (panel.json — панель, config.json — сервер), лог widget.log там же.
Каждая карточка — свой модуль в panel/: код чтения данных там, разметка и отрисовка — здесь.
"""
import ctypes
import datetime
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from ctypes import Structure, byref
from ctypes.wintypes import DWORD

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from panel import claude, clipboard, clock, gamepad, home, mouse, pages, server, share, steam, weather  # noqa: E402
from panel.audio import ICON_CHOICES, Audio  # noqa: E402
from panel.common import (AUDIO_BG, AUDIO_H, AUDIO_LINE, AUDIO_R, BAD, BAR_H, BAR_TRACK, BG,  # noqa: E402
                          BTN_ACTIVE, BTN_HOVER, CARD, CLICK_PX, FG, GAP, ICON_FONT, MUTED, OK, RADIUS,
                          charge_color, level_color, load_panel, log, save_panel, setup_log)
from panel.ui import Card, Tip, rr_points  # noqa: E402

SECTIONS = [("server", "Сервер"), ("audio", "Звук"), ("mouse", "Мышь"), ("pad", "Геймпад"),
            ("tools", "Таймер, будильник, буфер, передача"), ("weather", "Погода"), ("home", "Умный дом"), ("steam", "Загрузки Steam"), ("claude", "Claude")]
# строки из нескольких карточек. ROWS[0]: первая тянется, остальные прижаты вправо (в порядке справа налево).
# ROWS[1]: слева направо, поровну, но не шире половины
ROWS = (("audio", "mouse", "pad"), ("weather", "home", "steam"))
MOUSE_STALE_H = 24  # мышь шлёт заряд только при событиях: отчёт старше — цифра тусклая
WEATHER_H = 44  # строка погоды и загрузок Steam
TOOLS_H = 28  # строка кнопок: таймер, будильник, буфер обмена, передача
PAGE_MIN, SLIDE_S = (271, 300), 0.22  # страница не меньше этого (если разделов мало); время слайда


class Panel:
    def __init__(self):
        self.cfg = server.load_cfg()          # сервер: key, urls, tg_*
        self.pc = load_panel()            # панель: позиция, разделы, звук, мышь
        self.guard = server.Guard(self.cfg)
        self.base = (self.cfg.get("urls") or [""])[0]
        self.q = queue.Queue()
        self.user_exit = False

        self.root = tk.Tk()
        self.root.title("Панель")
        self.root.overrideredirect(True)
        self.root.configure(bg=BG)
        self.root.attributes("-alpha", 0.94)
        self.root.attributes("-topmost", bool(self.pc.get("topmost")))
        pos = self.pc.get("pos") or self.cfg.get("pos")
        if not pos:
            pos = [self.root.winfo_screenwidth() - 300, self.root.winfo_screenheight() - 320]
        self.root.geometry(f"+{pos[0]}+{pos[1]}")
        self.root.report_callback_exception = lambda *a: log.error("tk callback", exc_info=a)

        self.frame = tk.Frame(self.root, bg=BG, padx=8, pady=8)
        # place, а не pack: для слайда рамку надо двигать, а смена раскладки на миг гасит карточки
        self.page = None
        self.frame.place(x=0, y=0)
        self.frame.bind("<Configure>", lambda e: self.fit_window())
        self.cards = []
        self.drag_widgets = [self.root, self.frame]

        # --- сервер
        self.sec = {}
        s = self.section("server")
        top = tk.Frame(s, bg=CARD)
        top.pack(fill="x")
        tk.Label(top, text="🖥 Сервер", bg=CARD, fg=FG, font=("Segoe UI", 10, "bold")).pack(side="left")
        self.dot = tk.Label(top, text="●", bg=CARD, fg=MUTED, font=("Segoe UI", 10))
        self.dot.pack(side="right")
        self.l1 = tk.Label(top, text="…", bg=CARD, fg=FG, font=("Segoe UI", 10))
        self.l1.pack(side="right", padx=(0, 6))
        self.l2 = tk.Label(s, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left")
        self.l2.pack(fill="x")
        self.l3 = tk.Label(s, text="", bg=CARD, fg=BAD, font=("Segoe UI", 9), anchor="w", justify="left",
                           wraplength=230)  # предупреждения — показываются, только когда есть
        self.server_widgets = [s, top, self.dot, self.l1, self.l2, self.l3] + list(top.winfo_children())

        # --- звук и мышь — в одной строке
        self.row_am = tk.Frame(self.frame, bg=BG)
        self.drag_widgets.append(self.row_am)
        s = self.section("audio", self.row_am, card=False)
        self.audio_cv = tk.Canvas(s, height=AUDIO_H, width=60, bg=BG, highlightthickness=0, cursor="hand2")
        self.audio_cv.pack(fill="x")
        self.audio_cv.bind("<Configure>", lambda e: self.draw_audio())
        self.audio_cv.bind("<Motion>", self.audio_hover)
        self.audio_cv.bind("<Leave>", lambda e: self.audio_hover(None))
        self.audio_vis, self.audio_icons, self.audio_hot = [], {}, None
        self.tip = Tip(self.root)
        self.devices = []
        self.audio_sig = None
        try:
            self.audio = Audio()
        except Exception:
            log.exception("audio init")
            self.audio = None

        # --- мышь
        s = self.section("mouse", self.row_am, height=AUDIO_H)
        self.mouse_l = tk.Label(s, text="🖱 …", bg=CARD, fg=MUTED, font=("Segoe UI", 10))
        self.mouse_l.pack(expand=True)
        self.mouse_last = self.pc.get("mouse_last")
        if self.mouse_last and "ts" not in self.mouse_last:  # сохранено до 2026-12-20 без времени
            self.mouse_last["ts"] = time.time()
            save_panel(self.pc)
        self.mouse_state = "…"
        for w in (self.mouse_l, s, self.sec["mouse"]):
            w.bind("<Enter>", lambda e: self.tip.schedule(self.mouse_tip(), self.mouse_l), add="+")
            w.bind("<Leave>", lambda e: self.tip.hide(), add="+")

        # --- геймпад: карточка видна, только пока он подключён и заряд известен
        s = self.section("pad", self.row_am, height=AUDIO_H)
        self.pad_l = tk.Label(s, text="🎮", bg=CARD, fg=MUTED, font=("Segoe UI", 10))
        self.pad_l.pack(expand=True)
        self.pads = []
        for w in (self.pad_l, s, self.sec["pad"]):
            w.bind("<Enter>", lambda e: self.pads and self.tip.schedule(self.pad_tip(), self.pad_l), add="+")
            w.bind("<Leave>", lambda e: self.tip.hide(), add="+")

        # --- таймер, будильник, буфер обмена: кнопки, страницы — panel/pages.py
        s = self.section("tools", card=False)
        self.tools_cv = tk.Canvas(s, height=TOOLS_H, width=60, bg=BG, highlightthickness=0, cursor="hand2")
        self.tools_cv.pack(fill="x")
        self.tools_cv.bind("<Configure>", lambda e: self.draw_tools())
        self.tools_cv.bind("<Motion>", self.tools_hover)
        self.tools_cv.bind("<Leave>", lambda e: self.tools_hover(None))
        self.clocks, self.clips = clock.Clocks(), clipboard.Clips()
        self.ring = pages.Ring(self)
        self.share, self.toast, self.share_note = share.Share(self.q.put), pages.Toast(self), None
        self.sliding, self.tools_hot, self.tools_sig = False, None, None
        self.root.bind("<Escape>", lambda e: self.close_page())
        self.root.bind("<MouseWheel>", lambda e: self.page and self.page.wheel(e))

        # --- погода, умный дом и загрузки Steam — вторая строка (Steam видна только во время загрузки)
        self.row_ws = tk.Frame(self.frame, bg=BG)
        self.drag_widgets.append(self.row_ws)
        s = self.section("weather", self.row_ws, card=False)
        self.weather_cv = tk.Canvas(s, height=WEATHER_H, width=60, bg=BG, highlightthickness=0, cursor="hand2")
        self.weather_cv.pack(fill="x")
        self.weather_cv.bind("<Configure>", lambda e: self.draw_weather())
        self.weather_cv.bind("<Enter>", lambda e: self.weather_hover(True))
        self.weather_cv.bind("<Leave>", lambda e: self.weather_hover(False))
        self.weather, self.weather_hot = None, False
        self.home, self.home_st, self.home_hot = home.Home(self.share, self.q.put), None, False
        s = self.section("home", self.row_ws, card=False)
        self.home_cv = tk.Canvas(s, height=WEATHER_H, width=60, bg=BG, highlightthickness=0, cursor="hand2")
        self.home_cv.pack(fill="x")
        self.home_cv.bind("<Configure>", lambda e: self.draw_home())
        self.home_cv.bind("<Enter>", lambda e: self.home_hover(True))
        self.home_cv.bind("<Leave>", lambda e: self.home_hover(False))
        s2 = self.section("steam", self.row_ws, height=WEATHER_H)
        self.steam_l = tk.Label(s2, text="", bg=CARD, fg=FG, font=("Segoe UI", 10), cursor="hand2")
        self.steam_l.pack(expand=True)
        self.downloads = []
        for w in (self.steam_l, s2, self.sec["steam"]):
            w.bind("<Enter>", lambda e: (t := self.steam_tip()) and self.tip.schedule(t, self.steam_l), add="+")
            w.bind("<Leave>", lambda e: self.tip.hide(), add="+")
        self.rows = {self.row_am: ROWS[0], self.row_ws: ROWS[1]}

        # --- Claude
        s = self.section("claude")
        self.claude_l = tk.Label(s, bg=CARD)  # заголовка нет — подписи в строках полос
        self.claude_err = tk.Label(s, text="✳ Claude …", bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w",
                                   width=30)  # длинная ошибка не растягивает окно
        self.claude_err.pack(fill="x")
        self.bars = {}
        cl_widgets = [self.claude_l, self.claude_err]
        for key, title in (("session", "✳ Claude · 5 ч"), ("weekly", "✳ Claude · неделя")):
            row = tk.Frame(s, bg=CARD)
            name = tk.Label(row, text=title, bg=CARD, fg=MUTED, font=("Segoe UI", 9))
            name.pack(side="left")
            pct = tk.Label(row, text="", bg=CARD, fg=FG, font=("Segoe UI", 9, "bold"))
            pct.pack(side="right")
            reset = tk.Label(row, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 8))
            reset.pack(side="right", padx=(0, 6))
            cv = tk.Canvas(s, height=BAR_H, width=60, bg=CARD, highlightthickness=0)
            cv.bind("<Configure>", lambda e, k=key: self.draw_bar(k))
            self.bars[key] = {"row": row, "pct": pct, "reset": reset, "cv": cv, "val": None}
            cl_widgets += [row, name, pct, reset, cv]
        self.claude_last = {}
        for w in cl_widgets:
            w.bind("<Enter>", lambda e: (t := self.claude_tip()) and self.tip.schedule(t, e.widget), add="+")
            w.bind("<Leave>", lambda e: self.tip.hide(), add="+")

        for w in self.drag_widgets + self.server_widgets + [self.mouse_l, self.pad_l, self.audio_cv, self.tools_cv,
                                                             self.weather_cv, self.home_cv, self.steam_l] + cl_widgets:
            click = {self.audio_cv: self.audio_click, self.tools_cv: self.tools_click, self.steam_l: self.open_steam,
                     self.weather_cv: lambda: self.open_page(pages.WeatherPage),
                     self.home_cv: lambda: self.open_page(home.HomePage)}.get(w)
            self.bind_drag(w, click=click)
        self.layout()
        self.root.bind("<Configure>", self.round_corners, add="+")

        mouse.MouseReader(self.q.put).start()
        threading.Thread(target=claude.claude_worker, args=(self.q.put,), daemon=True).start()
        threading.Thread(target=gamepad.pad_worker, args=(self.q.put,), daemon=True).start()
        threading.Thread(target=weather.weather_worker, args=(self.q.put, self.weather_place), daemon=True).start()
        threading.Thread(target=steam.steam_worker, args=(self.q.put,), daemon=True).start()
        self.share.start()
        self.home.start()
        self.refresh_server()
        self.root.after(200, self.attach_to_desktop)
        self.root.bind("<Configure>", lambda e: self.root.after_idle(self.keep_on_screen, e), add="+")
        self.poll()
        self.audio_tick()
        self.mouse_tick()
        self.clock_tick()
        self.clip_tick()

    # ----- разметка
    def section(self, key, parent=None, card=True, height=None):
        """Раздел панели. card=True — скруглённая карточка (возвращается её внутренняя рамка)."""
        if not card:
            f = tk.Frame(parent or self.frame, bg=BG)
            self.sec[key] = f
            self.drag_widgets.append(f)
            return f
        c = Card(parent or self.frame, height)
        self.sec[key] = c
        self.cards.append(c)
        self.drag_widgets += [c, c.body]
        return c.body

    def layout(self):
        hidden = set(self.pc.get("hidden_sections", []))
        if not getattr(self, "pads", None):
            hidden.add("pad")  # нет подключённого геймпада — карточки нет
        if not getattr(self, "weather", None):
            hidden.add("weather")  # нет города или ещё нет данных
        if not home.shown(getattr(self, "home_st", None)):
            hidden.add("home")  # сушилка не подключена к Домботу или сервер ещё не ответил
        if not getattr(self, "downloads", None):
            hidden.add("steam")  # Steam ничего не качает
        rows = getattr(self, "rows", {})
        for f in list(self.sec.values()) + list(rows):
            f.pack_forget()
            f.grid_forget()
        # карточки сверху вниз; в строке первая тянется, остальные справа (первая упакованная — крайняя справа)
        blocks = []
        for key, _ in SECTIONS:
            if key in hidden:
                continue
            frame, keys = next(((fr, ks) for fr, ks in rows.items() if key in ks), (None, None))
            if not frame:
                blocks.append(self.sec[key])
                continue
            if frame not in blocks:
                blocks.append(frame)
            vis = [k for k in keys if k not in hidden]
            f = self.sec[key]
            if keys == ROWS[1]:
                i, n = vis.index(key), max(len(vis), 2)
                f.grid(row=0, column=i, sticky="ew", padx=(GAP * i // n, GAP * (n - 1 - i) // n))
                for c in range(len(keys)):
                    frame.columnconfigure(c, weight=c < n, uniform="half" if c < n else "")
                if key == "steam":  # втроём мельче, чтобы окно не становилось шире
                    self.steam_l.config(font=("Segoe UI", 8 if n > 2 else 10))
            elif key == keys[0]:
                f.pack(side="left", fill="x", expand=True)
            else:
                alone = keys[0] not in vis
                f.pack(side="right", fill="x" if alone else None, expand=alone,
                       padx=(GAP, 0) if vis.index(key) else 0)
        for i, f in enumerate(blocks):
            f.pack(fill="x", pady=(GAP if i else 0, 0))

    def fit_window(self):
        """Окно по размеру содержимого (пока открыта страница, размер закреплён)."""
        w, h = self.frame.winfo_reqwidth(), self.frame.winfo_reqheight()
        if not self.page and w > 10:
            self.root.geometry(f"{w}x{h}")

    # ----- скруглённые углы окна (регион окна; Windows 10 сама не скругляет)
    def round_corners(self, e=None):
        if e is not None and e.widget is not self.root:
            return
        w, h = self.root.winfo_width(), self.root.winfo_height()
        if (w, h) == getattr(self, "_rgn_size", None) or w < 10:
            return
        self._rgn_size = (w, h)
        try:
            u, g = ctypes.windll.user32, ctypes.windll.gdi32
            u.GetParent.restype = ctypes.c_void_p
            g.CreateRoundRectRgn.restype = ctypes.c_void_p
            u.SetWindowRgn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool]
            hwnd = u.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            u.SetWindowRgn(hwnd, g.CreateRoundRectRgn(0, 0, w + 1, h + 1, 2 * RADIUS, 2 * RADIUS), True)
        except Exception:
            log.exception("round corners")

    # ----- перетаскивание / клики
    def bind_drag(self, w, click=None):
        w.bind("<ButtonPress-1>", self.press)
        w.bind("<B1-Motion>", self.drag)
        w.bind("<ButtonRelease-1>", lambda e: self.release(e, click if click else self.default_click(w)))
        w.bind("<Button-3>", lambda e: self.menu(e))

    def default_click(self, w):
        return self.open_site if w in self.server_widgets else None

    def press(self, e):
        self.dx, self.dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()
        self.px, self.py, self.moved = e.x_root, e.y_root, False
        self.press_x = e.x
        self.tip.hide()

    def drag(self, e):
        if not self.moved and abs(e.x_root - self.px) < CLICK_PX and abs(e.y_root - self.py) < CLICK_PX:
            return
        self.moved = True
        self.root.geometry(f"+{e.x_root - self.dx}+{e.y_root - self.dy}")

    def release(self, e, click):
        if self.moved:
            self.pc["pos"] = [self.root.winfo_x(), self.root.winfo_y()]
            self.main_pos = tuple(self.pc["pos"])
            save_panel(self.pc)
        elif click:
            click()

    def open_site(self):
        webbrowser.open(self.base + "/server")

    # ----- меню
    def menu(self, e):
        m = tk.Menu(self.root, tearoff=0)
        dev = self.audio_seg(e.x) if e.widget is self.audio_cv else None
        if dev:
            m.add_command(label=dev["name"], state="disabled")
            icons = tk.Menu(m, tearoff=0)
            for g, name in ICON_CHOICES:
                icons.add_command(label=name, command=lambda g=g: self.set_icon(dev["id"], g))
            icons.add_separator()
            icons.add_command(label="Автоматически", command=lambda: self.set_icon(dev["id"], None))
            m.add_cascade(label="Иконка", menu=icons)
            m.add_command(label="Скрыть кнопку", command=lambda: self.toggle_dev(dev["id"]))
            m.add_separator()
        if self.devices:
            devs = tk.Menu(m, tearoff=0)
            hidden = set(self.pc.get("audio_hidden", []))
            for d in self.devices:
                v = tk.BooleanVar(value=d["id"] not in hidden)
                devs.add_checkbutton(label=d["name"], variable=v, command=lambda i=d["id"]: self.toggle_dev(i))
                devs._vars = getattr(devs, "_vars", []) + [v]
            m.add_cascade(label="Кнопки звука", menu=devs)
        secs = tk.Menu(m, tearoff=0)
        hidden = set(self.pc.get("hidden_sections", []))
        for key, name in SECTIONS:
            v = tk.BooleanVar(value=key not in hidden)
            secs.add_checkbutton(label=name, variable=v, command=lambda k=key: self.toggle_section(k))
            secs._vars = getattr(secs, "_vars", []) + [v]
        m.add_cascade(label="Разделы", menu=secs)
        top = tk.BooleanVar(value=bool(self.pc.get("topmost")))
        m.add_checkbutton(label="Поверх всех окон", variable=top, command=lambda: self.set_topmost(top.get()))
        m._top = top
        m.add_separator()
        m.add_command(label="Обновить", command=self.refresh_all)
        m.add_command(label="Сайт сервера", command=self.open_site)
        m.add_command(label="Параметры звука…", command=lambda: subprocess.Popen(["control.exe", "mmsys.cpl"]))
        m.add_separator()
        m.add_command(label="Закрыть", command=self.close)
        m.tk_popup(e.x_root, e.y_root)

    def toggle_section(self, key):
        h = set(self.pc.get("hidden_sections", []))
        h.symmetric_difference_update({key})
        if len(h) == len(SECTIONS):  # хоть что-то должно остаться
            return
        self.pc["hidden_sections"] = sorted(h)
        save_panel(self.pc)
        self.layout()

    def toggle_dev(self, did):
        h = set(self.pc.get("audio_hidden", []))
        h.symmetric_difference_update({did})
        self.pc["audio_hidden"] = sorted(h)
        save_panel(self.pc)
        self.audio_sig = None
        self.audio_tick(once=True)

    def set_icon(self, did, glyph):
        icons = self.pc.setdefault("audio_icons", {})
        if glyph:
            icons[did] = "%04X" % ord(glyph)
        else:
            icons.pop(did, None)
        save_panel(self.pc)
        self.audio_sig = None
        self.audio_tick(once=True)

    def set_topmost(self, on):
        self.pc["topmost"] = on
        save_panel(self.pc)
        self.root.attributes("-topmost", on)

    def refresh_all(self):
        self.refresh_server()
        self.audio_sig = None
        self.audio_tick(once=True)

    def close(self):
        self.user_exit = True
        self.root.destroy()

    # ----- «приклеить» к рабочему столу: переживает Win+D, нет в Alt+Tab (как AudioSwitchWidget)
    def attach_to_desktop(self):
        try:
            u = ctypes.windll.user32
            u.GetParent.restype = ctypes.c_void_p
            u.FindWindowW.restype = ctypes.c_void_p
            u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
            hwnd = u.GetParent(self.root.winfo_id()) or self.root.winfo_id()
            progman = u.FindWindowW("Progman", None)
            if progman:
                u.SetWindowLongPtrW(hwnd, -8, progman)  # GWLP_HWNDPARENT
            else:
                self.root.after(1000, self.attach_to_desktop)
        except Exception:
            log.exception("attach to desktop")

    # ----- не вылезать за край монитора (панель растёт, когда приходят данные)
    def keep_on_screen(self, e=None):
        if e is not None and e.widget is not self.root:
            return
        try:
            class MI(Structure):
                _fields_ = [("cb", DWORD), ("mon", ctypes.wintypes.RECT), ("work", ctypes.wintypes.RECT),
                            ("flags", DWORD)]
            u = ctypes.windll.user32
            u.MonitorFromPoint.restype = ctypes.c_void_p
            u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            x, y = self.root.winfo_x(), self.root.winfo_y()
            w, h = self.root.winfo_width(), self.root.winfo_height()
            mon = u.MonitorFromPoint(ctypes.wintypes.POINT(x + w // 2, y + 10), 2)  # MONITOR_DEFAULTTONEAREST
            mi = MI()
            mi.cb = ctypes.sizeof(MI)
            if not u.GetMonitorInfoW(mon, byref(mi)):
                return
            wa = mi.work
            nx = min(max(x, wa.left), wa.right - w)
            ny = min(max(y, wa.top), wa.bottom - h)
            if (nx, ny) != (x, y):
                self.root.geometry(f"+{nx}+{ny}")
        except Exception:
            log.exception("keep on screen")

    # ----- очередь от потоков
    def poll(self):
        for c in self.cards:
            c.fit()
        try:
            while True:
                kind, data = self.q.get_nowait()
                try:
                    getattr(self, "show_" + kind)(data)
                except Exception:
                    log.exception("show %s", kind)
        except queue.Empty:
            pass
        self.root.after(300, self.poll)

    # ----- сервер
    def refresh_server(self):
        threading.Thread(target=self._load_server, daemon=True).start()

    def _load_server(self):
        server.reload_cfg(self)
        s, info = server.fetch(self.cfg)
        try:
            since = self.guard.update(s is not None)
            if s is None and since:
                info += "\nс " + datetime.datetime.fromtimestamp(since).strftime("%H:%M")
        except Exception:
            log.exception("guard")
        self.q.put(("server", (s, info)))

    def show_server(self, data):
        s, info = data
        try:
            if s is None:
                self.dot.config(fg=MUTED)
                self.l1.config(text="—")
                self.l2.config(text=info)
                self.l3.config(text="")
                self.l3.pack_forget()
            else:
                self.base = info
                b = s.get("battery")
                self.dot.config(fg=OK if s["ok"] else BAD)
                if b:
                    self.l1.config(text=f"🔋 {b['capacity']} %  🌡 {b['temp'] / 10:.1f}°")
                    summ = s.get("summary", {})
                    self.l2.config(text=f"{summ.get('charge', '')} · ⏱ {summ.get('uptime', '')}\n"
                                        f"🧠 память {s.get('mem_used_pct', '?')} % · "
                                        f"{s['mem_avail_kb'] // 1024} МБ своб.")
                else:
                    self.l1.config(text="нет данных")
                    self.l2.config(text="")
                self.l3.config(text="\n".join("⚠ " + p for p in s["problems"]))
                if s["problems"]:
                    self.l3.pack(fill="x")
                else:
                    self.l3.pack_forget()
        except Exception:
            log.exception("bad status data")
            self.l1.config(text="—")
            self.l2.config(text="непонятный ответ сервера")
        if getattr(self, "_after", None):
            self.root.after_cancel(self._after)
        self._after = self.root.after(server.REFRESH_MS, self.refresh_server)

    # ----- звук: опрос раз в 2 с (дёшево), перерисовка только при изменениях
    def audio_tick(self, once=False):
        if self.audio:
            try:
                self.devices = self.audio.devices()
            except Exception:
                log.exception("audio devices")
                self.devices = []
            hidden = set(self.pc.get("audio_hidden", []))
            icons = self.pc.get("audio_icons", {})
            vis = [d for d in self.devices if d["id"] not in hidden]
            sig = tuple((d["id"], d["default"], icons.get(d["id"])) for d in vis)
            if sig != self.audio_sig:
                self.audio_sig = sig
                self.audio_vis, self.audio_icons = vis, icons
                self.draw_audio()
        if not once:
            self.root.after(2000, self.audio_tick)

    def draw_audio(self):
        """Одна скруглённая рамка на всю ширину, внутри кнопки встык, между ними прямые линии.
        Выбранная — белая (крайняя повторяет скругление рамки), под курсором — подсветка."""
        cv, vis = self.audio_cv, self.audio_vis
        cv.delete("all")
        W, H, r = cv.winfo_width(), AUDIO_H, AUDIO_R
        if W < 10:
            return
        cv.create_polygon(rr_points(0, 0, W - 1, H - 1, r, r, r, r), fill=AUDIO_BG, outline="")
        if not vis:
            cv.create_text(W / 2, H / 2, text="нет устройств" if not self.devices else "все кнопки скрыты",
                           fill=MUTED, font=("Segoe UI", 9))
            return
        n = len(vis)
        sw_ = W / n
        for i, d in enumerate(vis):
            x1, x2 = round(i * sw_), round((i + 1) * sw_) - 1
            rl, rr = (r if i == 0 else 0), (r if i == n - 1 else 0)
            act, hot = d["default"], i == self.audio_hot
            if act or hot:
                cv.create_polygon(rr_points(x1, 0, x2, H - 1, rl, rr, rr, rl),
                                  fill=BTN_ACTIVE if act else BTN_HOVER, outline="")
            g = chr(int(self.audio_icons[d["id"]], 16)) if d["id"] in self.audio_icons else Audio.auto_icon(d)
            cv.create_text((x1 + x2) / 2, H / 2, text=g, font=ICON_FONT, fill=BG if act else FG)
        for i in range(1, n):
            x = round(i * sw_)
            if not (vis[i]["default"] or vis[i - 1]["default"]):
                cv.create_line(x, 0, x, H, fill=AUDIO_LINE)

    def audio_seg(self, x):
        if not self.audio_vis:
            return None
        i = int(x / (self.audio_cv.winfo_width() / len(self.audio_vis)))
        return self.audio_vis[min(max(i, 0), len(self.audio_vis) - 1)]

    def audio_hover(self, e):
        d = self.audio_seg(e.x) if e is not None else None
        i = self.audio_vis.index(d) if d else None
        if i != self.audio_hot:
            self.audio_hot = i
            self.draw_audio()
            self.tip.hide()
            if d:
                self.tip.schedule(d["name"], self.audio_cv)

    def audio_click(self):
        d = self.audio_seg(self.press_x)
        if d and not d["default"]:
            self.switch_audio(d["id"])

    def switch_audio(self, did):
        try:
            Audio.set_default(did)
        except Exception:
            log.exception("set default audio")
        self.audio_sig = None
        self.audio_tick(once=True)

    # ----- мышь
    def show_mouse(self, s):
        if isinstance(s, dict):
            s = dict(s, ts=time.time())
            self.mouse_last = s
            self.pc["mouse_last"] = s
            save_panel(self.pc)
            s = "ok"
        self.mouse_state = s
        self.draw_mouse()

    def mouse_stale(self):
        m = self.mouse_last
        return not m or time.time() - m.get("ts", 0) > MOUSE_STALE_H * 3600

    def draw_mouse(self):
        s, m = self.mouse_state, self.mouse_last
        if s == "nohid":
            self.mouse_l.config(text="🖱 нет модуля hidapi", fg=MUTED)
        elif s is None:
            self.mouse_l.config(text="🖱 —", fg=MUTED)
        elif m:
            p = m["pct"]
            self.mouse_l.config(text=f"🖱 {p} %" + (" ⚡" if m["charging"] else ""),
                                fg=MUTED if self.mouse_stale() else charge_color(p))
        else:
            self.mouse_l.config(text="🖱 ?", fg=MUTED)

    def mouse_tick(self):
        self.draw_mouse()  # отчёт мог устареть, пока мышь молчит
        self.root.after(60_000, self.mouse_tick)

    def mouse_tip(self):
        m = self.mouse_last
        if self.mouse_state is None:
            head = "Адаптер мыши не найден"
        elif not m:
            return "Мышь ещё не присылала заряд"
        else:
            head = None
        if not m:
            return head
        ago = (time.time() - m.get("ts", 0)) / 60
        ago = f"{int(ago)} мин" if ago < 60 else f"{int(ago // 60)} ч" if ago < 48 * 60 else f"{int(ago // 1440)} дн"
        when = datetime.datetime.fromtimestamp(m.get("ts", 0)).strftime("%d.%m %H:%M")
        out = [f"🖱  Мышь · {m['pct']} %\n{m['mv'] / 1000:.2f} В · " + ("на станции ⚡" if m["charging"] else "не на станции"),
               f"~последний отчёт {when} ({ago} назад)"
               + ("\nстарше суток: мышь шлёт заряд, только когда он меняется" if self.mouse_stale() else "")]
        if head:
            out.insert(0, head)
        return "\n\n".join(out)

    # ----- таймер, будильник, буфер обмена, передача
    TOOLS = (("\uE916", pages.TimerPage), ("\uEA8F", pages.AlarmPage), ("\uE77F", pages.ClipPage),
             ("\uE8AB", pages.SharePage))

    def draw_tools(self):
        """Кнопки в одной рамке; у идущего таймера — остаток, у будильника — ближайшее время."""
        cv, W, H, r = self.tools_cv, self.tools_cv.winfo_width(), TOOLS_H, AUDIO_R
        t, a = self.clocks.nearest_timer(), self.clocks.nearest_alarm()
        texts = (clock.fmt_left(self.clocks.left(t)) if t else "", a["time"] if a else "", "", "")
        n = len(self.TOOLS)
        sig = (W, texts, bool(t and "left" in t), self.tools_hot)
        if W < 10 or sig == self.tools_sig:
            return
        self.tools_sig = sig
        cv.delete("all")
        cv.create_polygon(rr_points(0, 0, W - 1, H - 1, r, r, r, r), fill=AUDIO_BG, outline="")
        for i, (glyph, _) in enumerate(self.TOOLS):
            x1, x2 = round(i * W / n), round((i + 1) * W / n) - 1
            if i == self.tools_hot:
                rl, rr = (r if i == 0 else 0), (r if i == n - 1 else 0)
                cv.create_polygon(rr_points(x1, 0, x2, H - 1, rl, rr, rr, rl), fill=BTN_HOVER, outline="")
            if i:
                cv.create_line(x1, 0, x1, H, fill=AUDIO_LINE)
            cx = (x1 + x2) / 2
            if texts[i]:
                paused = i == 0 and "left" in t
                cv.create_text(x1 + 13, H / 2, text=glyph, font=(ICON_FONT[0], 11), fill=MUTED if paused else OK)
                cv.create_text(x1 + 23, H / 2, text=texts[i], anchor="w", font=("Segoe UI", 9, "bold"),
                               fill=MUTED if paused else FG)
            else:
                cv.create_text(cx, H / 2, text=glyph, font=(ICON_FONT[0], 11), fill=FG)

    def tools_seg(self, x):
        n = len(self.TOOLS)
        return min(max(int(x * n / max(self.tools_cv.winfo_width(), 1)), 0), n - 1)

    def tools_hover(self, e):
        i = self.tools_seg(e.x) if e is not None else None
        if i != self.tools_hot:
            self.tools_hot = i
            self.draw_tools()
            self.tip.hide()
            if i is not None and not self.sliding:
                self.tip.schedule((pages.now_hint(self.clocks) + ("Буфер обмена: последние тексты",
                                                                    "Передача: телефон и телевизор"))[i], self.tools_cv)

    def tools_click(self):
        self.open_page(self.TOOLS[self.tools_seg(self.press_x)][1])

    # ----- страницы: выезжают справа в том же окне, «Назад» — обратно
    def open_page(self, cls):
        if self.page or self.sliding:
            return
        self.tip.hide()
        r = self.root
        w, h = max(r.winfo_width(), PAGE_MIN[0]), max(r.winfo_height(), PAGE_MIN[1])
        self.main_pos = (r.winfo_x(), r.winfo_y())
        self.page = cls(self)
        # на время страницы размер окна закреплён, а содержимое ставится по координатам
        r.geometry(f"{w}x{h}")
        self.frame.place_configure(width=w)
        self.page.frame.place(x=w, y=0, width=w, height=h)
        r.update_idletasks()
        r.focus_force()
        self.slide(self.frame, self.page.frame, w, 0, 1, self.page.focus)

    def close_page(self):
        if not self.page or self.sliding:
            return
        self.tip.hide()
        self.root.focus_set()
        self.slide(self.frame, self.page.frame, self.root.winfo_width(), 1, 0, self.page_closed)

    def page_closed(self):
        self.page.frame.destroy()
        self.page = None
        self.frame.place_configure(x=0, width="")
        self.fit_window()  # размер снова по содержимому
        if self.main_pos != (self.root.winfo_x(), self.root.winfo_y()):  # окно подрастало под страницу
            self.root.geometry("+%d+%d" % self.main_pos)
        self.tools_hot = None
        self.draw_tools()

    def slide(self, left, right, w, a, b, done):
        """Перелистывание двух рамок шириной w, лежащих рядом: из положения a в b (0 — видна левая,
        1 — правая) с замедлением к концу. Так открываются страницы и меняются вкладки на них."""
        self.sliding, t0 = True, time.perf_counter()

        def step():
            k = min((time.perf_counter() - t0) / SLIDE_S, 1)
            x = round(w * (a + (b - a) * (1 - (1 - k) ** 3)))
            left.place_configure(x=-x)
            right.place_configure(x=w - x)
            if k < 1:
                self.root.after(8, step)
            else:
                self.sliding = False
                done()
        step()

    def clock_tick(self):
        try:
            events = self.clocks.due()
            if events:
                self.ring.add(events)
            self.draw_tools()
            if self.page:
                if events and isinstance(self.page, (pages.TimerPage, pages.AlarmPage)):
                    self.page.refresh()
                self.page.tick()
        except Exception:
            log.exception("clock tick")
        self.root.after(500, self.clock_tick)

    # ----- передача (panel/share.py)
    def show_share(self, e):
        page = self.page if isinstance(self.page, pages.SharePage) else None
        if e["kind"] in ("busy", "done", "error", "screen"):
            self.share_note = (e["kind"], e["text"])
            if page:
                page.show_note(self.share_note)
                if e.get("tv"):
                    page.show_tv(e["tv"])
            elif e["kind"] != "busy":  # отправляли из Проводника или страницу уже закрыли
                self.toast.add(e)
        else:
            self.toast.add(e)

    def show_tv(self, st):
        if isinstance(self.page, pages.SharePage):
            self.page.show_tv(st)

    def clip_tick(self):
        try:
            # раздел скрыт — буфер не читаем совсем
            if "tools" not in self.pc.get("hidden_sections", []) and self.clips.poll() \
                    and isinstance(self.page, pages.ClipPage):
                self.page.refresh()
        except Exception:
            log.exception("clipboard")
        self.root.after(500, self.clip_tick)

    # ----- погода
    def weather_place(self):
        w = self.pc.get("weather") or {}
        return (w.get("city", ""), w["lat"], w["lon"]) if "lat" in w and "lon" in w else None

    def show_weather(self, w):
        had = bool(self.weather)
        self.weather = w
        self.draw_weather()
        if isinstance(self.page, pages.WeatherPage):
            self.page.refresh()
        if had != bool(w):
            self.layout()

    def draw_weather(self):
        """Погода сейчас: значок, градусы и «ощущается» (если влезает); по часам и дням — на странице
        (pages.WeatherPage)."""
        cv, w = self.weather_cv, self.weather
        cv.delete("all")
        W, H = cv.winfo_width(), WEATHER_H
        if W < 10 or not w:
            return
        cv.create_polygon(rr_points(0, 0, W - 1, H - 1, AUDIO_R, AUDIO_R, AUDIO_R, AUDIO_R),
                          fill=BTN_HOVER if self.weather_hot else CARD, outline="")
        cv.create_text(22, H / 2, text=weather.icon(w["code"], w["day"]), fill=FG, font=("Segoe UI Emoji", 15))
        x = 42
        temp = cv.create_text(x, H / 2, text=weather.deg(w["temp"]), anchor="w", fill=FG, font=("Segoe UI", 14, "bold"))
        sub = cv.create_text(x, 32, text=f"ощущ. {weather.deg(w['feels'])}", anchor="w", fill=MUTED, font=("Segoe UI", 8))
        if cv.bbox(sub)[2] <= W - 6:
            cv.coords(temp, x, 15)
        else:
            cv.delete(sub)

    def weather_hover(self, on):
        self.weather_hot = on
        self.draw_weather()
        self.tip.hide()
        if on and self.weather and not self.sliding:
            self.tip.schedule(weather.tip(self.weather, self.weather.get("city", "")), self.weather_cv)

    # ----- умный дом (panel/home.py)
    def show_home(self, st):
        had = home.shown(self.home_st)
        self.home_st = st
        self.draw_home()
        if isinstance(self.page, home.HomePage):
            self.page.show()
        if had != home.shown(st):
            self.layout()

    def draw_home(self):
        home.draw_card(self.home_cv, self.home_st, self.home_hot, WEATHER_H, AUDIO_R)

    def home_hover(self, on):
        self.home_hot = on
        self.draw_home()
        self.tip.hide()
        if on and home.shown(self.home_st) and not self.sliding:
            self.tip.schedule(home.tip(self.home_st), self.home_cv)

    # ----- загрузки Steam
    def show_steam(self, downloads):
        had = bool(self.downloads)
        self.downloads = downloads
        if downloads:
            d = downloads[0]
            if d["paused"]:
                txt, fg = "⏸ Steam", MUTED
            elif d["step"] == "install":
                txt, fg = "⚙ Steam", FG
            else:
                pct = f"{d['done'] * 100 // d['total']} %" if d["total"] else "…"
                spd = f"\n{steam.fmt_bytes(d['speed'])}/с" if d.get("speed") else ""
                txt, fg = f"⬇ {pct}{spd}", OK
            self.steam_l.config(text=txt + (f" +{len(downloads) - 1}" if len(downloads) > 1 else ""), fg=fg)
        if had != bool(downloads):
            self.layout()

    def steam_tip(self):
        if not self.downloads:
            return None
        out = ["⬇  Загрузки Steam"]
        for d in self.downloads:
            state = "пауза" if d["paused"] else "установка" if d["step"] == "install" else \
                "скачивается" if d["step"] == "download" else "в очереди"
            size = f"{steam.fmt_bytes(d['done'])} из {steam.fmt_bytes(d['total'])}" if d["total"] else ""
            spd = f" · {steam.fmt_bytes(d['speed'])}/с" if d.get("speed") and not d["paused"] else ""
            out.append(f"{d['name']}\n{state}" + (f" · {size}{spd}" if size else ""))
        out.append("~клик — загрузки в Steam")
        return "\n\n".join(out)

    def open_steam(self):
        try:
            os.startfile("steam://open/downloads")
        except OSError:
            log.exception("open steam")

    # ----- геймпад
    def show_pad(self, pads):
        had = bool(self.pads)
        self.pads = pads
        if pads:
            p = pads[0]
            pct = p["pct"]
            self.pad_l.config(text=f"🎮 {'~' if p.get('approx') else ''}{pct} %" + (" ⚡" if p.get("charging") else ""),
                              fg=charge_color(pct))
        if had != bool(pads):
            self.layout()

    def pad_tip(self):
        return "🎮  Геймпад\n\n" + "\n".join(f"{p['name']}: {'~' if p.get('approx') else ''}{p['pct']} %"
                                           + (" ⚡ заряжается" if p.get("charging") else "") for p in self.pads)

    # ----- Claude: две полосы загрузки
    def show_claude(self, r):
        self.claude_last = r
        err, known = str(r.get("error") or ""), "session_utilization" in r
        if err and not (known and claude.quiet(err)):
            at = datetime.datetime.fromtimestamp(r.get("next") or time.time()).strftime("%H:%M")
            self.claude_err.config(text="✳ Claude: " + (f"жду ответа, повтор в {at}" if claude.quiet(err) else err))
            self.claude_err.pack(fill="x")
        else:
            self.claude_err.pack_forget()
        if not known:
            return
        for key, fmt in (("session", "%H:%M"), ("weekly", "%d.%m %H:%M")):
            b = self.bars[key]
            pct = round(r.get(key + "_utilization", 0) * 100)
            reset = r.get(key + "_reset")
            b["val"] = pct
            b["pct"].config(text=f"{pct} %", fg=self.claude_color(pct))
            b["reset"].config(text=("до " + datetime.datetime.fromtimestamp(reset).strftime(fmt)) if reset else "")
            if not b["row"].winfo_ismapped():
                b["row"].pack(fill="x", pady=(0 if key == "session" else 4, 1))
                b["cv"].pack(fill="x")
            self.draw_bar(key)

    def claude_color(self, pct):
        """Старые числа — тусклые, как заряд мыши."""
        return MUTED if time.time() - self.claude_last.get("ts", 0) > claude.STALE else level_color(pct)

    def claude_tip(self):
        r = self.claude_last
        if "ts" not in r:
            return None
        hm = lambda t, f="%H:%M": datetime.datetime.fromtimestamp(t).strftime(f)  # noqa: E731
        rows = [f"{name}: {round(r[k + '_utilization'] * 100)} %" + (f" · сброс {hm(r[k + '_reset'], f)}" if r[k + "_reset"] else "")
                for k, name, f in (("session", "5 часов", "%H:%M"), ("weekly", "неделя", "%d.%m %H:%M"))]
        old = f"~данные на {hm(r['ts'])}, следующий запрос в {hm(r['next'])}"
        if r.get("error"):
            old += "\nв последний раз сервер не ответил: " + ("слишком частые запросы" if "ate limit" in r["error"] else r["error"])
        return "✳  Лимиты Claude\n" + "\n".join(rows) + "\n\n" + old

    def draw_bar(self, key):
        b = self.bars[key]
        cv = b["cv"]
        cv.delete("all")
        W, H = cv.winfo_width(), BAR_H
        if W < 10 or b["val"] is None:
            return
        r = H // 2
        cv.create_polygon(rr_points(0, 0, W - 1, H - 1, r, r, r, r), fill=BAR_TRACK, outline="")
        fw = round((W - 1) * min(max(b["val"], 0), 100) / 100)
        if fw > 0:
            rf = min(r, fw // 2)
            cv.create_polygon(rr_points(0, 0, max(fw, 2 * rf), H - 1, rf, rf, rf, rf),
                              fill=self.claude_color(b["val"]), outline="")

    def run(self):
        self.root.mainloop()
        return self.user_exit


def single_instance():
    k = ctypes.windll.kernel32
    single_instance.handle = k.CreateMutexW(None, False, "Local\\desk-panel-widget")
    return k.GetLastError() != 183


def watchdog():
    if not single_instance():
        return
    log.info("panel watchdog start")
    starts = []
    while True:
        now = time.time()
        starts = [t for t in starts if now - t < 600] + [now]
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--child"])
        code = p.wait()
        if code == 0:
            log.info("panel closed by user, watchdog stop")
            return
        starts = [t for t in starts if time.time() - t < 600]  # частые падения — за последние 10 мин
        delay = 5 if len(starts) < 5 else 300
        log.error("panel died, exit code %s; restart in %s s", code, delay)
        time.sleep(delay)


if __name__ == "__main__":
    if "--child" in sys.argv:
        setup_log("panel")
        log.info("panel start")
        closed_by_user = Panel().run()
        log.info("panel exit (user=%s)", closed_by_user)
        # окно могло исчезнуть вместе с Проводником (владелец — рабочий стол) — тогда пусть сторож перезапустит
        sys.exit(0 if closed_by_user else 3)
    else:
        setup_log("panel-watch")
        watchdog()
