"""Умный дом: сушилка воздуха и робот-пылесос — карточка на главной и страница с управлением.
С самими устройствами говорит домашний сервер (/api/dev/dryer, /api/dev/vacuum), здесь — только опрос и кнопки.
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
DOES = {"start": "play", "pause": "pause", "stay": "stop", "home": "home"}      # кнопки пылесоса: какие сейчас нужны, решает сервер


class Home:
    """Опрос и команды; новое состояние приходит в очередь Панели как ("home", (сушилка, пылесос)). None — ещё не спрашивали."""

    def __init__(self, share, put):
        self.share, self.put = share, put
        self.dryer, self.vacuum, self.at, self.busy, self.error = None, None, 0, 0, ""

    @property
    def state(self):
        return self.dryer, self.vacuum

    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            if self.share.ready and not self.busy and time.time() - self.at >= POLL_S - 1:
                self.ask()
            time.sleep(5)

    def ask(self, name=None, role=None, value=None):
        """Спросить обо всём или поменять настройку у одного (name — dryer или vacuum). Звать из потока."""
        self.busy += 1
        for n in (name,) if name else ("dryer", "vacuum"):
            try:
                if role:
                    data = json.dumps({"set": role, "value": value}).encode()
                    r = self.share.call("/api/dev/" + n, data=data, timeout=45, headers={"Content-Type": "application/json"})
                else:
                    r = self.share.call("/api/dev/" + n, timeout=20)
                setattr(self, n, r["state"])
                self.error = r.get("error") or ""
            except ShareError as e:
                if getattr(self, n):         # сервер молчит: карточка остаётся, но говорит об этом
                    setattr(self, n, {**getattr(self, n), "ok": False, "error": str(e)})
                self.error = str(e) if role else ""
            except Exception:
                log.exception("home")
        self.busy -= 1
        self.at = time.time()
        self.put(("home", self.state))

    def run(self, *what):
        threading.Thread(target=self.ask, args=what, daemon=True).start()


def ready(st):
    """Подключено ли устройство к Домботу."""
    return bool(st and st.get("ready"))


def shown(state):
    """Есть ли что показывать: подключено хоть одно устройство."""
    return any(ready(st) for st in state or ())


def look(st):
    """(цвет капли, влажность, температура) для карточки и страницы."""
    if not st["ok"]:
        return MUTED, "—", ""
    return (BAD if st["full"] or st["faults"] else OK if st["on"] else MUTED,
            f"{st['hum']:g} %" if st["hum"] is not None else "—", f"{st['temp']:g}°" if st["temp"] is not None else "")


def trouble(st):
    return st["error"] if not st["ok"] else "Бак полон или вынут" if st["full"] else ", ".join(st["faults"])


def vac_look(st):
    """(цвет робота, что делает) для страницы и подсказки; красный — просит помощи."""
    if not st["ok"]:
        return MUTED, st["error"]
    if st["fault"] and not st["home"]:
        return BAD, st["fault"]
    return OK if st["clean"] else MUTED, f"Убирает {st['min']} мин" if st["clean"] and st["min"] else st["what"]


def tip(state):
    st, vac = state
    parts = []
    if ready(st):
        head = "💧  Сушилка" + ("" if not st["ok"] else " · работает" if st["on"] else " · выключена")
        if st["ok"]:
            head += f"\nВ комнате: влажность {look(st)[1]}" + (f", {look(st)[2]}C" if look(st)[2] else "")
        parts += [head, trouble(st)]
    if ready(vac):
        parts.append(f"🤖  {vac['name']}\n{vac_look(vac)[1]}" + (f"\nЗаряд {vac['batt']} %" if vac["ok"] else ""))
    return "\n\n".join(filter(None, [*parts, "~клик — управление"]))


def draw_card(cv, state, hot, height, radius):
    """Карточка на главной: капля (зелёная — сушит, серая — выключена, красная — полный бак), влажность и температура.
    О пылесосе здесь — только если просит помощи; сушилки нет — его робот и заряд."""
    cv.delete("all")
    w = cv.winfo_width()
    if w < 10 or not shown(state):
        return
    cv.create_polygon(rr_points(0, 0, w - 1, height - 1, radius, radius, radius, radius), fill=BTN_HOVER if hot else CARD, outline="")
    st, vac = state
    help_ = ready(vac) and vac_look(vac)[0] == BAD
    if ready(st):
        icon, (color, big, temp), alive = "💧", look(st), st["ok"]
        bad = "нет связи" if not st["ok"] else "полный бак" if st["full"] else "ошибка" if st["faults"] else "робот застрял" if help_ else ""
    else:
        icon, color, big, temp, alive = "🤖", vac_look(vac)[0], f"{vac['batt']} %" if vac["ok"] else "—", "", vac["ok"]
        bad = "нет связи" if not alive else "застрял" if help_ else ""
    wide = w >= 100
    icon_x, x, y = 18 if wide else 13, 34 if wide else 25, 15 if bad or not wide else height / 2
    cv.create_text(icon_x, height / 2, text=icon, fill=BAD if help_ and not wide else color, font=("Segoe UI Emoji", 15 if wide else 11))
    main = cv.create_text(x, y, text=big, anchor="w", fill=FG if alive else MUTED, font=("Segoe UI", 14 if wide else 12, "bold"))
    if wide:
        cv.create_text(cv.bbox(main)[2] + 5, y, text=temp, anchor="w", fill=FG, font=("Segoe UI", 14))
    if not wide and bad == "робот застрял":
        bad = "застрял"
    if bad or not wide:          # втроём с погодой и Steam места мало: температура — второй строкой
        cv.create_text(x, 32, text=bad or temp, anchor="w", fill=BAD if BAD in (color, help_ and BAD) else MUTED, font=SMALL)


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
    """Умный дом. Сушилка: включение, нужная влажность, режим, вентилятор, блокировка (таймер — на сайте).
    Пылесос: начать или пауза, на базу, подать голос (мощность и щётки — на сайте)."""
    title = "🔌  Умный дом"

    def build(self):
        self.home, self.said, self.drawn = self.panel.home, None, None
        self.wait_l = tk.Label(self.head, text="", bg=BG, fg=MUTED, font=FS)
        self.wait_l.pack(side="right")

    def tick(self):
        h = self.home
        if not h.busy and time.time() - h.at > PAGE_S:
            h.run()

    def send(self, role, value, name="dryer"):
        self.wait_l.config(text="…")
        self.home.run(name, role, value)

    def show(self):
        """Пришло новое состояние; перерисовать, только если что-то изменилось, — иначе опрос съест нажатие."""
        self.wait_l.config(text="…" if self.home.busy else "")
        if (self.home.state, self.home.error) != self.drawn:
            self.refresh()

    def fill(self):
        (st, vac), err = self.drawn = self.home.state, self.home.error
        self.panel.tip.hide()            # подсказка могла остаться от значка, которого уже нет
        if not shown(self.home.state):
            return self.empty((st or {}).get("error") or "Спрашиваю сервер…")
        if err:
            self.bad(err)
        if ready(st):
            self.fill_dryer(st)
        if ready(vac):
            self.fill_vacuum(vac)

    def bad(self, text):
        tk.Label(self.body, text=text, bg=BG, fg=BAD, font=FS, justify="left", wraplength=250).pack(anchor="w", pady=(0, 6))

    def fill_vacuum(self, st):
        box = Box(self.body, pad=(10, 6))
        box.pack(fill="x", pady=(0, 6))
        color, what = vac_look(st)
        if color == BAD:                 # длинная беда — строкой ниже, рядом со значками ей тесно
            self.bad(what)
            what = st["what"]
        if st["ok"]:
            row = [(do, DOES[do], text) for do, text in st["buttons"]] + [("find", "volume", "Где он? Подаст голос")]
            w = Icons(self, box, row, "pause" if st["clean"] else None, lambda value, w: self.send("do", value, "vacuum"))
            w.fill = BG
            w.config(width=38 * len(row))
            w.pack(side="right")
        tk.Label(box, text="🤖", bg=CARD, fg=color, font=("Segoe UI Emoji", 15), padx=0).pack(side="left")
        words = tk.Frame(box, bg=CARD)
        words.pack(side="left", padx=(6, 0))
        if st["ok"]:
            tk.Label(words, text=f"{st['batt']} %", bg=CARD, fg=FG, font=("Segoe UI", 11, "bold"), padx=0, pady=0).pack(anchor="w")
        tk.Label(words, text=what, bg=CARD, fg=MUTED, font=SMALL, padx=0, pady=0, justify="left",
                 wraplength=(200 - 38 * len(row)) if st["ok"] else 200).pack(anchor="w")

    def fill_dryer(self, st):
        box = Box(self.body, pad=(10, 6))
        box.pack(fill="x", pady=(0, 6))
        color, hum, temp = look(st)
        tk.Label(box, text="💧", bg=CARD, fg=color, font=("Segoe UI Emoji", 15), padx=0).pack(side="left")
        tk.Label(box, text=hum, bg=CARD, fg=FG, font=("Segoe UI", 17, "bold"), padx=0).pack(side="left", padx=(6, 10))
        tk.Label(box, text=temp, bg=CARD, fg=FG, font=("Segoe UI", 17), padx=0).pack(side="left")
        if st["ok"]:
            self.toggle(box, "on", st["on"], "power", "Включить", "Выключить", BG).pack(side="right")
        if trouble(st):
            self.bad(trouble(st))
        if not st["ok"]:
            return
        self.steps(st)
        row = tk.Frame(self.body, bg=BG)
        row.pack(fill="x", pady=(0, 6))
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
