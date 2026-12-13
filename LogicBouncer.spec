# -*- mode: python ; coding: utf-8 -*-
"""
LogicBouncer.spec
PyInstaller build spec for Logic Bouncer.

Build with:
    pyinstaller LogicBouncer.spec

Output: dist/LogicBouncer.app
"""

import os
import sys
from PyInstaller.utils.hooks import collect_submodules, collect_data_files

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

VENV        = os.path.expanduser("~/logic-bouncer-env")
PYTHON_VER  = "python3.12"
SITE        = os.path.join(VENV, "lib", PYTHON_VER, "site-packages")

# Single source of truth for the version: bouncer/__init__.py
_ns = {}
exec(open(os.path.join("bouncer", "__init__.py")).read(), _ns)
VERSION = _ns["__version__"]

# ---------------------------------------------------------------------------
# Hidden imports — pyobjc frameworks register themselves dynamically
# ---------------------------------------------------------------------------

hidden_imports = [
    "ApplicationServices",
    "Cocoa",
    "Foundation",
    "Quartz",
    "CoreText",
    "objc",
    "tkinter",
    "tkinter.ttk",
    "tkinter.messagebox",
    "tkinter.filedialog",
    "bouncer",
    "bouncer.ax",
    "bouncer.logic",
    "bouncer.bounce",
    "bouncer.ui",
    "bouncer.updates",
]

# Collect all pyobjc submodules
for pkg in ["ApplicationServices", "Cocoa", "Foundation", "Quartz", "CoreText", "objc"]:
    hidden_imports += collect_submodules(pkg)

# ---------------------------------------------------------------------------
# Data files
# ---------------------------------------------------------------------------
# Tcl/Tk script libraries are auto-bundled by PyInstaller's _tkinter hook
# (as _tcl_data/_tk_data) — no manual bundling needed since Tk 9.

datas = []

# pyobjc framework data
datas += collect_data_files("ApplicationServices")
datas += collect_data_files("Cocoa")
datas += collect_data_files("objc")

# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hidden_imports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib", "numpy", "scipy", "PIL", "cv2",
        "IPython", "jupyter", "pandas",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

# ---------------------------------------------------------------------------
# Executable
# ---------------------------------------------------------------------------

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LogicBouncer",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,       # no terminal window
    disable_windowed_traceback=False,
    argv_emulation=False, # Must stay False: pumping Apple Events in the
                          # bootloader corrupts Tk 9 init when launched from
                          # Finder (NSMenuItem assertion crash in TkpInit)
    target_arch="arm64", # M-series Mac; change to "x86_64" or "universal2" if needed
    codesign_identity=None,
    entitlements_file="entitlements.plist",
)

# ---------------------------------------------------------------------------
# App bundle
# ---------------------------------------------------------------------------

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="LogicBouncer",
)

app = BUNDLE(
    coll,
    name="LogicBouncer.app",
    icon="AppIcon.icns",          # copy your .icns here before building
    bundle_identifier="com.bryandimaio.logicbouncer",
    version=VERSION,
    info_plist={
        "CFBundleName":              "Logic Bouncer",
        "CFBundleDisplayName":       "Logic Bouncer",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion":           VERSION,
        "NSHighResolutionCapable":   True,
        "LSMinimumSystemVersion":    "12.0",
        "CFProcessPath":             "@executable_path/../MacOS/LogicBouncer",
        # Accessibility usage description (required for AX API)
        "NSAccessibilityUsageDescription":
            "Logic Bouncer needs Accessibility access to read track names "
            "and control Logic Pro.",
        # Apple Events usage description (required for osascript)
        "NSAppleEventsUsageDescription":
            "Logic Bouncer sends keystrokes to Logic Pro to automate bouncing.",
    },
)
