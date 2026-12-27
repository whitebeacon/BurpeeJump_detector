# -*- mode: python ; coding: utf-8 -*-
import sys
sys.path.insert(0, SPECPATH)
from bundle_config import binaries, datas, hiddenimports

a = Analysis(
    ["ui_camera.py"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="波比跳计数器最终版",
    icon="assets/jumpdet.ico",
    console=False,
    upx=False,
)
