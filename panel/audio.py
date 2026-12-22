"""Карточка «Звук»: устройства вывода (Core Audio) и смена устройства по умолчанию (IPolicyConfig)."""
import ctypes
from ctypes import POINTER, Structure, byref, c_float, c_ushort, c_void_p
from ctypes.wintypes import BOOL, DWORD, LPCWSTR, LPWSTR, UINT

import comtypes
from comtypes import COMMETHOD, GUID, HRESULT, IUnknown



class PROPERTYKEY(Structure):
    _fields_ = [("fmtid", GUID), ("pid", DWORD)]


class PROPVARIANT(Structure):
    _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort),
                ("val", c_void_p), ("pad", c_void_p)]


class IPropertyStore(IUnknown):
    _iid_ = GUID("{886d8eeb-8cf2-4446-8d02-cdba1dbdcf99}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(DWORD))),
        COMMETHOD([], HRESULT, "GetAt", (["in"], DWORD), (["out"], POINTER(PROPERTYKEY))),
        COMMETHOD([], HRESULT, "GetValue", (["in"], POINTER(PROPERTYKEY)), (["out"], POINTER(PROPVARIANT))),
        COMMETHOD([], HRESULT, "SetValue", (["in"], POINTER(PROPERTYKEY)), (["in"], POINTER(PROPVARIANT))),
        COMMETHOD([], HRESULT, "Commit"),
    ]


class IMMDevice(IUnknown):
    _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
    _methods_ = [
        COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID)), (["in"], DWORD), (["in"], c_void_p),
                  (["out"], POINTER(c_void_p))),
        COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], DWORD), (["out"], POINTER(POINTER(IPropertyStore)))),
        COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(LPWSTR))),
        COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(DWORD))),
    ]


class IMMDeviceCollection(IUnknown):
    _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
    _methods_ = [
        COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(UINT))),
        COMMETHOD([], HRESULT, "Item", (["in"], UINT), (["out"], POINTER(POINTER(IMMDevice)))),
    ]


class IMMDeviceEnumerator(IUnknown):
    _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    _methods_ = [
        COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], DWORD), (["in"], DWORD),
                  (["out"], POINTER(POINTER(IMMDeviceCollection)))),
        COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], DWORD), (["in"], DWORD),
                  (["out"], POINTER(POINTER(IMMDevice)))),
        COMMETHOD([], HRESULT, "GetDevice", (["in"], LPCWSTR), (["out"], POINTER(POINTER(IMMDevice)))),
        COMMETHOD([], HRESULT, "RegisterEndpointNotificationCallback", (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "UnregisterEndpointNotificationCallback", (["in"], c_void_p)),
    ]


class IAudioEndpointVolume(IUnknown):
    _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
    _methods_ = [COMMETHOD([], HRESULT, n) for n in (
        "RegisterControlChangeNotify", "UnregisterControlChangeNotify", "GetChannelCount", "SetMasterVolumeLevel",
        "SetMasterVolumeLevelScalar")] + [
        COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float)))] + [
        COMMETHOD([], HRESULT, n) for n in (
            "GetMasterVolumeLevelScalar", "SetChannelVolumeLevel", "SetChannelVolumeLevelScalar", "GetChannelVolumeLevel",
            "GetChannelVolumeLevelScalar")] + [
        COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL), (["in"], c_void_p)),
        COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL)))] + [
        COMMETHOD([], HRESULT, n) for n in ("GetVolumeStepInfo", "VolumeStepUp", "VolumeStepDown")] + [
        COMMETHOD([], HRESULT, "QueryHardwareSupport", (["out"], POINTER(DWORD)))]


class IPolicyConfig(IUnknown):
    """Недокументированный интерфейс панели «Звук» Windows (Win7–Win11), как в AudioSwitchWidget."""
    _iid_ = GUID("{F8679F50-850A-41CF-9C72-430F290290C8}")
    _methods_ = [COMMETHOD([], HRESULT, n) for n in (
        "GetMixFormat", "GetDeviceFormat", "ResetDeviceFormat", "SetDeviceFormat", "GetProcessingPeriod",
        "SetProcessingPeriod", "GetShareMode", "SetShareMode", "GetPropertyValue", "SetPropertyValue")] + [
        COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], LPCWSTR), (["in"], DWORD)),
        COMMETHOD([], HRESULT, "SetEndpointVisibility", (["in"], LPCWSTR), (["in"], DWORD)),
    ]


CLSID_Enumerator = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
CLSID_PolicyConfig = GUID("{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}")
PKEY_FriendlyName = PROPERTYKEY(GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 14)
PKEY_DeviceDesc = PROPERTYKEY(GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"), 2)
PKEY_FormFactor = PROPERTYKEY(GUID("{1da5d803-d492-4edd-8c23-e0c0ffee7f0e}"), 0)
_ole32 = ctypes.windll.ole32

# иконки Segoe MDL2 Assets — те же, что в AudioSwitchWidget
ICON_CHOICES = [("", "Колонки"), ("", "Наушники"), ("", "Гарнитура"),
                ("", "Монитор / ТВ"), ("", "Ноутбук"), ("", "Компьютер"),
                ("", "Телефон"), ("", "Микрофон"), ("", "Bluetooth"),
                ("", "Игры"), ("", "Музыка"), ("", "Видео"), ("", "Громкость")]


def _prop(store, key):
    try:
        pv = store.GetValue(byref(key))
    except Exception:
        return None
    try:
        if pv.vt == 31:  # VT_LPWSTR
            return ctypes.wstring_at(pv.val)
        if pv.vt == 19:  # VT_UI4
            return (pv.val or 0) & 0xFFFFFFFF
        return None
    finally:
        _ole32.PropVariantClear(byref(pv))


class Volume:
    """Громкость и «без звука» устройства вывода."""
    MAX_GAIN = 1000

    def __init__(self, device):
        p = device.Activate(byref(IAudioEndpointVolume._iid_), comtypes.CLSCTX_ALL, None)
        self.v = ctypes.cast(p, POINTER(IAudioEndpointVolume))
        hw = self.v.QueryHardwareSupport()
        # своего регулятора у устройства нет — громкость убавляет сама Windows, и запись звука получает его уже тихим
        self.soft_volume, self.can_mute = not hw & 1, bool(hw & 2)

    def muted(self):
        return bool(self.v.GetMute())

    def mute(self, on):
        self.v.SetMute(on, None)

    def gain(self):
        """Во сколько раз усилить запись, чтобы она не зависела от громкости компьютера."""
        return min(10 ** (-self.v.GetMasterVolumeLevel() / 20), self.MAX_GAIN) if self.soft_volume else 1.0


class Audio:
    def __init__(self):
        comtypes.CoInitialize()
        self.en = comtypes.CoCreateInstance(CLSID_Enumerator, IMMDeviceEnumerator, comtypes.CLSCTX_ALL)

    def devices(self):
        try:
            default = self.en.GetDefaultAudioEndpoint(0, 1).GetId()  # eRender, eMultimedia
        except Exception:
            default = None
        coll = self.en.EnumAudioEndpoints(0, 1)  # eRender, DEVICE_STATE_ACTIVE
        out = []
        for i in range(coll.GetCount()):
            d = coll.Item(i)
            did = d.GetId()
            name = short = None
            ff = 10
            try:
                st = d.OpenPropertyStore(0)
                name, short = _prop(st, PKEY_FriendlyName), _prop(st, PKEY_DeviceDesc)
                ff = _prop(st, PKEY_FormFactor) or 10
            except Exception:
                pass
            out.append({"id": did, "name": name or did, "short": short or "", "ff": ff, "default": did == default})
        return out

    @staticmethod
    def set_default(did):
        pc = comtypes.CoCreateInstance(CLSID_PolicyConfig, IPolicyConfig, comtypes.CLSCTX_ALL)
        for role in (0, 1, 2):
            pc.SetDefaultEndpoint(did, role)

    @staticmethod
    def auto_icon(d):
        n = (d["name"] + " " + d["short"]).lower()
        if any(w in n for w in ("hands-free", "headset", "гарнитур")):
            return ""
        if any(w in n for w in ("headphone", "наушник", "airpods", "buds")):
            return ""
        return {3: "", 5: "", 6: "", 9: "", 7: "", 8: "",
                1: "", 2: ""}.get(d["ff"], "")
