"""Значки 20×20: готовые из набора Tabler (tabler.io/icons, лицензия MIT, © 2020-2024 Paweł Kuna), сохранены как маски прозрачности —
Tk не рисует SVG, а здесь цвет любой и края гладкие. image(имя, цвет) — картинка для холста или подписи."""
import base64
import struct
import tkinter as tk
import zlib

SIZE = 20
MASKS = {
    'auto': (
        'c-n=K-3`Pb41+V8H}f#P5i0f3qxm2K`lISD4-q&YPDsR$03HJ69=ss31k%=ov4ExyQC?QCMv;YZUBb>RCawfW9ms>67B>x@&J;%<'
        '@2FxrwX}KP{YfpR>v~%qvprPCW0tp>U;oy3U=q@~g92KJ|8{zhFEw#$X#'),
    'shirt': (
        'c-pm)u@wLz2tyq$n=x8O%Yg{eT3iamF9sfKy$H4=E+8epnj}l?z#;ufK^0ZvsgZ?A{D6>-%yY0dPex+4+su0uW9Pi=#|%fD6O^on'
        'w-TN<`~m2ASRM'),
    'moon': (
        'c-n=K!2!S^2m=|7%`#d>OF^)-K3YCXav*5-5$=ZoMWitZMG0x$Qs#+;p(Ys@Pi!<)l`q#ew(1w){Yqk6tD@=@4qM}Btiw=~(4OMF'
        'QM(XigAE|(>*OAO8r5#Q9J8>1=q38`S0euY^c@$>H(^l'),
    'fan1': (
        'c-noC+Y!JZ2m~pO&M56lBL@*-G!uT*9UhA!KcRXvIP7MOre?eYJU6sVAQRavfNL-m%L1lCyB|DEVuF_rUtlD|(oqaF6}xnALmNd-'
        'u<B_JdHu}WMv6_twFeu|?fhU_bg}P09q|Bsi*LF'),
    'fan2': (
        'c-noC!4<<W2tyf7n`tzSMg*~O+Vqu+?QcMWh(7_mnNoZ+$DyR}lFxzc1ha@?1ro)ySr<4}IQ^96q!e=7@k@?;%0h!a4NmEq#%`cu'
        'WoskF?JvM3#QJOI=EJz=;L%~LcJgCoRBC<Vd#Cud+KLOISaG}'),
    'lock': (
        'c-noC(GkEP3_=}^%@~c*(%LjOa##8A<3#~8#zBA+#w{8WXi)K->MU>Mr2LaHaAeb7Q!ON#P(@%S6_-5J81tDkIzxV9V^u*b46nEv'
        '>Z_-=&(iP8FDiFj+y'),
    'power': (
        'c-ocF!4<$D2m??@%OcK_1>A|zqAe=ap7iDy@{m$4PpyA5JMM4;H&L7>X7XMN%OX!R)f?Q*3z3Z<Yc1K%i0mgLY`r52c?|e=<d2A?'
        'Dbc{8lHu43aJ${o0YLme#Q'),
    'play': (
        'c-o!N-3fp|3<Kbdmd!F+Myq-p=%ojuef&u25AdO=ZdKY?*RoDz7@&w=271w95uG-aX^-~1*UTB_+b*mnG;d?O*X;)){?q|=vOqT'),
    'pause': (
        'c-qyFu?+w)48k}qpK+Q`Ym=c$=60$FguH?Dh_R&rw_1r*$#IZ6V!7JSuD6ZB5Sbny+_C{4zg!O'),
    'stop': (
        'c-muNpbR+F?}vhVxY&Or-~bV-hcSRU{zFyn|Bo={|Ng-zhRw|m$bN(CK!kw<g~7=H0Jt4Vtp'),
    'home': (
        'c-ozi!41GL2m>>kH}hzW=0YPNN!3ToBbbx1P{#OHknlt&4A<eD;|6nBV9QeLN@~eEnKRj&zb27wFx}c>%pGSCBMdvkKjvW+;Ri$?'
        'X{_o~QT6)27Yx~F+y'),
    'volume': (
        'c-p0p%MHLV2tygon|U-wbEzR})z6`74pH>{fkb>exT6%W3MI9K12N6eQaz}QomC#)A?H$^w7(Rf8OqPS5nXG&E<CXD5sTFTYR$mR'
        'V9YXW7ud$vo!zGC!TH0^5b^VDN<Leg'),
}
_made = {}


def image(name, color):
    """PhotoImage нужного цвета («#rrggbb»); готовые запоминаются — Tk сам их не держит."""
    if (name, color) not in _made:
        mask, rgb = zlib.decompress(base64.b85decode(MASKS[name])), bytes.fromhex(color[1:])
        rows = b"".join(b"\0" + b"".join(rgb + mask[y + x:y + x + 1] for x in range(SIZE)) for y in range(0, SIZE * SIZE, SIZE))

        def part(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        png = (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
               + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b""))
        _made[name, color] = tk.PhotoImage(data=base64.b64encode(png))
    return _made[name, color]
