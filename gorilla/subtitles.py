"""Load subtitle text from .srt/.vtt/.ass/.txt files or from video containers (via ffmpeg)."""
from __future__ import annotations

import glob
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .languages import lang_from_tag

SUB_EXT = {".srt", ".vtt", ".ass", ".ssa", ".txt", ".sub"}
VIDEO_EXT = {".mkv", ".mp4", ".avi", ".mov", ".m4v", ".webm", ".ts", ".wmv"}

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class SubtitleError(Exception):
    pass


def _decode(raw: bytes) -> str:
    # UTF-16 only with a BOM or lots of NUL bytes — otherwise any even-length cp1252 file "decodes" as CJK garbage
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or (raw and raw.count(0) > len(raw) * 0.3):
        try:
            return raw.decode("utf-16")
        except UnicodeError:
            pass
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("latin-1")


_TIME = re.compile(r"\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}\s*-->")
_TAG = re.compile(r"<[^>]+>|\{[^}]*\}")
_SDH = re.compile(r"\[[^\]]*\]|\([^)]*\)")  # [door creaks], (laughs)
_SPEAKER = re.compile(r"^[A-Z][A-Z .'\-]{1,25}:\s*")  # JOHN: hello


def _clean_line(line: str) -> str:
    line = _TAG.sub("", line)
    line = line.replace("\\N", " ").replace("\\n", " ")
    line = _SDH.sub("", line)
    line = line.replace("♪", "").replace("#", "")
    line = _SPEAKER.sub("", line.strip())
    line = re.sub(r"^\s*-\s*", "", line)
    return re.sub(r"\s+", " ", line).strip()


def parse_subtitles(text: str, ext: str = ".srt") -> list[str]:
    """Return cleaned dialogue lines in order."""
    lines: list[str] = []
    if ext in (".ass", ".ssa"):
        for raw in text.splitlines():
            if raw.startswith("Dialogue:"):
                parts = raw.split(",", 9)
                if len(parts) == 10:
                    lines.append(_clean_line(parts[9]))
    else:
        for raw in text.splitlines():
            s = raw.strip()
            if not s or s.isdigit() or _TIME.search(s) or s.startswith(("WEBVTT", "NOTE", "STYLE")):
                continue
            lines.append(_clean_line(s))
    out: list[str] = []
    for ln in lines:
        if ln and re.search(r"[A-Za-z]", ln) and (not out or out[-1] != ln):
            out.append(ln)
    return out


def find_ffmpeg() -> str | None:
    """Bundled ffmpeg.exe (release zip / ./vendor in dev) first, then PATH."""
    cands: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).parent
        cands += [exe_dir / "ffmpeg.exe", exe_dir / "_internal" / "ffmpeg.exe"]
        if hasattr(sys, "_MEIPASS"):
            cands.append(Path(sys._MEIPASS) / "ffmpeg.exe")
    cands.append(Path(__file__).resolve().parent.parent / "vendor" / "ffmpeg.exe")
    for c in cands:
        if c.exists():
            return str(c)
    return shutil.which("ffmpeg")


# "  Stream #0:2(eng): Subtitle: subrip (srt) (default)" / "Stream #0:3[0x4](eng): Subtitle: mov_text (tx3g ...)"
_STREAM = re.compile(r"Stream #0:(\d+)(?:\[\w+\])?(?:\((\w+)\))?: Subtitle: (\w+)(.*)")
_TITLE = re.compile(r"^\s+title\s*:\s*(.*)$", re.I)


def _sub_streams(ffmpeg: str, path: Path) -> list[dict]:
    r = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)], capture_output=True, creationflags=_NO_WINDOW)
    lines = r.stderr.decode(errors="replace").splitlines()
    streams = []
    for i, line in enumerate(lines):
        m = _STREAM.search(line)
        if not m:
            continue
        title = ""
        for nxt in lines[i + 1:i + 8]:
            if "Stream #" in nxt:
                break
            t = _TITLE.match(nxt)
            if t:
                title = t.group(1).strip().lower()
                break
        streams.append({"index": int(m.group(1)), "lang": (m.group(2) or "").lower(), "codec": m.group(3),
                        "title": title, "forced": "(forced)" in m.group(4)})
    if not streams and not any("Stream #" in ln for ln in lines):
        raise SubtitleError("ffmpeg не смог прочитать файл:\n" + "\n".join(lines[-5:]))
    return streams


TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}
_SIDECAR_EXT = (".srt", ".vtt", ".ass", ".ssa")


def list_sources(path: str | Path) -> list[dict]:
    """Subtitle sources for a video, best guess first.

    Each: {"id": "file:<path>" | "stream:<n>", "label": str, "lang": tag, "usable": bool}.
    Sidecar files (movie.srt, movie.en.srt, movie.fr.srt…) come first, then embedded tracks.
    Image-based tracks (PGS/VobSub) are listed as not usable so the user sees why.
    """
    path = Path(path)
    out: list[dict] = []
    for side in sorted(path.parent.glob(glob.escape(path.stem) + ".*")):
        if side.suffix.lower() in _SIDECAR_EXT and side != path:
            mid = side.name[len(path.stem):-len(side.suffix)]  # ".en", ".fr.forced", ""
            out.append({"id": f"file:{side}", "label": f"Файл рядом: {side.name}",
                        "lang": _lang_in_name(mid), "usable": True, "score": 20})
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        for st in _sub_streams(ffmpeg, path):
            usable = st["codec"] in TEXT_CODECS
            forced = st["forced"] or "forced" in st["title"]
            bits = [f"#{st['index']}", st["lang"] or "язык не указан"]
            if st["title"]:
                bits.append(st["title"])
            bits.append(st["codec"])
            if forced:
                bits.append("forced — только отдельные фразы")
            if not usable:
                bits.append("картинками, не подходит")
            sc = (10 if st["lang"] in ("eng", "en") else 5 if st["lang"] else 3)
            sc -= (8 if forced else 0) + (1 if "sdh" in st["title"] else 0) + (100 if not usable else 0)
            out.append({"id": f"stream:{st['index']}", "label": "Дорожка " + " · ".join(bits),
                        "lang": st["lang"], "usable": usable, "score": sc})
    out.sort(key=lambda x: -x["score"])
    return out


def _extract_from_video(path: Path, source_id: str | None) -> tuple[str, str]:
    sources = list_sources(path)
    if source_id is None:
        usable = [x for x in sources if x["usable"]]
        if not usable:
            if not find_ffmpeg():
                raise SubtitleError("Не найден ffmpeg — он нужен, чтобы достать субтитры из видео.\n"
                                    "Положи .srt рядом с видео или открой .srt напрямую.")
            raise SubtitleError("В видео нет текстовых субтитров (бывают только картинками — PGS/VobSub).\n"
                                "Скачай .srt отдельно (например, с opensubtitles) и открой его.")
        src = usable[0]
    else:
        src = next((x for x in sources if x["id"] == source_id), {"id": source_id, "lang": ""})
    if src["id"].startswith("file:"):
        return parse_text_file(Path(src["id"][5:])), src["lang"]
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise SubtitleError("Не найден ffmpeg — он нужен, чтобы достать субтитры из видео.")
    idx = src["id"].split(":", 1)[1]
    r = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(path), "-map", f"0:{idx}", "-f", "srt", "pipe:1"],
        capture_output=True, creationflags=_NO_WINDOW,
    )
    if r.returncode != 0 or not r.stdout:
        raise SubtitleError("ffmpeg не смог извлечь субтитры:\n" + r.stderr.decode(errors="replace")[-500:])
    return "\n".join(parse_subtitles(_decode(r.stdout), ".srt")), src["lang"]


def _lang_in_name(name: str) -> str:
    """'Movie.2.en' -> 'en', 'Dr.Who' -> '' : only dot-separated parts that are real language tags."""
    for part in reversed(name.lower().split(".")):
        if lang_from_tag(part):
            return part
    return ""


def parse_text_file(path: Path) -> str:
    ext = path.suffix.lower()
    text = _decode(path.read_bytes())
    if ext == ".txt":
        lines = [_clean_line(x) for x in text.splitlines()]
        return "\n".join(x for x in lines if x)
    return "\n".join(parse_subtitles(text, ext))


def load_any(path: str | Path, source_id: str | None = None) -> tuple[str, str]:
    """Return (cleaned dialogue text — one line per subtitle, language tag or "").

    For videos `source_id` comes from list_sources(); None = best guess.
    """
    path = Path(path)
    ext = path.suffix.lower()
    lang = ""
    if ext in VIDEO_EXT:
        text, lang = _extract_from_video(path, source_id)
    elif ext in SUB_EXT:
        text = parse_text_file(path)
        lang = _lang_in_name(path.stem)  # movie.fr.srt
    else:
        raise SubtitleError(f"Не знаю такой формат: {ext}")
    if len(text) < 50:
        raise SubtitleError("Текста почти нет — субтитры пустые или не распознались.")
    return text, lang
