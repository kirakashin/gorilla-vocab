"""Source languages of films: names, ffmpeg tags, auto-detection, dictionary links."""
from __future__ import annotations

import re
from urllib.parse import quote, quote_plus

# code -> (English name for the prompt, Russian name for the UI, ffmpeg/ISO-639 tags)
LANGS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "en": ("English", "английский", ("eng", "en")),
    "fr": ("French", "французский", ("fre", "fra", "fr")),
    "de": ("German", "немецкий", ("ger", "deu", "de")),
    "es": ("Spanish", "испанский", ("spa", "es")),
    "it": ("Italian", "итальянский", ("ita", "it")),
    "pt": ("Portuguese", "португальский", ("por", "pt")),
}
UI_NAMES = {"auto": "Авто (по дорожке и тексту)", "en": "English", "fr": "Français", "de": "Deutsch",
            "es": "Español", "it": "Italiano", "pt": "Português"}

_STOP = {
    "en": "the and you is it to that what this of have don't i'm we he she they was are not but with",
    "fr": "le la les et est je tu vous pas que c'est une des du il ne ça qui on mais pour avec elle suis",
    "de": "der die das und ist ich nicht du sie es ein eine zu was mit wir den auch auf mir bin hast",
    "es": "el la que de y es no los se por un una qué lo está en me te pero las con estoy para",
    "it": "il la che di e è non un una per sono cosa mi ti lo ho ma questo sei con gli della",
    "pt": "o a que de é não um uma você eu do da os se está em me isso com para mas ele sou",
}
_STOPSETS = {k: set(v.split()) for k, v in _STOP.items()}

# source-language placeholders that shouldn't break dedupe ("get away with something" == "get away with")
PLACEHOLDERS = (r"someone|somebody|something|sb|sth|one's|someone's|quelqu'un|qqn|qqch|quelque chose|"
                r"jemand|jemanden|jemandem|etwas|jdn|jdm|etw|alguien|algo|qualcuno|qualcosa|alguém")


def lang_from_tag(tag: str) -> str | None:
    tag = (tag or "").lower()
    for code, (_, _, tags) in LANGS.items():
        if tag in tags:
            return code
    return None


def detect(text: str) -> str:
    """Guess the language of subtitle text by stop-word hits. Defaults to English."""
    words = re.findall(r"[\w']+", text.lower().replace("’", "'"))[:20000]
    if not words:
        return "en"
    scores = {code: sum(w in s for w in words) for code, s in _STOPSETS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "en"


_NATIVE_REVERSO = {"russian": "russian", "ukrainian": "ukrainian", "german": "german", "spanish": "spanish",
                   "french": "french", "polish": "polish", "turkish": "turkish", "italian": "italian",
                   "portuguese": "portuguese", "english": "english"}
_NATIVE_CODE = {"russian": "ru", "ukrainian": "uk", "german": "de", "spanish": "es", "french": "fr",
                "polish": "pl", "kazakh": "kk", "turkish": "tr", "italian": "it", "portuguese": "pt"}


def links(term: str, lang: str, native: str) -> list[tuple[str, str]]:
    """Dictionary / context links for a term in the film's language. First one = default (Enter)."""
    q = re.sub(rf"\b({PLACEHOLDERS})\b", "", term.replace("’", "'"), flags=re.I)
    q = re.sub(r"\s+", " ", q).strip() or term
    # dictionaries want "bagnole", not "la bagnole"
    q = re.sub(r"^(?:(?:le|la|les|un|une|der|die|das|el|los|las|il|lo|gli|os|as)\s+|l')", "", q, flags=re.I) or q
    src = LANGS.get(lang, LANGS["en"])[0].lower()
    nat = native.lower()
    out: list[tuple[str, str]] = []
    if lang == "en":
        out.append(("Cambridge", f"https://dictionary.cambridge.org/search/direct/?datasetsearch=english&q={quote_plus(q)}"))
        if nat == "russian":
            out.append(("Cambridge EN→RU",
                        f"https://dictionary.cambridge.org/search/direct/?datasetsearch=english-russian&q={quote_plus(q)}"))
    elif lang == "fr":
        out.append(("Larousse", f"https://www.larousse.fr/dictionnaires/francais/{quote(q)}"))
    elif lang == "de":
        out.append(("Duden", f"https://www.duden.de/suchen/dudenonline/{quote(q)}"))
    elif lang == "es":
        out.append(("RAE", f"https://dle.rae.es/{quote(q)}"))
    elif lang == "it":
        out.append(("Treccani", f"https://www.treccani.it/vocabolario/ricerca/{quote(q)}/"))
    elif lang == "pt":
        out.append(("Priberam", f"https://dicionario.priberam.org/{quote(q)}"))
    if nat in _NATIVE_REVERSO and _NATIVE_REVERSO[nat] != src:
        out.append(("Reverso Context", f"https://context.reverso.net/translation/{src}-{_NATIVE_REVERSO[nat]}/{quote(q)}"))
    out.append(("Wiktionary", f"https://{lang if lang in LANGS else 'en'}.wiktionary.org/wiki/{quote(q.replace(' ', '_'))}"))
    if lang == "en":
        out.append(("Urban Dictionary (сленг)", f"https://www.urbandictionary.com/define.php?term={quote_plus(q)}"))
    out.append(("YouGlish (произношение)", f"https://youglish.com/pronounce/{quote(q)}/{src}"))
    out.append(("Google Translate",
                f"https://translate.google.com/?sl={lang}&tl={_NATIVE_CODE.get(nat, 'ru')}&text={quote_plus(term)}"))
    return out
