"""Chunk subtitle text, ask the LLM for vocabulary, merge/dedupe, add frequency + difficulty."""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Callable

from .config import CEFR_LEVELS, Settings
from .languages import LANGS, PLACEHOLDERS
from .llm import FatalLLMError, LLMError, complete

KINDS = ["word", "phrasal verb", "idiom", "expression", "collocation", "slang", "reference"]
KIND_RU = {
    "word": "слово",
    "phrasal verb": "фраз. глагол",
    "idiom": "идиома",
    "expression": "выражение",
    "collocation": "коллокация",
    "slang": "сленг",
    "reference": "отсылка",
}

SYSTEM = """You help a {native} speaker prepare to watch a film or TV episode in {source}.
You get a fragment of its {source} subtitles. Extract every {source} vocabulary item the viewer might NOT understand.

Include:
- single words at CEFR level {min_level} or above, in dictionary form (infinitive for verbs, singular for nouns; for languages with grammatical gender put the article before nouns, e.g. "la bagnole", "der Hund");
- ALL phrasal verbs / verbal expressions, idioms, set expressions, notable collocations and slang (incl. argot, verlan, regional slang), regardless of level;
- cultural references (brands, people, events, pop culture, wordplay) a non-native would likely miss.

Skip: names of characters/places (unless they are references worth explaining), interjections, \
plain basic words below {min_level}, and exact duplicates within the fragment.

For every item give:
- "term": canonical dictionary form, in {source} (multi-word items in base form, e.g. "get away with something", "avoir le cafard");
- "kind": one of {kinds};
- "cefr": A1..C2 for this sense (idioms/slang: how advanced a learner must be to know it);
- "meaning": short English explanation of the sense used HERE (max ~12 words);
- "translation": {native} translation of the sense used here (1-4 words, natural, not literal);
- "example": the subtitle line where it occurs, verbatim;
- "note": optional, very short, in {native}: register (rude/informal/regional/dated), wordplay, why it's tricky. Empty string if nothing.

Reply with JSON only: {{"items": [{{...}}, ...]}}"""


def _chunks(text: str, size: int) -> list[str]:
    out, cur, n = [], [], 0
    for line in text.splitlines():
        if n + len(line) > size and cur:
            out.append("\n".join(cur))
            cur, n = [], 0
        cur.append(line)
        n += len(line) + 1
    if cur:
        out.append("\n".join(cur))
    return out


def _parse_items(raw: str) -> list[dict]:
    """Parse {"items":[...]} — tolerant of code fences and truncated output (keeps complete objects)."""
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            data = data.get("items", [])
        return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []
    except json.JSONDecodeError:
        pass
    # salvage: decode objects one by one from the first '[' (handles truncated responses)
    start = raw.find("[")
    if start < 0:
        return []
    dec, i, items = json.JSONDecoder(), start + 1, []
    while i < len(raw):
        while i < len(raw) and raw[i] in " \r\n\t,":
            i += 1
        if i >= len(raw) or raw[i] != "{":
            break
        try:
            obj, i = dec.raw_decode(raw, i)
        except json.JSONDecodeError:
            break
        if isinstance(obj, dict):
            items.append(obj)
    return items


def norm_key(term: str) -> str:
    t = term.lower().replace("’", "'").strip().strip(".,!?\"'")
    t = re.sub(rf"\b({PLACEHOLDERS})\b", "", t)
    return re.sub(r"\s+", " ", t).strip()


def item_key(term: str, lang: str) -> str:
    """Key in the known-words DB. English keeps bare keys (backwards compatible), others are prefixed."""
    k = norm_key(term) or term.lower()
    return k if lang == "en" else f"{lang}:{k}"


_ARTICLES = re.compile(r"^(?:(?:le|la|les|un|une|der|die|das|ein|eine|el|los|las|il|lo|gli|i|o|os|as|a|the|to)\s+|l')",
                       re.I)


def _count_in_text(term: str, text_lower: str) -> int:
    base = _ARTICLES.sub("", norm_key(term)) or norm_key(term)
    words = [w for w in re.findall(r"[\w']+", base) if w]
    if not words:
        return 1
    if len(words) == 1:
        return max(1, len(re.findall(rf"\b{re.escape(words[0])}\w*", text_lower)))
    # multi-word: allow a couple of words in between ("get it away" etc.) — rough but useful
    pat = r"\b" + r"\W+(?:\w+\W+){0,2}?".join(re.escape(w) + r"\w*" for w in words)
    return max(1, len(re.findall(pat, text_lower)))


def difficulty(item: dict) -> float:
    """0..10, higher = harder. Mix of CEFR (from LLM) and rarity (wordfreq)."""
    lvl = CEFR_LEVELS.index(item["cefr"]) + 1 if item.get("cefr") in CEFR_LEVELS else 3.5
    zipf = item.get("zipf")
    if zipf is None:  # multi-word item: word frequencies say nothing, rely on CEFR (+ idioms/slang are sneaky)
        rarity = 3.0 if item.get("kind") in ("idiom", "slang", "reference") else 2.2
    else:
        rarity = max(0.0, 7.0 - zipf)  # zipf ~7 'the', ~3 rare, ~1 very rare
    return round(min(10.0, lvl * 1.1 + rarity * 0.6), 2)


def freq_label(zipf: float | None) -> str:
    if zipf is None:
        return "—"
    if zipf >= 5:
        return "очень частое"
    if zipf >= 4:
        return "частое"
    if zipf >= 3:
        return "среднее"
    if zipf >= 2:
        return "редкое"
    return "очень редкое"


def extract(
    text: str,
    settings: Settings,
    lang: str = "en",
    progress: Callable[[int, int, str], None] = lambda *_: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> tuple[list[dict], list[str]]:
    """Returns (items, errors). Non-empty errors = some fragments failed and the result is incomplete."""
    chunks =_chunks(text, max(1500, settings.chunk_chars))
    from wordfreq import zipf_frequency

    system = SYSTEM.format(
        native=settings.native_language, source=LANGS.get(lang, LANGS["en"])[0], min_level=settings.min_level,
        kinds=", ".join(f'"{k}"' for k in KINDS),
    )
    results: dict[int, list[dict]] = {}
    errors: list[str] = []
    done = 0
    progress(0, len(chunks), f"Отправляю {len(chunks)} фрагм. в {settings.provider} / {settings.model}…")

    def job(i: int, chunk: str) -> list[dict]:
        if cancelled():
            return []
        return _parse_items(complete(settings, system, f"Subtitle fragment {i + 1}/{len(chunks)}:\n\n{chunk}"))

    with ThreadPoolExecutor(max_workers=max(1, settings.parallel)) as pool:
        futs = {pool.submit(job, i, c): i for i, c in enumerate(chunks)}
        for fut in as_completed(futs):
            i = futs[fut]
            try:
                results[i] = fut.result()
            except FatalLLMError:
                for f in futs:
                    f.cancel()
                raise
            except LLMError as e:
                errors.append(str(e))
            except Exception as e:  # noqa: BLE001 — one odd fragment must not kill the rest
                errors.append(f"{type(e).__name__}: {e}")
            done += 1
            progress(done, len(chunks), f"Готово {done}/{len(chunks)}")
    if not results and errors:
        raise LLMError(errors[0])

    # merge in film order, dedupe by normalized term
    text_lower = text.lower().replace("’", "'")
    merged: dict[str, dict] = {}
    order = 0
    for i in sorted(results):
        for raw in results[i]:
            term = str(raw.get("term", "")).strip()
            if not term or len(term) > 80:
                continue
            key = item_key(term, lang)
            if key in merged:
                continue
            kind = str(raw.get("kind", "word")).lower().strip()
            cefr = str(raw.get("cefr", "")).upper().strip()[:2]
            item = {
                "key": key,
                "term": term,
                "kind": kind if kind in KINDS else "expression" if " " in term else "word",
                "cefr": cefr if cefr in CEFR_LEVELS else "",
                "meaning": str(raw.get("meaning", "")).strip(),
                "translation": str(raw.get("translation", "")).strip(),
                "example": str(raw.get("example", "")).strip(),
                "note": str(raw.get("note", "")).strip(),
                "order": order,
                "lang": lang,
            }
            bare = _ARTICLES.sub("", norm_key(term)) or norm_key(term) or term
            single = " " not in bare
            item["zipf"] = round(zipf_frequency(bare, lang if lang in LANGS else "en"), 2) if single else None
            item["count"] = _count_in_text(term, text_lower)
            item["difficulty"] = difficulty(item)
            merged[key] = item
            order += 1
    if errors:
        errors.insert(0, f"{len(errors)} из {len(chunks)} фрагм. не обработались")
    return list(merged.values()), errors
