"""Карточка «Загрузки Steam»: видна, только пока Steam что-то качает.

Что идёт — по хвосту logs\\content_log.txt («update started : download 0/N», «App update changed : …»,
«finished update»); сколько скачано — BytesDownloaded/BytesToDownload из appmanifest_<id>.acf
(Steam переписывает его по ходу загрузки), скорость — по приросту байт.
"""
import os
import re
import time
import winreg

from .common import log

STEAM_EVERY = 5
TAIL = 96 * 1024
RE_LINE = re.compile(r"^\[[^\]]+\] AppID (\d+) (.*)$")
RE_STARTED = re.compile(r"update started : download \d+/(\d+)")


def steam_dir():
    for root, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                      (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
        try:
            with winreg.OpenKey(root, key) as k:
                for name in ("SteamPath", "InstallPath"):
                    try:
                        p = winreg.QueryValueEx(k, name)[0]
                        if p and os.path.isdir(p):
                            return os.path.normpath(p)
                    except OSError:
                        pass
        except OSError:
            pass
    p = r"C:\Program Files (x86)\Steam"
    return p if os.path.isdir(p) else None


def libraries(sdir):
    libs = [sdir]
    try:
        with open(os.path.join(sdir, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="ignore") as f:
            for m in re.finditer(r'"path"\s+"([^"]+)"', f.read()):
                p = os.path.normpath(m.group(1).replace("\\\\", "\\"))
                if os.path.normcase(p) not in map(os.path.normcase, libs):
                    libs.append(p)
    except OSError:
        pass
    return libs


def read_acf(libs, appid):
    for lib in libs:
        p = os.path.join(lib, "steamapps", f"appmanifest_{appid}.acf")
        try:
            with open(p, encoding="utf-8", errors="ignore") as f:
                return dict(re.findall(r'^\s*"(\w+)"\s+"([^"]*)"', f.read(), re.M))
        except OSError:
            continue
    return {}


def active_from_log(lines):
    """{appid: {"total": байт или None, "paused": bool}} для обновлений, которые ещё не закончились."""
    st = {}
    for line in lines:
        m = RE_LINE.match(line.strip())
        if not m:
            continue
        appid, rest = m.groups()
        if "finished update" in rest or "update canceled" in rest:
            st.pop(appid, None)
        elif rest.startswith("update started"):
            t = RE_STARTED.search(rest)
            st[appid] = {"total": int(t.group(1)) if t else None, "paused": False}
        elif appid in st and rest.startswith("App update changed"):
            steps = rest.split(":", 1)[1]
            if "Running Update" not in steps:
                st.pop(appid, None)
            else:
                st[appid]["paused"] = False
                st[appid]["step"] = "download" if "Downloading" in steps else \
                    "install" if any(w in steps for w in ("Staging", "Committing", "Verifying")) else "wait"
        elif appid in st and rest.startswith("state changed"):
            s = rest.split(":", 1)[1]
            if "Update Running" not in s:
                st[appid]["paused"] = True
    return st


def tail_lines(path, size=TAIL):
    with open(path, "rb") as f:
        f.seek(0, 2)
        n = f.tell()
        f.seek(max(n - size, 0))
        data = f.read().decode("utf-8", errors="ignore")
    lines = data.splitlines()
    return lines[1:] if n > size else lines


def steam_worker(put):
    sdir = steam_dir()
    if not sdir:
        put(("steam", []))
        return
    log_path = os.path.join(sdir, "logs", "content_log.txt")
    libs, libs_at = libraries(sdir), time.time()
    prev, last = {}, None
    while True:
        out = []
        try:
            if time.time() - libs_at > 600:
                libs, libs_at = libraries(sdir), time.time()
            act = active_from_log(tail_lines(log_path)) if os.path.exists(log_path) else {}
            now = time.time()
            for appid, a in act.items():
                acf = read_acf(libs, appid)
                done = int(acf.get("BytesDownloaded") or 0)
                total = int(acf.get("BytesToDownload") or 0) or a.get("total") or 0
                speed = None
                p = prev.get(appid)
                if p and now > p[1] and done >= p[0]:
                    speed = (done - p[0]) / (now - p[1])
                prev[appid] = (done, now)
                out.append({"id": appid, "name": acf.get("name") or f"AppID {appid}", "done": done, "total": total,
                            "speed": speed, "paused": a["paused"], "step": a.get("step", "wait")})
            prev = {k: v for k, v in prev.items() if k in act}
        except Exception as e:
            log.info("steam: %s", e)
        sig = [(d["id"], d["done"], d["paused"], d["step"]) for d in out]
        if sig != last or out:
            last = sig
            put(("steam", out))
        time.sleep(STEAM_EVERY)


def fmt_bytes(n):
    for unit, k in (("ГБ", 1 << 30), ("МБ", 1 << 20), ("КБ", 1 << 10)):
        if n >= k:
            return f"{n / k:.1f} {unit}"
    return f"{n} Б"
