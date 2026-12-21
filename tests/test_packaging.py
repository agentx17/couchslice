"""The licence files that ship with the helper."""

from pathlib import Path

ROOT = Path(__file__).parent.parent
NOTICES = ("LICENSE", "NOTICE.md", "THIRD_PARTY_NOTICES.txt")


def test_the_build_ships_the_licence_files_next_to_the_exe():
    spec = (ROOT / "packaging" / "phone_print.spec").read_text("utf-8")
    for name in NOTICES:
        assert name in spec
    build = (ROOT / "packaging" / "build.ps1").read_text("utf-8")
    assert build.index("gen_notices.py") < build.index("-m PyInstaller")


def test_the_uninstaller_removes_the_licence_files():
    text = (ROOT / "packaging" / "installer.nsi").read_text("utf-8")
    uninstall = text.split('Section "un.Phone Print program"')[1].split("SectionEnd")[0]
    for name in NOTICES:
        assert f'Delete "$INSTDIR\\{name}"' in uninstall


def test_the_notices_cover_every_runtime_package_and_python():
    text = (ROOT / "packaging" / "THIRD_PARTY_NOTICES.txt").read_text("utf-8")
    for name in ("fastapi", "uvicorn", "pywinauto", "pillow", "numpy", "trimesh", "segno",
                 "cryptography", "python-multipart", "pyinstaller", "Python", "Tcl/Tk",
                 "Microsoft Visual C++ Runtime"):
        assert f"\n{name}\n" in text
    assert "not affiliated with or endorsed by Bambu Lab" in text
