"""Трансляция экрана этого компьютера: захват монитора и звука, H.264 + AAC, раздача зрителям по домашней сети.

Отдельный процесс, его запускает и останавливает panel/share.py:  pythonw -m panel.screen
Параметры — одна строка JSON в stdin: {"port", "token", "monitor", "fps"}; stdin закрылся — процесс выходит.
Зрители — страница /live на сервере Домбота (телевизор, другой компьютер, телефон): она забирает поток
http://этот-компьютер:port/<token> и сама собирает из него видео. GET …/<token>/stop — закончить. Без зрителей IDLE_S секунд — процесс выходит сам.
Пока смотрит телевизор, этот компьютер молчит (panel/hush.py), а громкость в потоке от его ползунка не зависит.

Поток — сообщения: тип (1 байт), время (8 байт, мкс от начала), длина (4 байта), данные. Порядок байт — старший первым.
Типы: 0 сведения (JSON), 1 настройки видео (SPS и PPS, перед каждым длина 4 байта), 2 ключевой кадр, 3 обычный кадр
(NAL-блоки, перед каждым длина 4 байта), 4 настройки звука (AudioSpecificConfig), 5 кадр AAC, 1024 отсчёта.
Тот же поток отдаёт телефон (ScreenService в приложении «Домбот»).

Нужен пакет av (PyAV). Захват — Desktop Duplication (ddagrab), кодирует видеокарта, а если не может — процессор.
"""
import array
import collections
import ctypes
import gc
import hmac
import http.server
import json
import os
import socket
import struct
import sys
import threading
import time
from ctypes import POINTER, byref, c_void_p
from ctypes.wintypes import BOOL, DWORD, HMONITOR, RECT, UINT, WCHAR, WORD
from fractions import Fraction

from .common import log, setup_log
from .hush import Hush

IDLE_S = 600                     # заканчивают кнопкой; это на случай, если забыли
TV_GONE_S = 6                    # телевизор пропал на столько — он больше не смотрит (обрыв он чинит за пару секунд)
MAX_QUEUE = 8 * 1024 * 1024      # столько байт ждёт медленного зрителя, дальше — пропуск до ключевого кадра
INFO, VCONF, VKEY, VFRAME, ACONF, AFRAME = range(6)
RATE, ASAMPLES = 48000, 1024
# кодировщик, формат пикселей, настройки: сначала видеокарта (NVIDIA, Intel, AMD), потом процессор
ENCODERS = (("h264_nvenc", "bgr0", {"preset": "p4", "tune": "ull", "rc": "vbr", "cq": "22", "maxrate": "12M", "bufsize": "6M",
                                    "zerolatency": "1", "delay": "0", "forced-idr": "1", "profile": "high"}),
            ("h264_qsv", "nv12", {"preset": "veryfast", "async_depth": "1", "forced_idr": "1", "low_delay_brc": "1"}),
            ("h264_amf", "nv12", {"usage": "ultralowlatency", "quality": "balanced", "forced_idr": "1"}),
            ("libx264", "yuv420p", {"preset": "veryfast", "tune": "zerolatency", "crf": "22", "maxrate": "12M",
                                    "bufsize": "6M", "forced-idr": "1"}))


# ---------- мониторы ----------

class _OutputDesc(ctypes.Structure):
    _fields_ = [("name", WCHAR * 32), ("rect", RECT), ("attached", BOOL), ("rotation", UINT), ("monitor", HMONITOR)]


def _com(obj, index, *types):
    """Метод COM-объекта по номеру в таблице."""
    table = ctypes.cast(obj, POINTER(POINTER(c_void_p)))[0]
    return lambda *a: ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *types)(table[index])(obj, *a)


def monitors():
    """Мониторы в том порядке, в каком их знает захват: [{"i": 0, "name": "Левый экран"}, …], слева направо."""
    out = []
    try:
        iid = (ctypes.c_byte * 16)(*__import__("uuid").UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
        factory, adapter = c_void_p(), c_void_p()
        ctypes.WinDLL("dxgi").CreateDXGIFactory1(byref(iid), byref(factory))
        _com(factory, 7, UINT, POINTER(c_void_p))(0, byref(adapter))          # EnumAdapters
        for i in range(16):
            o, d = c_void_p(), _OutputDesc()
            try:
                _com(adapter, 7, UINT, POINTER(c_void_p))(i, byref(o))        # EnumOutputs
            except OSError:
                break
            _com(o, 7, POINTER(_OutputDesc))(byref(d))                        # GetDesc
            _com(o, 2)()                                                      # Release
            if d.attached:
                out.append({"i": i, "left": d.rect.left})
        _com(adapter, 2)()
        _com(factory, 2)()
    except OSError:
        log.exception("screen: monitors")
    out.sort(key=lambda m: m["left"])
    names = {1: ["Экран"], 2: ["Левый экран", "Правый экран"]}.get(len(out)) or [f"Экран {n + 1}" for n in range(len(out))]
    return [{"i": m["i"], "name": n} for m, n in zip(out, names)]


# ---------- раздача ----------

class Hub:
    """Все зрители; каждому — своя очередь, новый начинает с ключевого кадра."""

    def __init__(self):
        self.lock = threading.Lock()
        self.clients = set()
        self.conf = {}                   # тип -> готовое сообщение с настройками
        self.key = threading.Event()     # нужен ключевой кадр
        self.t0 = time.perf_counter()
        self.last = time.time()          # когда в последний раз были зрители
        self.tv_at = 0                   # …и телевизор

    def now(self):
        return int((time.perf_counter() - self.t0) * 1e6)

    def put(self, kind, ts, data):
        msg = struct.pack(">BQI", kind, max(ts, 0), len(data)) + data
        with self.lock:
            if kind in (INFO, VCONF, ACONF):
                if self.conf.get(kind, b"")[13:] == data:
                    return
                self.conf[kind] = msg
            for c in self.clients:
                c.put(kind, msg)

    def join(self, tv=False):
        c = Client()
        c.tv = tv
        with self.lock:
            for kind in (INFO, ACONF, VCONF):
                if kind in self.conf:
                    c.put(kind, self.conf[kind])
            self.clients.add(c)
        self.key.set()
        return c

    def leave(self, c):
        with self.lock:
            self.clients.discard(c)
            self.last = time.time()

    def on_tv(self):
        with self.lock:
            if any(c.tv for c in self.clients):
                self.tv_at = time.time()
        return time.time() - self.tv_at < TV_GONE_S


class Client:
    def __init__(self):
        self.q, self.size, self.wait_key = collections.deque(), 0, True
        self.cond = threading.Condition()

    def put(self, kind, msg):
        with self.cond:
            if kind == VKEY:
                self.wait_key = False
            elif self.wait_key and kind in (VFRAME, AFRAME):
                return
            if self.size > MAX_QUEUE and kind in (VKEY, VFRAME, AFRAME):
                self.q = collections.deque(m for m in self.q if m[0] in (INFO, VCONF, ACONF))
                self.size, self.wait_key = sum(map(len, self.q)), True
                HUB.key.set()
                return
            self.q.append(msg)
            self.size += len(msg)
            self.cond.notify()

    def get(self):
        with self.cond:
            if not self.q:
                self.cond.wait(5)
            out = b"".join(self.q)
            self.q.clear()
            self.size = 0
            return out


HUB, HUSH = Hub(), Hush()


def leave():
    """Выйти из процесса, вернув компьютеру звук."""
    HUSH.close()
    os._exit(0)


class Server(http.server.ThreadingHTTPServer):
    allow_reuse_address = False      # в Windows иначе два процесса молча займут один порт
    daemon_threads = True


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.close_connection = True
        token, _, what = self.path.strip("/").partition("/")
        if not hmac.compare_digest(token.encode(), self.server.token.encode()) or what not in ("", "stop"):
            return self.send_error(404)
        if what:
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            log.info("screen: stopped by the server")
            leave()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.connection.settimeout(20)
        c = HUB.join("CrKey" in self.headers.get("User-Agent", ""))   # так представляется Chromecast
        log.info("screen: viewer %s", self.client_address[0])
        try:
            while True:
                self.wfile.write(c.get())
        except OSError:
            pass
        finally:
            HUB.leave(c)
            log.info("screen: viewer %s left", self.client_address[0])


# ---------- видео ----------

def nals(data):
    """NAL-блоки из потока со стартовыми кодами."""
    out, a = [], data.find(b"\0\0\1")
    while a >= 0:
        b = data.find(b"\0\0\1", a + 3)
        out.append(data[a + 3:b if b >= 0 else len(data)].rstrip(b"\0") if b >= 0 else data[a + 3:])
        a = b
    return out


def sized(blocks):
    return b"".join(struct.pack(">I", len(b)) + b for b in blocks)


def grabber(av, monitor, fps):
    g = av.filter.Graph()
    chain = [g.add("ddagrab", f"output_idx={monitor}:framerate={fps}:draw_mouse=1"), g.add("hwdownload"), g.add("format", "bgra"),
             g.add("scale", "w='min(1920,iw)':h='min(1080,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2"),
             g.add("format", "bgr0"), g.add("buffersink")]
    for a, b in zip(chain, chain[1:]):
        a.link_to(b)
    g.configure()
    return g


def encoder(av, w, h, fps):
    for name, fmt, options in ENCODERS:
        try:
            e = av.CodecContext.create(name, "w")
            e.width, e.height, e.pix_fmt = w, h, fmt
            e.time_base, e.framerate = Fraction(1, 1_000_000), Fraction(fps, 1)
            e.gop_size, e.max_b_frames, e.bit_rate = fps * 2, 0, 7_000_000
            e.options = options
            e.open()
            log.info("screen: %s %sx%s", name, w, h)
            return e, fmt
        except Exception as ex:
            log.info("screen: no %s (%s)", name, ex)
    raise RuntimeError("no H.264 encoder")


def video(monitor, fps):
    import av
    enc = size = fmt = g = fr = None
    fails = 0
    while True:
        g = fr = None                    # Windows не даёт второй захват того же экрана, пока жив прежний
        gc.collect()
        while not HUB.clients:           # смотреть некому — не захватываем
            time.sleep(0.05)
        try:
            g = grabber(av, monitor, fps)
            while HUB.clients:
                fr = g.pull()
                if enc is None or size != (fr.width, fr.height):
                    size = fr.width, fr.height
                    enc, fmt = encoder(av, *size, fps)
                    HUB.key.set()
                ts = HUB.now()
                if fmt != fr.format.name:
                    fr = fr.reformat(format=fmt)
                fr.pts, fr.time_base = ts, enc.time_base
                fr.pict_type = av.video.frame.PictureType.NONE
                if HUB.key.is_set():
                    HUB.key.clear()
                    fr.pict_type = av.video.frame.PictureType.I
                for p in enc.encode(fr):
                    blocks = nals(bytes(p))
                    conf = [b for b in blocks if b[0] & 31 in (7, 8)]
                    if conf:
                        HUB.put(VCONF, 0, sized(conf))
                    key = any(b[0] & 31 == 5 for b in blocks)
                    HUB.put(VKEY if key else VFRAME, p.pts if p.pts is not None else ts,
                            sized(b for b in blocks if b[0] & 31 in (1, 5)))
                fails = 0
        except Exception as e:           # сменилось разрешение, запрос администратора, блокировка — начать захват заново
            fails += 1
            if fails in (1, 20):
                log.warning("screen: capture restarts: %s", e)
            time.sleep(0.5)


# ---------- звук ----------

class _WaveFormat(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("tag", WORD), ("channels", WORD), ("rate", DWORD), ("bytes_s", DWORD), ("align", WORD), ("bits", WORD),
                ("extra", WORD)]


def _loopback(device):
    """Запись того, что играет устройство вывода: (клиент, интерфейс чтения)."""
    import comtypes
    iid = lambda s: comtypes.GUID(s)  # noqa: E731
    client = device.Activate(byref(iid("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")), comtypes.CLSCTX_ALL, None)
    client = c_void_p(client if isinstance(client, int) else client.value)
    wf = _WaveFormat(3, 2, RATE, RATE * 8, 8, 32, 0)
    # LOOPBACK | AUTOCONVERTPCM | SRC_DEFAULT_QUALITY: Windows сам приведёт звук к 48 кГц, стерео, float
    _com(client, 3, DWORD, DWORD, ctypes.c_int64, ctypes.c_int64, POINTER(_WaveFormat), c_void_p)(
        0, 0x20000 | 0x80000000 | 0x08000000, 2_000_000, 0, byref(wf), None)
    cap = c_void_p()
    g = iid("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
    _com(client, 14, POINTER(comtypes.GUID), POINTER(c_void_p))(byref(g), byref(cap))
    _com(client, 10)()                   # Start
    return client, cap


def _read(cap):
    """Всё, что накопилось в записи."""
    out = b""
    while True:
        data, n, flags = c_void_p(), UINT(), DWORD()
        _com(cap, 3, POINTER(c_void_p), POINTER(UINT), POINTER(DWORD), c_void_p, c_void_p)(
            byref(data), byref(n), byref(flags), None, None)
        if not n.value:
            return out
        out += b"\0" * (n.value * 8) if flags.value & 2 else ctypes.string_at(data, n.value * 8)   # 2 — тишина
        _com(cap, 4, UINT)(n.value)


def louder(data, gain):
    if gain < 1.01 or not any(data):
        return data
    return array.array("f", [max(-1.0, min(1.0, x * gain)) for x in array.array("f", data)]).tobytes()


def sound():
    """AAC без разрывов: когда компьютер молчит, Windows не отдаёт ничего — вставляется тишина."""
    import av
    import comtypes
    from .audio import Audio, Volume
    audio = Audio()
    enc = av.CodecContext.create("aac", "w")
    enc.sample_rate, enc.layout, enc.format, enc.bit_rate = RATE, "stereo", "fltp", 160_000
    enc.time_base = Fraction(1, RATE)
    enc.open()
    HUB.put(ACONF, 0, bytes(enc.extradata))
    conv = av.AudioResampler(format="fltp", layout="stereo", rate=RATE)
    dev = client = cap = vol = None
    pcm, sent, start, looked, hushed = b"", 0, HUB.now(), 0, 0
    # усиление за последние ~0,1 с: берём наименьшее, чтобы сдвиг ползунка вверх не дал громкого щелчка
    gains = collections.deque(maxlen=10)
    while True:
        if time.time() - looked > 2:     # звук переключили на другое устройство
            looked = time.time()
            try:
                d = audio.en.GetDefaultAudioEndpoint(0, 1)
                if d.GetId() != dev:
                    for o in (cap, client):
                        if o:
                            _com(o, 2)()
                    dev, client, cap, vol = d.GetId(), None, None, None
                    vol = Volume(d)
                    client, cap = _loopback(d)
            except Exception as e:
                log.warning("screen: no sound capture: %s", e)
        try:
            if vol and time.time() - hushed > 0.3:
                hushed = time.time()
                HUSH.update(HUB.on_tv(), audio.en, dev, vol)
            if cap:
                gains.append(vol.gain())
                pcm += louder(_read(cap), min(gains))
        except (OSError, comtypes.COMError):
            dev, client, cap, vol = None, None, None, None
        pcm = pcm[-RATE * 8 // 5:]       # не больше 0,2 с запаса: звук не должен отставать от картинки
        due = (HUB.now() - start) * RATE // 1_000_000 - 2 * ASAMPLES
        while sent + ASAMPLES <= due:
            chunk, pcm = pcm[:ASAMPLES * 8], pcm[ASAMPLES * 8:]
            f = av.AudioFrame(format="flt", layout="stereo", samples=ASAMPLES)
            f.sample_rate, f.pts, f.time_base = RATE, sent, Fraction(1, RATE)
            f.planes[0].update(chunk.ljust(f.planes[0].buffer_size, b"\0"))
            for r in conv.resample(f):
                for p in enc.encode(r):
                    HUB.put(AFRAME, start + (p.pts or 0) * 1_000_000 // RATE, bytes(p))
            sent += ASAMPLES
        time.sleep(0.01)


def main():
    setup_log("screen")
    a = json.loads(sys.stdin.readline())

    def parent():
        sys.stdin.read()
        leave()
    threading.Thread(target=parent, daemon=True).start()
    srv = Server(("0.0.0.0", a["port"]), Handler)
    srv.token = a["token"]
    HUB.put(INFO, 0, json.dumps({"audio": True, "name": socket.gethostname()}).encode())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    threading.Thread(target=video, args=(a.get("monitor", 0), a.get("fps", 30)), daemon=True).start()
    threading.Thread(target=sound, daemon=True).start()
    while HUB.clients or time.time() - HUB.last < IDLE_S:
        ctypes.windll.kernel32.SetThreadExecutionState(3)   # не гасить экран и не засыпать
        time.sleep(5)
    log.info("screen: nobody watches, exit")
    leave()


if __name__ == "__main__":
    main()
