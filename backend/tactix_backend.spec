# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for TactiX Studio Backend (SPEC 3.7 & 9 Phase 3)
# Excludes plugins_dev and any dev-only AGPL/test packages.

block_cipher = None

a = Analysis(
    ['app/main.py'],
    pathex=['.'],
    binaries=[],
    datas=[
        ('../shared/positions.json', 'shared'),
        ('../shared/schemas', 'shared/schemas'),
        ('../shared/formation_slots.json', 'shared'),
        ('../shared/phase_config.json', 'shared'),
        ('../config/analytics.yaml', 'config'),
        ('app/render/styles.json', 'app/render'),
    ],
    hiddenimports=['uvicorn.logging', 'uvicorn.loops.auto', 'uvicorn.protocols.http.auto', 'uvicorn.lifespan.on'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['ultralytics', 'boxmot', 'kloppy', 'pytest', 'plugins_dev'],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='tactix-backend',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='tactix-backend',
)
