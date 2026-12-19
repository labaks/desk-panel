"""Карточка «Геймпад»: заряд подключённого сейчас геймпада. Карточка видна, только пока он есть.

Источники: заряд Bluetooth, который знает Windows (BLE-геймпады, напр. 8BitDo Ultimate), DualSense и
Nintendo Pro Controller / Joy-Con по HID, беспроводные Xbox через XInput.
"""
import ctypes
import time
from ctypes import Structure, byref
from ctypes.wintypes import DWORD

from comtypes import GUID

from .common import log

PAD_EVERY = 5
PAD_WORDS = ("controller", "gamepad", "8bitdo", "dualsense", "dualshock", "xbox", "joy-con", "геймпад")


class DEVPROPKEY(Structure):
    _fields_ = [("fmtid", GUID), ("pid", DWORD)]


DEVPKEY_FriendlyName = DEVPROPKEY(GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 14)
DEVPKEY_Connected = DEVPROPKEY(GUID("{83DA6326-97A6-4088-9453-A1923F573B29}"), 15)
DEVPKEY_BtBattery = DEVPROPKEY(GUID("{104EA319-6EE2-4701-BD47-8DDBF425BBE5}"), 2)


def _cm_prop(devinst, key):
    cm = ctypes.windll.cfgmgr32
    typ, size = ctypes.c_ulong(), ctypes.c_ulong(512)
    buf = ctypes.create_string_buffer(512)
    if cm.CM_Get_DevNode_PropertyW(devinst, byref(key), byref(typ), buf, byref(size), 0):
        return None
    if typ.value == 0x12:  # DEVPROP_TYPE_STRING
        return ctypes.wstring_at(buf)
    if typ.value in (0x03, 0x11):  # BYTE, BOOLEAN
        return buf.raw[0]
    return None


def bt_batteries():
    """Bluetooth-устройства, подключённые сейчас, у которых Windows знает заряд (то же число, что
    в «Параметры → Bluetooth»; обычно это BLE-устройства со службой Battery 0x180F)."""
    cm = ctypes.windll.cfgmgr32
    out = []
    for enum in ("BTHLE", "BTHENUM"):
        size, flt = ctypes.c_ulong(), 0x1 | 0x100  # FILTER_ENUMERATOR | FILTER_PRESENT
        if cm.CM_Get_Device_ID_List_SizeW(byref(size), enum, flt) or not size.value:
            continue
        buf = ctypes.create_unicode_buffer(size.value)
        if cm.CM_Get_Device_ID_ListW(enum, buf, size, flt):
            continue
        for did in buf[:size.value].split("\0"):
            if not did.upper().startswith(enum + "\\DEV_"):
                continue
            dn = DWORD()
            if cm.CM_Locate_DevNodeW(byref(dn), did, 0):
                continue
            pct = _cm_prop(dn, DEVPKEY_BtBattery)
            if pct is None or not _cm_prop(dn, DEVPKEY_Connected):
                continue
            out.append({"addr": did.split("\\")[1][4:].lower(), "pct": pct,
                        "name": _cm_prop(dn, DEVPKEY_FriendlyName) or did})
    return out


def _hid_reports(h, ms=400):
    end, out = time.time() + ms / 1000, []
    while time.time() < end and len(out) < 6:
        r = h.read(80, 100)
        if r:
            out.append(r)
    return out


def read_dualsense(hid, path):
    """DualSense: заряд в байте статуса (младшие 4 бита — десятки процентов, старшие — зарядка).
    По Bluetooth он есть только в расширенном отчёте 0x31 — включается чтением feature 0x05
    (так же делают Steam и драйвер Linux)."""
    h = hid.device()
    h.open_path(path)
    try:
        st = None
        for attempt in range(2):
            for r in _hid_reports(h):
                if r[0] == 0x31 and len(r) > 54:
                    st = r[54]
                elif r[0] == 0x01 and len(r) >= 64:  # USB
                    st = r[53]
            if st is not None or attempt:
                break
            h.get_feature_report(0x05, 41)
        if st is None:
            return None
        lvl, chg = st & 0x0F, st >> 4
        return {"pct": 100 if chg == 2 else min(lvl * 10 + 5, 100), "charging": chg in (1, 2)}
    finally:
        h.close()


def read_switch(hid, path):
    """Nintendo Pro Controller / Joy-Con: старшая тетрада 3-го байта отчётов 0x30/0x21/0x31 —
    уровень 0–8 (8 полный, 6 средний, 4 низкий, 2 критический), бит 0 — зарядка. В простом режиме
    (0x3F) заряда нет; режим не переключаем, чтобы не мешать Steam и играм — его включает Steam."""
    h = hid.device()
    h.open_path(path)
    try:
        for r in _hid_reports(h):
            if r[0] in (0x30, 0x21, 0x31) and len(r) > 2:
                b = r[2] >> 4
                return {"pct": {8: 100, 6: 60, 4: 30, 2: 10}.get(b & 0xE, 0), "charging": bool(b & 1),
                        "approx": True}
        return None
    finally:
        h.close()


def read_xinput():
    """Беспроводные Xbox-геймпады (XInput). Проводные и виртуальные (DS4Windows и т.п.) пропускаем."""
    out = []
    try:
        x = ctypes.windll.xinput1_4
    except OSError:
        return out

    class BAT(Structure):
        _fields_ = [("type", ctypes.c_ubyte), ("level", ctypes.c_ubyte)]
    for i in range(4):
        b = BAT()
        if x.XInputGetBatteryInformation(i, 0, byref(b)) == 0 and b.type in (2, 3):  # ALKALINE, NIMH
            out.append({"name": f"Xbox #{i + 1}", "pct": (5, 30, 65, 100)[min(b.level, 3)], "approx": True})
    return out


SONY_DS = {0x0CE6, 0x0DF2}            # DualSense, DualSense Edge
NINTENDO = {0x2009, 0x2006, 0x2007}   # Pro Controller, Joy-Con L/R


def read_pads(hid):
    """Все подключённые сейчас геймпады с известным зарядом: [{name, pct, charging?, approx?}]."""
    pads = []
    gp = [d for d in hid.enumerate() if d["usage_page"] == 1 and d["usage"] in (4, 5)] if hid else []
    paths = [d["path"].decode(errors="ignore").lower() for d in gp]
    try:
        for b in bt_batteries():
            if any(b["addr"] in p for p in paths) or any(w in b["name"].lower() for w in PAD_WORDS):
                pads.append({"name": b["name"], "pct": b["pct"]})
    except Exception as e:
        log.info("bt battery: %s", e)
    seen = set()
    for d in gp:
        key = (d["vendor_id"], d["product_id"], d["serial_number"])
        if key in seen:
            continue
        seen.add(key)
        fn = read_dualsense if d["vendor_id"] == 0x054C and d["product_id"] in SONY_DS else \
            read_switch if d["vendor_id"] == 0x057E and d["product_id"] in NINTENDO else None
        if not fn:
            continue
        try:
            r = fn(hid, d["path"])
        except Exception as e:
            log.info("pad %04x:%04x: %s", d["vendor_id"], d["product_id"], e)
            r = None
        if r:
            r["name"] = d["product_string"] or "геймпад"
            pads.append(r)
    pads += read_xinput()
    return pads


def pad_worker(put):
    try:
        import hid
    except ImportError:
        hid = None
    last = None
    while True:
        try:
            pads = read_pads(hid)
        except Exception:
            log.exception("pads")
            pads = []
        if pads != last:
            last = pads
            put(("pad", pads))
        time.sleep(PAD_EVERY)
