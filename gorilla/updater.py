"""Self-update from GitHub Releases.

check:   GET the latest release, compare its tag with __version__.
install: download the release zip (sha256-verified when GitHub provides a digest), unpack it to a temp folder,
         then a small PowerShell script waits for Gorilla to exit, swaps the program files in the install folder
         and starts the new version. User data lives in %APPDATA%\\Gorilla and is never touched.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable

from . import __version__
from .config import APP_DIR

REPO = "kirakashin/gorilla-vocab"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
HEADERS = {"User-Agent": "Gorilla-updater", "Accept": "application/vnd.github+json"}
LOG = APP_DIR / "update.log"


class UpdateError(Exception):
    pass


def parse_version(tag: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", tag or "")
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(tag: str, current: str = __version__) -> bool:
    return parse_version(tag) > parse_version(current)


def fetch_latest(timeout: float = 10) -> dict:
    """Latest release info: version, notes, page url, zip asset url/size/sha256 (may be empty)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(API_LATEST, headers=HEADERS), timeout=timeout) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise UpdateError("Релизов пока нет." if e.code == 404 else f"GitHub ответил {e.code}") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise UpdateError(f"Нет связи с GitHub: {e}") from e
    asset = next((a for a in d.get("assets", []) if a.get("name", "").lower().endswith("-win64.zip")), None)
    digest = (asset or {}).get("digest") or ""
    return {
        "tag": d.get("tag_name", ""),
        "version": ".".join(map(str, parse_version(d.get("tag_name", "")))),
        "title": d.get("name") or d.get("tag_name", ""),
        "notes": d.get("body") or "",
        "page": d.get("html_url") or RELEASES_PAGE,
        "asset_url": (asset or {}).get("browser_download_url", ""),
        "asset_name": (asset or {}).get("name", ""),
        "size": (asset or {}).get("size", 0),
        "sha256": digest.split(":", 1)[1] if digest.startswith("sha256:") else "",
    }


def install_dir() -> Path:
    return Path(sys.executable).resolve().parent


def can_self_update() -> tuple[bool, str]:
    """Only the packaged exe can replace itself, and only if its folder is writable."""
    if not getattr(sys, "frozen", False):
        return False, "запуск из исходников — обнови через git pull"
    d = install_dir()
    if not (d / "_internal").is_dir():
        return False, "неожиданная структура папки программы"
    try:
        probe = d / ".gorilla-write-test"
        probe.write_text("x")
        probe.unlink()
    except OSError:
        return False, f"нет прав на запись в {d}"
    return True, ""


def download(info: dict, progress: Callable[[int, int], None] = lambda *_: None,
             cancelled: Callable[[], bool] = lambda: False) -> Path:
    """Download the release zip into a fresh temp dir; verify sha256 if GitHub provided it."""
    if not info.get("asset_url"):
        raise UpdateError("В релизе нет архива для Windows.")
    tmp = Path(tempfile.mkdtemp(prefix="gorilla-update-"))
    dest = tmp / (info["asset_name"] or "update.zip")
    h = hashlib.sha256()
    req = urllib.request.Request(info["asset_url"], headers={"User-Agent": HEADERS["User-Agent"]})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # follows GitHub's redirect to the CDN
            total = int(r.headers.get("Content-Length") or info.get("size") or 0)
            done = 0
            with open(dest, "wb") as f:
                while chunk := r.read(1 << 16):
                    if cancelled():
                        raise UpdateError("Отменено.")
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    progress(done, total)
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError(f"Скачивание прервалось: {e}") from e
    if info.get("sha256") and h.hexdigest().lower() != info["sha256"].lower():
        raise UpdateError("Контрольная сумма не совпала — архив повреждён, попробуй ещё раз.")
    return dest


def unpack(zip_path: Path) -> Path:
    """Extract and return the folder that contains Gorilla.exe."""
    out = zip_path.parent / "new"  # <tmp>/gorilla-update-xxx/new/Gorilla/Gorilla.exe
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():  # no absolute paths / '..' escapes
            p = Path(name)
            if p.is_absolute() or ".." in p.parts:
                raise UpdateError("Подозрительный путь в архиве — обновление отменено.")
        z.extractall(out)
    exe = next(out.rglob("Gorilla.exe"), None)
    if not exe or not (exe.parent / "_internal").is_dir():
        raise UpdateError("В архиве нет Gorilla.exe — обновление отменено.")
    return exe.parent


def _ps_quote(p: Path | str) -> str:
    return "'" + str(p).replace("'", "''") + "'"


SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$log = {log}
function Log($m) {{ Add-Content -LiteralPath $log -Value ("[{{0}}] {{1}}" -f (Get-Date -Format s), $m) }}
$dst = {dst}; $src = {src}; $tmp = {tmp}
$int = Join-Path $dst '_internal'; $bak = Join-Path $dst '_internal.old'
try {{
  Log 'update: waiting for Gorilla to exit'
  try {{ Wait-Process -Id {pid} -Timeout 90 }} catch {{ }}
  Start-Sleep -Milliseconds 700
  if (Test-Path -LiteralPath $bak) {{ Remove-Item -LiteralPath $bak -Recurse -Force }}
  for ($i = 0; $i -lt 30; $i++) {{
    try {{ Rename-Item -LiteralPath $int -NewName '_internal.old'; break }} catch {{ Start-Sleep -Milliseconds 500 }}
  }}
  if (Test-Path -LiteralPath $int) {{ throw 'program files are still in use' }}
  Get-ChildItem -LiteralPath $src | ForEach-Object {{ Copy-Item -LiteralPath $_.FullName -Destination $dst -Recurse -Force }}
  Remove-Item -LiteralPath $bak -Recurse -Force -ErrorAction SilentlyContinue
  Log 'update: done ({version})'
}} catch {{
  Log ('update FAILED: ' + $_)
  if ((Test-Path -LiteralPath $bak) -and -not (Test-Path -LiteralPath $int)) {{ Rename-Item -LiteralPath $bak -NewName '_internal' }}
}}
Start-Process -FilePath (Join-Path $dst 'Gorilla.exe')
Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
"""


def launch_installer(new_dir: Path, version: str, dst: Path | None = None, pid: int | None = None) -> None:
    """Start the detached PowerShell swap script. The caller must quit the app right after."""
    dst = dst or install_dir()
    tmp = next((p for p in new_dir.parents if p.name.startswith("gorilla-update-")), new_dir.parent)
    script = tmp / "install.ps1"
    script.write_text(SCRIPT.format(log=_ps_quote(LOG), dst=_ps_quote(dst), src=_ps_quote(new_dir),
                                    tmp=_ps_quote(tmp), pid=pid or os.getpid(), version=version),
                      encoding="utf-8-sig")
    # NB: not DETACHED_PROCESS — PowerShell without a console exits silently. A hidden console + own
    # process group is enough: Windows doesn't kill children when the parent (Gorilla) quits.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                      "-File", str(script)], creationflags=flags, close_fds=True)
