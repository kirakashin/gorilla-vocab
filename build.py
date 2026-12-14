r"""Release build:dist/Gorilla/ (Gorilla.exe + _internal/ + ffmpeg.exe) and dist/Gorilla-<version>-win64.zip.

Usage:  .venv\Scripts\python build.py          (build.bat does exactly this)
Needs:  the venv from requirements.txt; internet on first run (pyinstaller + ffmpeg download, cached in vendor/).
"""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor"
DIST = ROOT / "dist" / "Gorilla"
# LGPL static build — a single ffmpeg.exe, no DLLs. https://github.com/BtbN/FFmpeg-Builds
FFMPEG_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-lgpl.zip"

# Qt parts the app never uses (we only need QtCore/QtGui/QtWidgets) — removed after PyInstaller collects them
QT_JUNK = ["opengl32sw.dll", "Qt6Pdf.dll", "Qt6Qml.dll", "Qt6QmlModels.dll", "Qt6QmlMeta.dll",
           "Qt6QmlWorkerScript.dll", "Qt6Quick.dll", "Qt6VirtualKeyboard.dll", "Qt6OpenGL.dll",
           "Qt6Svg.dll", "Qt6Network.dll", "translations", "plugins/tls", "plugins/networkinformation",
           "plugins/platforminputcontexts", "plugins/generic", "plugins/qmltooling"]


def run(*cmd: str) -> None:
    print(">", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)


def ensure_ffmpeg() -> Path:
    exe = VENDOR / "ffmpeg.exe"
    if exe.exists():
        return exe
    VENDOR.mkdir(exist_ok=True)
    print("Downloading ffmpeg (LGPL static build)…")
    with urllib.request.urlopen(FFMPEG_URL) as r:
        data = r.read()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            if name.endswith("bin/ffmpeg.exe"):
                exe.write_bytes(z.read(name))
            elif name.endswith("LICENSE.txt"):
                (VENDOR / "FFMPEG-LICENSE.txt").write_bytes(z.read(name))
    if not exe.exists():
        sys.exit("ffmpeg.exe not found in the downloaded archive")
    return exe


def make_icon() -> Path:
    ico = ROOT / "build" / "gorilla.ico"
    ico.parent.mkdir(exist_ok=True)
    code = ("import sys; from PySide6.QtWidgets import QApplication; app=QApplication([]); "
            "from gorilla.ui import app_icon; app_icon().pixmap(256,256).save(sys.argv[1])")
    subprocess.run([sys.executable, "-c", code, str(ico)], check=True, cwd=ROOT,
                   env={**__import__("os").environ, "QT_QPA_PLATFORM": "offscreen"})
    return ico


def main() -> None:
    from gorilla import __version__
    from gorilla.languages import LANGS as FILM_LANGS

    run(sys.executable, "-m", "pip", "install", "-q", "pyinstaller")
    ffmpeg = ensure_ffmpeg()
    ico = make_icon()
    import wordfreq
    wf_data = Path(wordfreq.__file__).parent / "data"
    sep = ";"
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", "--name", "Gorilla",
        "--icon", str(ico),
        # only the film languages we support (the full wordfreq data is ~60 MB)
        *[a for lang in FILM_LANGS for a in ("--add-data", f"{wf_data / f'large_{lang}.msgpack.gz'}{sep}wordfreq/data")],
        "--add-data", f"{wf_data / 'small_en.msgpack.gz'}{sep}wordfreq/data",
        "--collect-data", "langcodes",
        "--exclude-module", "tkinter", "--exclude-module", "unittest",
        "Gorilla.pyw")

    internal = DIST / "_internal"
    qt = internal / "PySide6"
    for junk in QT_JUNK:
        p = qt / junk
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()

    shutil.copy2(ffmpeg, DIST / "ffmpeg.exe")
    lic = VENDOR / "FFMPEG-LICENSE.txt"
    if lic.exists():
        shutil.copy2(lic, DIST / "FFMPEG-LICENSE.txt")
    shutil.copy2(ROOT / "LICENSE", DIST / "LICENSE.txt")
    (DIST / "README.txt").write_text(
        "Gorilla — словарь фильма до просмотра\r\n\r\n"
        "1. Запусти Gorilla.exe\r\n"
        "2. В Настройках выбери провайдера ИИ и вставь API-ключ\r\n"
        "3. Перетащи в окно фильм (.mkv/.mp4) или субтитры (.srt/.vtt/.ass)\r\n\r\n"
        "Настройки и база слов: %APPDATA%\\Gorilla\\\r\n"
        "ffmpeg.exe — FFmpeg (LGPL), https://ffmpeg.org, сборка https://github.com/BtbN/FFmpeg-Builds\r\n"
        "Исходники: https://github.com/kirakashin/gorilla-vocab\r\n",
        encoding="utf-8-sig")

    zpath = DIST.parent / f"Gorilla-{__version__}-win64.zip"
    if zpath.exists():
        zpath.unlink()
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in DIST.rglob("*"):
            z.write(f, Path("Gorilla") / f.relative_to(DIST))
    size = lambda p: sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / 2**20  # noqa: E731
    print(f"\nFolder: {DIST}  ({size(DIST):.0f} MB)\nZip:    {zpath}  ({zpath.stat().st_size / 2**20:.0f} MB)")


if __name__ == "__main__":
    main()
