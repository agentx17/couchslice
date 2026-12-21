# PyInstaller spec for PhonePrintHelper.exe (one folder, no console window).
# Build with packaging\build.ps1. Bambu Studio's AGPL source is NOT bundled:
# setup downloads it on the user's PC.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent

hiddenimports = (
    collect_submodules("uvicorn")      # loads its loops and protocols by name
    + collect_submodules("phone_print")
    + ["win32timezone"]
)
datas = collect_data_files("trimesh")

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["pytest", "httpx", "PyInstaller", "matplotlib", "IPython"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PhonePrintHelper",
    console=False,
    upx=False,
    # Runs as the signed-in user; it refuses to run elevated.
    uac_admin=False,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="PhonePrintHelper")

# Licence files next to PhonePrintHelper.exe, where people look for them (datas
# would land in _internal). build.ps1 writes THIRD_PARTY_NOTICES.txt first.
import shutil

for notice in (ROOT / "LICENSE", ROOT / "NOTICE.md",
               ROOT / "packaging" / "THIRD_PARTY_NOTICES.txt"):
    shutil.copy2(notice, Path(DISTPATH) / "PhonePrintHelper" / notice.name)
