"""Передача между устройствами через домашний сервер (Домбот): приём файлов и текста на этот компьютер, отправка
на телефон и на телевизор (Chromecast), пульт телевизора, трансляция экрана.

Приём: сервер отвечает, как только что-то прислали (ждёт до WAIT_S); файл — в папку «Загрузки\\Домбот», текст — в буфер.
Телефон: файл уходит на сервер, оттуда приходит в Телеграм.
Телевизор: видео и музыка раздаются прямо с этого компьютера (маленький веб-сервер, порт share_port), телевизор
качает их сам; фото идут через сервер — он уменьшает их под экран. Пока телевизор играет, компьютер не засыпает.
Экран: если этот компьютер — «хост» и на любом пульте нажали «Экран», сервер присылает просьбу, а отдельный процесс
panel/screen.py раздаёт экран и звук (порт screen_port); телевизор и браузеры берут поток прямо отсюда.
Доска: с тем же запросом входящих приходят правки, сделанные на доске с телефона (panel/board.py).
Проводник: «Отправить» → «Домбот — на телефон / на телевизор» (send.pyw) просит о том же эту же программу.
Пульт 8BitDo Micro (отдельный скрипт AutoHotkey) управляет телевизором тоже через неё: POST /tv, см. Share.remote.

config.json: "urls" — адреса сервера, "device_key" — ключ этого компьютера (сайт → «Передача» → «Компьютеры»),
необязательные "share_dir", "share_port" и "screen_port".
Ключ:  python -m panel.share --set-device KEY
"""
import ctypes
import hmac
import http.server
import importlib.util
import json
import mimetypes
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from . import board, clipboard, hush, screen
from .common import CFG_DIR, log
from .server import CFG, load_cfg, save_cfg

TOKEN = os.path.join(CFG_DIR, "share.token")  # пропуск для send.pyw: чужая страница в браузере его не знает
PORT, SCREEN_PORT = 8791, 8792
WAIT_S, POLL_S, RETRY_S = 25, 5, 30
LINK_S = 24 * 3600
MAX_QUEUE = 50
PLAYS = ("playing", "paused", "loading")      # состояния телевизора, когда идёт наш файл
PHOTO = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")
MEDIA = PHOTO + (".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav")
# присланное такого вида не запускаем по клику — только показываем в папке
UNSAFE = (".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".pif", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh",
          ".hta", ".reg", ".jar", ".lnk", ".url", ".cpl", ".msc", ".pyw", ".py", ".chm", ".iso", ".img", ".vhd", ".appx",
          ".msix", ".application", ".settingcontent-ms", ".library-ms")


class ShareError(Exception):
    """Текст показывается пользователю."""


def downloads_dir():
    """Папка «Загрузки» (она может быть перенесена на другой диск)."""
    import uuid
    buf = ctypes.c_wchar_p()
    guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("374DE290-123F-4565-9164-39C4925E467B").bytes_le)
    try:
        if ctypes.WinDLL("shell32").SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(buf)) == 0:
            return buf.value
    except OSError:
        pass
    return os.path.join(os.path.expanduser("~"), "Downloads")


def safe_name(name):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", os.path.basename(name or "")).strip(" .")[:150] or "file"
    return "_" + name if re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", name) else name


def free_path(folder, name):
    base, ext = os.path.splitext(name)
    p, n = os.path.join(folder, name), 2
    while os.path.exists(p):
        p, n = os.path.join(folder, f"{base} ({n}){ext}"), n + 1
    return p


def is_link(text):
    return bool(re.fullmatch(r"https?://\S+", text.strip()))


def open_file(path):
    if os.path.splitext(path)[1].lower() in UNSAFE:
        return show_in_folder(path)
    os.startfile(path)


def show_in_folder(path):
    subprocess.Popen(f'explorer /select,"{path}"')


def expand(paths):
    """Файлы для телевизора: папка — все её фото, видео и музыка по имени (серии по порядку)."""
    def key(s):
        return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]
    out = []
    for p in paths:
        if os.path.isdir(p):
            out += [os.path.join(p, n) for n in sorted(os.listdir(p), key=key) if n.lower().endswith(MEDIA)]
        else:
            out.append(p)
    return out[:MAX_QUEUE]


class Share:
    """put((вид, данные)) — в очередь окна: ("share", {"kind": "file"|"text"|"busy"|"done"|"error", …})."""

    def __init__(self, put):
        self.put = put
        self.cfg = load_cfg()
        self.base = None
        self.links = {}          # пропуск -> (путь, до какого времени)
        self.lock = threading.Lock()
        self.dir = self.cfg.get("share_dir") or os.path.join(downloads_dir(), "Домбот")
        self.port = int(self.cfg.get("share_port") or PORT)
        self.httpd = None
        self.board = board.Board(self)
        self.screen, self.monitors = None, None   # процесс трансляции; мониторы, о которых сервер уже знает

    @property
    def ready(self):
        return bool(self.cfg.get("device_key") and self.cfg.get("urls"))

    def start(self):
        try:
            os.makedirs(CFG_DIR, exist_ok=True)
            self.token = secrets.token_urlsafe(24)
            with open(TOKEN, "w", encoding="ascii") as f:
                f.write(f"{self.port} {self.token}")
            self.httpd = Server(("0.0.0.0", self.port), Handler)
            self.httpd.share = self
            threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        except OSError:
            log.exception("share: port %s", self.port)
        threading.Thread(target=self.inbox_loop, daemon=True).start()
        self.board.start()
        threading.Thread(target=hush.restore, daemon=True).start()   # если прошлая трансляция оборвалась вместе с Панелью

    def say(self, kind, **kw):
        self.put(("share", {"kind": kind, **kw}))

    # ----- запросы к серверу
    def call(self, path, data=None, headers=None, timeout=10, raw=False):
        """JSON-ответ сервера (или открытый ответ, raw=True). Адреса пробуются по порядку, рабочий запоминается."""
        if not self.ready:
            raise ShareError("Компьютер не подключён: сайт → «Передача» → «Компьютеры»")
        head = {"X-Device-Key": self.cfg["device_key"], **(headers or {})}
        bases = [self.base] if self.base else list(self.cfg["urls"])
        for base in bases:
            try:
                r = urllib.request.urlopen(urllib.request.Request(base + path, data=data, headers=head), timeout=timeout)
                self.base = base
                if raw:
                    return r
                with r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                self.base = base
                if e.code == 401:
                    raise ShareError("Сервер не узнал этот компьютер — нужен новый ключ") from e
                raise ShareError(f"Сервер ответил ошибкой {e.code}") from e
            except (OSError, ValueError) as e:
                self.base = None
                last = e
        raise ShareError("Нет связи с сервером") from last

    def find_server(self):
        """Быстро выбрать живой адрес (дом или Tailscale), чтобы большой файл не ждал тайм-аута на мёртвом."""
        self.base = None
        return self.call("/api/dev/inbox", timeout=5)

    # ----- приём
    def inbox_loop(self):
        err = None
        fails = 0
        while True:
            wait = POLL_S
            try:
                if not self.ready:
                    self.cfg = load_cfg()
                    wait = RETRY_S
                else:
                    self.hello()
                    t = time.time()
                    r = self.call(f"/api/dev/inbox?wait={WAIT_S}" + (f"&board={self.board.hash}" if self.board.ready else ""),
                                  timeout=WAIT_S + 10)
                    fails, waited = 0, time.time() - t > 2
                    for o in r.get("orders", []):
                        if o.get("do") == "screen":
                            threading.Thread(target=self.show_screen, args=(o,), daemon=True).start()
                    for it in r["items"]:
                        self.take(it)
                    if self.board.ready:
                        self.board.take(r.get("board") or {})
                    err = None
                    if r["items"] or r.get("orders") or waited or (r.get("board") or {}).get("ops"):
                        wait = 0             # сервер ждал сам — спрашивать снова сразу
            except ShareError as e:
                if str(e) != err:            # в лог — один раз, пока причина не сменится
                    log.warning("share inbox: %s", e)
                    err = str(e)
                self.base, fails = None, fails + 1
                wait = POLL_S if fails < 12 else RETRY_S   # сервер перезапускается — это на секунды
                self.cfg = load_cfg()
            except Exception:
                log.exception("share inbox")
                wait = RETRY_S
            time.sleep(wait)

    def take(self, it):
        if it["text"]:
            for _ in range(10):
                if clipboard.write(it["text"].replace("\r\n", "\n").replace("\n", "\r\n")):
                    break
                time.sleep(0.3)              # буфер занят другой программой
            else:
                return                       # попробуем в следующий раз
            self.say("text", text=it["text"])
        else:
            os.makedirs(self.dir, exist_ok=True)
            part = os.path.join(self.dir, f".{it['id']}.part")
            try:
                with self.call(f"/api/dev/file/{it['id']}", timeout=60, raw=True) as r, open(part, "wb") as f:
                    while chunk := r.read(1024 * 1024):
                        f.write(chunk)
                if os.path.getsize(part) != it["size"]:
                    raise ShareError(f"{it['name']}: скачался не целиком")
                with self.lock:
                    path = free_path(self.dir, safe_name(it["name"]))
                    os.replace(part, path)
            except OSError as e:
                raise ShareError(f"{it['name']}: не скачался ({e})") from e
            finally:
                if os.path.exists(part):
                    os.remove(part)
            log.info("share: received %s (%s bytes)", os.path.basename(path), it["size"])
            self.say("file", path=path, name=os.path.basename(path), size=it["size"])
        self.call(f"/api/dev/got/{it['id']}", data=b"")

    def recent(self, n=15):
        """Последние принятые файлы: [(путь, время)]."""
        try:
            with os.scandir(self.dir) as d:
                files = [(e.path, e.stat().st_mtime) for e in d if e.is_file() and not e.name.endswith(".part")]
        except OSError:
            return []
        return sorted(files, key=lambda f: -f[1])[:n]

    # ----- отправка (в своём потоке; о ходе — say)
    def send(self, to, paths):
        threading.Thread(target=self._send, args=(to, list(paths)), daemon=True).start()

    def _send(self, to, paths):
        try:
            if to == "tv":
                return self._send_tv(paths)
            files = [p for p in paths if os.path.isfile(p)]
            if not files:
                raise ShareError("Папки целиком пока не отправляю — выбери файлы")
            self.find_server()
            for i, p in enumerate(files):
                self.say("busy", text=f"На телефон: {os.path.basename(p)}" + (f" ({i + 1} из {len(files)})" if len(files) > 1 else ""))
                self.upload(p, to)
            self.say("done", text=f"Отправлено на телефон: {os.path.basename(files[0])}" if len(files) == 1 else
                     f"Отправлено на телефон файлов: {len(files)}")
        except ShareError as e:
            self.say("error", text=str(e))
        except Exception:
            log.exception("share send")
            self.say("error", text="Не отправилось, подробности в widget.log")

    def upload(self, path, to):
        q = urllib.parse.urlencode({"name": os.path.basename(path), "to": to})
        with open(path, "rb") as f:
            r = self.call(f"/api/dev/send?{q}", data=f, timeout=600, headers={
                "Content-Length": str(os.path.getsize(path)), "Content-Type": "application/octet-stream"})
        if r.get("error"):
            raise ShareError(f"{os.path.basename(path)}: {r['error']}")
        return r.get("id")

    def send_text(self, text):
        def work():
            try:
                r = self.call("/api/dev/send?to=phone&text=1", data=text.encode("utf-8", "replace"),
                              headers={"Content-Type": "text/plain; charset=utf-8"}, timeout=40)
                if r.get("error"):
                    raise ShareError(r["error"])
                self.say("done", text="Текст из буфера — в Телеграме")
            except ShareError as e:
                self.say("error", text=str(e))
        threading.Thread(target=work, daemon=True).start()

    # ----- телевизор
    def _send_tv(self, paths):
        files = [p for p in expand(paths) if p.lower().endswith(MEDIA)]
        if not files:
            raise ShareError("На телевизор можно фото, видео или музыку")
        self.say("busy", text=f"На телевизор: {os.path.basename(files[0])}" + (f" и ещё {len(files) - 1}" if len(files) > 1 else ""))
        self.find_server()
        items = []
        for p in files:
            name = os.path.basename(p)
            items.append({"id": self.upload(p, "keep")} if p.lower().endswith(PHOTO) else {"url": self.link(p), "title": name})
        r = self.call("/api/dev/tv", data=json.dumps({"items": items}).encode(), timeout=60,
                      headers={"Content-Type": "application/json"})
        if r.get("error"):
            raise ShareError(r["error"])
        self.say("done", text="На телевизоре: " + os.path.basename(files[0]), tv=r.get("tv"))

    def lan_ip(self):
        """Свой адрес в домашней сети (пакеты не отправляются)."""
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((urllib.parse.urlsplit(self.cfg["urls"][0]).hostname, 9))
            return s.getsockname()[0]
        finally:
            s.close()

    # ----- экран
    def hello(self):
        """Сказать серверу, какие здесь мониторы (один раз и когда они изменились)."""
        mons = screen.monitors()
        if mons and mons != self.monitors:
            self.call("/api/dev/hello", data=json.dumps({"monitors": mons}).encode(), headers={"Content-Type": "application/json"})
            self.monitors = mons

    def show_screen(self, o):
        """Просьба сервера: раздать экран по адресу с этим пропуском и ответить, где он."""
        answer = {}
        try:
            if not importlib.util.find_spec("av"):
                raise ShareError("нет пакета av — в папке «Панели»: pip install av")
            if o.get("url") and is_link(o["url"]):
                webbrowser.open(o["url"])
            self.stop_screen()
            port = int(self.cfg.get("screen_port") or SCREEN_PORT)
            exe = sys.executable.replace("python.exe", "pythonw.exe")
            self.screen = p = subprocess.Popen([exe, "-m", "panel.screen"], stdin=subprocess.PIPE,
                                               cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            p.stdin.write((json.dumps({"port": port, "token": o["token"], "monitor": o.get("monitor", 0)}) + "\n").encode())
            p.stdin.flush()                  # stdin остаётся открытым: закроется вместе с Панелью — и трансляция закончится
            threading.Thread(target=self.after_screen, args=(p,), daemon=True).start()
            for _ in range(60):
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=1).close()
                    break
                except OSError:
                    if p.poll() is not None:
                        raise ShareError("трансляция не запустилась, подробности в widget.log") from None
                    time.sleep(0.2)
            answer["stream"] = f"http://{self.lan_ip()}:{port}/{o['token']}"
        except (ShareError, OSError) as e:
            answer["error"] = f"{socket.gethostname()}: {e}"
        try:
            r = self.call("/api/dev/live", data=json.dumps(answer).encode(), timeout=60, headers={"Content-Type": "application/json"})
            if r.get("over"):                # пока экран включался, трансляцию закончили
                return self.stop_screen()
            err = answer.get("error") or r.get("error")
            self.say("error" if err else "screen", text=err or "Экран этого компьютера сейчас видно другим")
        except ShareError as e:
            self.say("error", text=str(e))

    def after_screen(self, p):
        """Трансляция сама возвращает звук компьютеру; здесь — на случай, если её убили."""
        p.wait()
        if self.screen in (None, p):
            hush.restore()

    def stop_screen(self):
        p, self.screen = self.screen, None
        if p and p.poll() is None:
            p.stdin.close()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()

    @property
    def showing(self):
        return bool(self.screen and self.screen.poll() is None)

    def link(self, path):
        """Адрес, по которому телевизор заберёт файл с этого компьютера."""
        if not self.httpd:
            raise ShareError(f"Порт {self.port} занят — раздать видео на телевизор не могу")
        now, tok = time.time(), secrets.token_urlsafe(16)
        with self.lock:
            self.links = {k: v for k, v in self.links.items() if v[1] > now}
            self.links[tok] = (path, now + LINK_S)
        return f"http://{self.lan_ip()}:{self.port}/m/{tok}/{urllib.parse.quote(os.path.basename(path))}"

    def tv(self, **what):
        """Состояние телевизора (после команды — новое); ошибки — словарём, как у сервера. Звать из потока.
        what: cmd и value | url | screen="start", "stop", "show" | role="id:роль" | monitor="id:номер"."""
        try:
            st, err = self._tv(what)
        except ShareError as e:
            return {"ok": False, "error": str(e)}
        if err:
            self.say("error", text=err)
        return st

    def _tv(self, what):
        """(состояние, текст ошибки команды или '')."""
        if not what:
            return self.call("/api/dev/tv", timeout=15), ""
        r = self.call("/api/dev/tv", data=json.dumps(what).encode(), timeout=45, headers={"Content-Type": "application/json"})
        return r["tv"], r.get("error") or ""

    def remote(self, what):
        """То же для пульта 8BitDo Micro: команда как в tv() (пустая — только спросить), ответ — строки «ключ=значение».
        mode: file | photo | screen | site — идёт наше; other — чужое приложение; idle; off — телевизор не отвечает."""
        try:
            st, err = self._tv(what)
        except ShareError as e:
            st, err = {}, str(e)
        live, state, kind = st.get("live") or {}, st.get("state"), st.get("kind")
        mode = "off" if not st.get("ok") else "photo" if state in PLAYS and kind == "image" else \
            "file" if state in PLAYS else kind if state == "page" else state
        out = {"error": err, "mode": mode, "state": state, "title": st.get("title"), "vol": st.get("volume"),
               "muted": int(bool(st.get("muted"))), "pos": st.get("pos"), "dur": st.get("dur"), "queue": st.get("queue"),
               "live": live.get("state"), "can": " ".join(live.get("can") or []), "text": live.get("text"),
               "why": st.get("error") or live.get("error")}
        return "".join(f"{k}={' '.join(str('' if v is None else v).split())}\n" for k, v in out.items())


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False              # в Windows иначе порт могли бы занять двое сразу


class Handler(http.server.BaseHTTPRequestHandler):
    """GET /m/<пропуск>/<имя> — файл телевизору (с Range); POST /send — просьба send.pyw,
    POST /tv — пульт 8BitDo Micro; оба — только с этого компьютера и с пропуском из share.token."""
    protocol_version = "HTTP/1.1"
    timeout = 120

    def log_message(self, *a):
        pass

    def plain(self, code, text=""):
        body = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        m = re.match(r"^/m/([\w-]+)/", self.path)
        path, until = self.server.share.links.get(m[1], (None, 0)) if m else (None, 0)
        if not path or until < time.time():
            return self.plain(404)
        try:
            f = open(path, "rb")
        except OSError:
            return self.plain(404)
        with f:
            size = os.fstat(f.fileno()).st_size
            a, b, part = 0, size - 1, False
            r = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
            if r and (r[1] or r[2]):
                a, b = (int(r[1]), min(int(r[2]), size - 1) if r[2] else size - 1) if r[1] else (max(size - int(r[2]), 0), size - 1)
                part = True
                if a > b:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if part else 200)
            ext = os.path.splitext(path)[1].lower()
            self.send_header("Content-Type", {".mkv": "video/x-matroska", ".mov": "video/mp4", ".m4v": "video/mp4"}.get(ext)
                             or mimetypes.guess_type(path)[0] or "application/octet-stream")
            self.send_header("Content-Length", str(b - a + 1))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Access-Control-Allow-Origin", "*")
            if part:
                self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            f.seek(a)
            left, awake = b - a + 1, 0
            try:
                while left > 0 and (chunk := f.read(min(left, 256 * 1024))):
                    if time.time() - awake > 30:
                        awake = time.time()
                        ctypes.windll.kernel32.SetThreadExecutionState(1)  # ES_SYSTEM_REQUIRED: не засыпать
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except OSError:                  # телевизор перемотал или остановился — обычное дело
                self.close_connection = True

    def do_POST(self):
        sh = self.server.share
        n = int(self.headers.get("Content-Length") or 0)
        ok = (self.client_address[0] == "127.0.0.1" and self.path in ("/send", "/tv") and n < 1_000_000
              and hmac.compare_digest(self.headers.get("X-Share-Token", "").encode(), sh.token.encode()))
        if not ok:
            self.close_connection = True
            return self.plain(403)
        try:
            d = dict(json.loads(self.rfile.read(n) or b"{}"))
            to, paths = ("", []) if self.path == "/tv" else (d["to"], [str(p) for p in d["paths"]])
        except (ValueError, KeyError, TypeError):
            return self.plain(400)
        if self.path == "/tv":
            return self.plain(200, sh.remote(d))
        if to not in ("phone", "tv"):
            return self.plain(400)
        sh.send(to, paths)
        self.plain(200, "ok")


if __name__ == "__main__":
    if "--set-device" in sys.argv:
        c = load_cfg()
        c["device_key"] = sys.argv[sys.argv.index("--set-device") + 1]
        save_cfg(c)
        print("saved", CFG)
    else:
        print(__doc__)
