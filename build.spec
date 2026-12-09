# -*- mode: python ; coding: utf-8 -*-
# Сборка: pyinstaller build.spec --noconfirm  ->  dist\LabelPrinter.exe
# Окно открывается без консоли. Версия — VERSION в version.py, время сборки пишется ниже.

import os
from datetime import datetime

from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs

os.makedirs('build', exist_ok=True)
build_info = os.path.join('build', 'build_info.txt')
with open(build_info, 'w', encoding='utf-8') as stamp:
    stamp.write(datetime.now().strftime('%d.%m.%Y %H:%M'))

reportlab_hiddenimports = collect_submodules('reportlab')

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[
        ('RCDevices.dll', '.'),
        # Зависимость RCDevices.dll (база тестов и калибровки). Без неё DLL прибора не загрузится.
        ('libmysql64.dll', '.'),
    ] + collect_dynamic_libs('pylibdmtx'),
    datas=[
        ('conf.toml', '.'),
        ('template51x25.pdf', '.'),
        (build_info, '.'),
    ] + collect_data_files('reportlab'),
    hiddenimports=[
        'PySide6.QtWidgets', 'PySide6.QtGui', 'PySide6.QtCore', 'PySide6.QtSvg',
        'requests',
        'hardware',
        'print_labels',
        'version',
        'PyPDF2',
        'PIL.Image',
        'PIL.ImageWin',
        'win32print',
        'win32ui',
        'pythoncom',
        'pywintypes',
        'toml',
        'pylibdmtx',
        'pylibdmtx.pylibdmtx',
    ] + reportlab_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='LabelPrinter',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
