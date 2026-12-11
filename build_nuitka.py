"""
Nuitka build for ClashAutoLoot (Windows) — the default release build.
(ClashAutoLoot.spec is the older PyInstaller build, kept only as a fallback.)

Nuitka compiles the app's Python to C and then to native code, so the exe holds no
Python bytecode for pyinstxtractor / decompilers to recover. Docstrings are stripped too.

Default output is a single exe. A one-file exe is a compressed payload that unpacks and runs
itself (the same shape as malware droppers), so antivirus engines flag it more often than a
standalone folder; --installer wraps that folder in an Inno Setup installer instead.

Bundles the same things as the PyInstaller spec:
  * templates/, assets/
  * tesseract.exe + sibling *.dll and tessdata/ from %TESSERACT_ROOT%
    (default C:\\Program Files\\Tesseract-OCR), in a tesseract/ subfolder: its libffi-8.dll
    etc. would collide with Python's own DLLs at the root. Found by app.utils.tesseract_env.

Usage:
    python build_nuitka.py               # single exe: dist/ClashAutoLoot-<version>.exe
    python build_nuitka.py --standalone  # just the folder: build/nuitka/main.dist/
    python build_nuitka.py --installer   # folder + installer: dist/ClashAutoLoot-Setup-<version>.exe
Needs: pip install nuitka ordered-set zstandard, MSVC (Visual Studio 2022 C++ tools), and for
the installer Inno Setup 6 (winget install JRSoftware.InnoSetup).
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TESS_ROOT = Path(os.environ.get("TESSERACT_ROOT", r"C:\Program Files\Tesseract-OCR"))
ICON = ROOT / "assets" / "clash_autoloot_logo.ico"
ISS = ROOT / "installer" / "ClashAutoLoot.iss"
OUT = ROOT / "build" / "nuitka"
DIST = ROOT / "dist"


def _version() -> str:
    text = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not m:
        raise SystemExit("Cannot read __version__ from app/__init__.py")
    return m.group(1)


def _numeric_version(version: str) -> str:
    """Windows version resources take up to 4 numbers only: "1.2.2-beta" -> "1.2.2"."""
    m = re.match(r"\d+(?:\.\d+){0,3}", version)
    if not m:
        raise SystemExit(f"__version__ {version!r} must start with a number like 1.2.3")
    return m.group(0)


def _find_iscc() -> Path | None:
    on_path = shutil.which("ISCC")
    if on_path:
        return Path(on_path)
    for base in (
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
    ):
        if base:
            cand = Path(base) / "Inno Setup 6" / "ISCC.exe"
            if cand.is_file():
                return cand
    return None


def _nuitka_cmd(version: str, onefile: bool) -> list[str]:
    tesseract_exe = TESS_ROOT / "tesseract.exe"
    tessdata = TESS_ROOT / "tessdata"
    if not tesseract_exe.is_file() or not tessdata.is_dir():
        raise SystemExit(
            f"Cannot bundle Tesseract from {TESS_ROOT}: need tesseract.exe and tessdata/.\n"
            "Install UB-Mannheim Tesseract OCR or set TESSERACT_ROOT."
        )

    cmd = [
        sys.executable, "-m", "nuitka",
        "app/main.py",
        "--mode=onefile" if onefile else "--mode=standalone",
        "--msvc=latest",
        "--assume-yes-for-downloads",
        "--enable-plugin=pyside6",
        "--include-qt-plugins=platforms,styles,imageformats",
        "--include-package=app",
        "--include-module=pytesseract",
        # h2 / hpack / hyperframe / zstandard are optional extras urllib3 only tries to import;
        # the app never uses them. cryptography must stay: it verifies signed license responses.
        "--nofollow-import-to=tkinter,customtkinter,PyInstaller,"
        "h2,hpack,hyperframe,zstandard",
        "--python-flag=no_docstrings",
        "--windows-console-mode=disable",
        "--include-data-dir=templates=templates",
        "--include-data-dir=assets=assets",
        f"--include-data-files={tesseract_exe}=tesseract/tesseract.exe",
        f"--include-data-dir={tessdata}=tesseract/tessdata",
        # Java debugging GUI shipped with UB-Mannheim tessdata; OCR doesn't need it.
        "--noinclude-data-files=tesseract/tessdata/*.jar",
        # OpenCV's ffmpeg plugin is only loaded for VideoCapture/VideoWriter, which the app
        # never uses (it only matches templates on screenshots). Saves ~28 MB.
        "--noinclude-dlls=cv2/opencv_videoio_ffmpeg*.dll",
        # Full version info: blank company/description fields raise antivirus suspicion.
        "--company-name=Clash Auto Loot",
        "--product-name=Clash Auto Loot",
        "--file-description=Clash Auto Loot",
        "--copyright=Copyright (c) Clash Auto Loot",
        f"--product-version={_numeric_version(version)}",
        f"--file-version={_numeric_version(version)}",
        f"--output-dir={OUT.relative_to(ROOT)}",
    ]
    if onefile:
        cmd += [
            # Unpack once to a fixed per-version folder in %LOCALAPPDATA% and reuse it, instead
            # of dropping and running fresh binaries from a random %TEMP% folder each launch.
            "--onefile-tempdir-spec={CACHE_DIR}/{COMPANY}/{PRODUCT}/{VERSION}",
            f"--output-filename=ClashAutoLoot-{version}.exe",
        ]
    else:
        # Stable name: the installed path never changes, so shortcuts survive upgrades.
        cmd.append("--output-filename=ClashAutoLoot.exe")
    for dll in sorted(TESS_ROOT.glob("*.dll")):
        cmd.append(f"--include-data-files={dll}=tesseract/{dll.name}")
    if ICON.is_file():
        cmd.append(f"--windows-icon-from-ico={ICON}")
    return cmd


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--standalone", action="store_true", help="build the standalone folder only")
    mode.add_argument("--installer", action="store_true", help="standalone folder + Inno Setup installer")
    args = ap.parse_args()
    onefile = not (args.standalone or args.installer)

    version = _version()
    standalone_dir = OUT / "main.dist"
    iscc = None
    if args.installer:
        iscc = _find_iscc()
        if iscc is None:  # fail before the long compile, not after
            raise SystemExit(
                "Inno Setup 6 not found (ISCC.exe). Install it with:\n"
                "    winget install -e --id JRSoftware.InnoSetup\n"
                "or rerun with --standalone."
            )
    if not onefile and standalone_dir.exists():
        shutil.rmtree(standalone_dir)  # no stale files from a previous build in the installer

    cmd = _nuitka_cmd(version, onefile)
    print("Running:", " ".join(cmd[:4]), "...", flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)
    DIST.mkdir(exist_ok=True)

    if onefile:
        target = DIST / f"ClashAutoLoot-{version}.exe"
        (OUT / f"ClashAutoLoot-{version}.exe").replace(target)
        print(f"Built {target} ({target.stat().st_size / 1e6:.1f} MB)")
        return

    if args.standalone:
        print(f"Built standalone folder {standalone_dir}")
        return

    iscc_cmd = [
        str(iscc),
        "/Q",
        f"/DAppVersion={version}",
        f"/DAppNumVersion={_numeric_version(version)}",
        f"/DSourceDir={standalone_dir}",
        f"/DOutputDir={DIST}",
        str(ISS),
    ]
    if ICON.is_file():
        iscc_cmd.insert(-1, f"/DIconFile={ICON}")
    print("Running Inno Setup ...", flush=True)
    subprocess.run(iscc_cmd, cwd=ROOT, check=True)
    target = DIST / f"ClashAutoLoot-Setup-{version}.exe"
    print(f"Built {target} ({target.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
