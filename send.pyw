"""«Отправить» из Проводника на телефон или телевизор — просит об этом запущенную Панель (panel/share.py).

pythonw send.pyw phone|tv файлы…
python send.pyw --install    ярлыки в меню «Отправить» (правый клик по файлу); --uninstall — убрать
"""
import ctypes
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.path.join(os.path.expanduser("~"), "dombot-widget", "share.token")
SENDTO = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\SendTo")
LINKS = (("phone", "Домбот — на телефон", 42), ("tv", "Домбот — на телевизор", 15))  # значки imageres/shell32


def send(to, paths):
    with open(TOKEN, encoding="ascii") as f:
        port, token = f.read().split()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/send", headers={"X-Share-Token": token},
                                 data=json.dumps({"to": to, "paths": [os.path.abspath(p) for p in paths]}).encode())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    opener.open(req, timeout=10).close()


def install(remove=False):
    from comtypes.client import CreateObject
    shell = CreateObject("WScript.Shell", dynamic=True)
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    for to, title, icon in LINKS:
        path = os.path.join(SENDTO, title + ".lnk")
        if remove:
            if os.path.exists(path):
                os.remove(path)
            continue
        s = shell.CreateShortcut(path)
        s.TargetPath, s.Arguments = pyw, f'"{os.path.join(HERE, "send.pyw")}" {to}'
        s.WorkingDirectory, s.IconLocation = HERE, f"shell32.dll,{icon}"
        s.Save()


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] in (["--install"], ["--uninstall"]):
        install(a[0] == "--uninstall")
    elif len(a) >= 2 and a[0] in ("phone", "tv"):
        try:
            send(a[0], a[1:])
        except (OSError, ValueError):
            ctypes.windll.user32.MessageBoxW(None, "Панель рабочего стола не запущена — отправить некому.", "Домбот", 0x30)
    elif sys.stdout:
        print(__doc__)
