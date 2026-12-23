"""Умный дом: сушилка воздуха (и следующие устройства) — карточка на главной и страница с управлением.
С самими устройствами говорит домашний сервер (/api/dev/dryer), здесь — только опрос и кнопки.
Телевизор — в «Передаче» (pages.SharePage), вместе с трансляцией экрана."""
import json
import threading
import time
import tkinter as tk

from . import icons
from .common import BAD, BG, BTN_HOVER, CARD, FG, MUTED, OK, log
from .pages import FB, FBIG, FS, Page, button, on_click
from .share import ShareError
from .ui import Box, Segments, rr_points

POLL_S, PAGE_S = 60, 5               # как часто спрашивать: всегда и пока открыта страница
ON = "#2f6b45"                       # включённое или выбранное
SMALL = ("Segoe UI", 8)
ICONS = {"auto": ("auto", "Авто: держит нужную влажность"), "continuities": ("shirt", "Сушка белья: сушит без остановки"),
         "sleep": ("moon", "Сон"), "low": ("fan1", "Вентилятор: тихо"), "high": ("fan2", "Вентилятор: сильно")}


class Home:
    """Опрос и команды; новое состояние приходит в очередь Панели как ("home", состояние)."""

    def __init__(self, share, put):
        self.share, self.put = share, put
        self.state, self.at, self.busy, self.error = None, 0, 0, ""

    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            if self.share.ready and not self.busy and time.time() - self.at >= POLL_S - 1:
                self.ask()
            time.sleep(5)

    def ask(self, role=None, value=None):
        """Спросить состояние или сначала поменять настройку. Звать из потока."""
        self.busy += 1
        try:
            if role:
                data = json.dumps({"set": role, "value": value}).encode()
                r = self.share.call("/api/dev/dryer", data=data, timeout=45, headers={"Content-Type": "application/json"})
            else:
                r = self.share.call("/api/dev/dryer", timeout=20)
            self.state, self.error = r["state"], r.get("error") or ""
        except ShareError as e:
            if self.state:               # сервер молчит: карточка остаётся, но говорит об этом
                self.state = {**self.state, "ok": False, "error": str(e)}
            self.error = str(e) if role else ""
        except Exception:
            log.exception("home")
        self.busy -= 1
        self.at = time.time()
        self.put(("home", self.state))

    def run(self, *what):
        threading.Thread(target=self.ask, args=what, daemon=True).start()


def shown(st):
    """Есть ли что показывать: сушилка подключена к Домботу."""
    return bool(st and st.get("ready"))


def look(st):
    """(цвет капли, влажность, температура) для карточки и страницы."""
    if not st["ok"]:
        return MUTED, "—", ""
    return (BAD if st["full"] or st["faults"] else OK if st["on"] else MUTED,
            f"{st['hum']:g} %" if st["hum"] is not None else "—", f"{st['temp']:g}°" if st["temp"] is not None else "")


def trouble(st):
    return st["error"] if not st["ok"] else "Бак полон или вынут" if st["full"] else ", ".join(st["faults"])


def tip(st):
    head = "💧  Сушилка" + ("" if not st["ok"] else " · работает" if st["on"] else " · выключена")
    if st["ok"]:
        head += f"\nВ комнате: влажность {look(st)[1]}" + (f", {look(st)[2]}C" if look(st)[2] else "")
    return "\n\n".join(filter(None, [head, trouble(st), "~клик — управление"]))


def draw_card(cv, st, hot, height, radius):
    """Карточка на главной: капля (зелёная — сушит, серая — выключена, красная — полный бак), влажность и температура."""
    cv.delete("all")
    w = cv.winfo_width()
    if w < 10 or not shown(st):
        return
    cv.create_polygon(rr_points(0, 0, w - 1, height - 1, radius, radius, radius, radius), fill=BTN_HOVER if hot else CARD, outline="")
    color, hum, temp = look(st)
    wide, bad = w >= 100, "нет связи" if not st["ok"] else "полный бак" if st["full"] else "ошибка" if st["faults"] else ""
    icon_x, x, y = 18 if wide else 13, 34 if wide else 25, 15 if bad or not wide else height / 2
    cv.create_text(icon_x, height / 2, text="💧", fill=color, font=("Segoe UI Emoji", 15 if wide else 11))
    main = cv.create_text(x, y, text=hum, anchor="w", fill=FG if st["ok"] else MUTED, font=("Segoe UI", 14 if wide else 12, "bold"))
    if wide:
        cv.create_text(cv.bbox(main)[2] + 5, y, text=temp, anchor="w", fill=FG, font=("Segoe UI", 14))
    if bad or not wide:          # втроём с погодой и Steam места мало: температура — второй строкой
        cv.create_text(x, 32, text=bad or temp, anchor="w", fill=BAD if color == BAD else MUTED, font=SMALL)


class Icons(Segments):
    """Переключатель из значков, встык в одной рамке; что значит значок — в подсказке. options — (значение, значок, подсказка)."""
    fill = CARD

    def __init__(self, page, parent, options, now, send):
        super().__init__(parent, [(v, icon, ON) for v, icon, _ in options], now, None, height=34)
        self.tip, self.names = page.panel.tip, {v: name for v, _, name in options}
        on_click(self, lambda: send(self.at(self._at[0] - self.winfo_rootx()), self))

    def label(self, x, y, text, color):
        self.create_image(x, y, image=icons.image(text, color))

    def over(self, value):
        if value != self.hot:
            self.tip.hide()
            if value is not None:
                self.tip.schedule(self.names[value], self)
        super().over(value)


class HomePage(Page):
    """Умный дом: пока одна сушилка — состояние и включение, нужная влажность, режим, вентилятор, блокировка. Таймер — на сайте."""
    title = "🔌  Умный дом"

    def build(self):
        self.home, self.said, self.drawn = self.panel.home, None, None
        self.wait_l = tk.Label(self.head, text="", bg=BG, fg=MUTED, font=FS)
        self.wait_l.pack(side="right")

    def tick(self):
        h = self.home
        if not h.busy and time.time() - h.at > PAGE_S:
            h.run()

    def send(self, role, value):
        self.wait_l.config(text="…")
        self.home.run(role, value)

    def show(self):
        """Пришло новое состояние; перерисовать, только если что-то изменилось, — иначе опрос съест нажатие."""
        self.wait_l.config(text="…" if self.home.busy else "")
        if (self.home.state, self.home.error) != self.drawn:
            self.refresh()

    def fill(self):
        st, err = self.drawn = self.home.state, self.home.error
        self.panel.tip.hide()            # подсказка могла остаться от значка, которого уже нет
        if not shown(st):
            return self.empty((st or {}).get("error") or "Спрашиваю сервер…")
        box = Box(self.body, pad=(10, 6))
        box.pack(fill="x", pady=(0, 6))
        color, hum, temp = look(st)
        tk.Label(box, text="💧", bg=CARD, fg=color, font=("Segoe UI Emoji", 15), padx=0).pack(side="left")
        tk.Label(box, text=hum, bg=CARD, fg=FG, font=("Segoe UI", 17, "bold"), padx=0).pack(side="left", padx=(6, 10))
        tk.Label(box, text=temp, bg=CARD, fg=FG, font=("Segoe UI", 17), padx=0).pack(side="left")
        if st["ok"]:
            self.toggle(box, "on", st["on"], "power", "Включить", "Выключить", BG).pack(side="right")
        bad = err or trouble(st)
        if bad:
            tk.Label(self.body, text=bad, bg=BG, fg=BAD, font=FS, justify="left", wraplength=250).pack(anchor="w", pady=(0, 6))
        if not st["ok"]:
            return
        self.steps(st)
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x")
        parts = [(len(st["modes"]), self.choice(row, "mode", st["modes"], st["mode"])),
                 (len(st["fans"]), self.choice(row, "fan", st["fans"], None if st["how"] else st["fan"]))]
        if st["lock"] is not None:
            parts.append((1, self.toggle(row, "lock", st["lock"], "lock", "Запереть кнопки на сушилке", "Отпереть кнопки на сушилке", CARD)))
        for i, (n, w) in enumerate(p for p in parts if p[0]):
            w.grid(row=0, column=i, sticky="ew", padx=(6 if i else 0, 0))
            row.columnconfigure(i, weight=n, minsize=n * 38)

    def choice(self, parent, role, options, now):
        """Выбор одного из нескольких; выбранное подсвечивается сразу, ответ сушилки приходит через секунду-две."""
        def send(value, w):
            if value != w.now:
                w.now = value
                w.draw()
                self.send(role, value)
        return Icons(self, parent, [(v, *ICONS.get(str(v).lower(), ("auto", t))) for v, t in options], now, send)

    def toggle(self, parent, role, on, icon, turn_on, turn_off, back):
        """Одна кнопка: горит — включено."""
        def send(value, w):
            w.now = None if w.now else value
            w.draw()
            self.send(role, "1" if w.now else "0")
        w = Icons(self, parent, [("1", icon, turn_off if on else turn_on)], "1" if on else None, send)
        w.fill = back
        w.config(width=44)
        return w

    def steps(self, st):
        """Нужная влажность: меньше и больше на шаг. В «Сушке белья» и «Сне» её задаёт сама сушилка, нажатие вернёт «Авто»."""
        values = [v for v, _ in st["targets"]]
        if not values:
            return
        f, now = Box(self.body, pad=(6, 3)), st["target"]
        f.pack(fill="x", pady=(0, 6))
        i = values.index(now) if now in values else 0
        for j, sign in ((i - 1, "−"), (i + 1, "+")):
            b = button(f, sign, lambda j=j: 0 <= j < len(values) and self.send("target", str(values[j])), font=FBIG, padx=20, pady=0)
            b.pack(side="left" if sign == "−" else "right")
        tk.Label(f, text="до —" if st["how"] else f"до {now} %", bg=CARD, fg=MUTED if st["how"] else FG, font=FB).pack(expand=True, fill="y")
