"""Is a name written in a reference one of the people a record lists?

A record (Crossref, DataCite, refs.jacow.org) and a reference spell the same
person in different ways: "Döbert" and "Doebert", "Tomás García" and "Tomás",
"van der Meer" and "Meer". Those are the same person. Other differences are
the author's mistakes, or the record's:

* one letter slipped: "Xiao" for Xiang, "Papsh" for Papash (or the record's
  "Nordhiem" for Nordheim);
* the given name written as the family name: "G. Colwyn" for Colwyn Gulliford,
  "Z. Lianmin" for Lianmin Zheng.
"""

from __future__ import annotations

import difflib
import re
import unicodedata

#: A name a record garbled in its encoding ("BrÃ¼ndermann").
_GARBLED = re.compile(r"[?¿�]|Ã.|Â|â€")
_GERMAN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
                         "ß": "ss"})


def _ascii(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c))


def keys(name: str) -> set[str]:
    """The ways *name* may be written in plain letters: "Döbert" -> dobert, doebert."""
    out = set()
    for form in (name, (name or "").translate(_GERMAN)):
        key = re.sub(r"[^a-z]", "", _ascii(form).lower().replace("ø", "o").replace("ł", "l"))
        if key:
            out.add(key)
    return out


def _words(name: str) -> list[set[str]]:
    return [keys(w) for w in re.split(r"[\s\-]+", name or "") if len(w) > 2]


def readable(name: str) -> bool:
    """A name in Latin letters that the record did not garble."""
    return bool(name) and not _GARBLED.search(name) and bool(re.search(r"[A-Za-z]", _ascii(name)))


def same(a: str, b: str) -> bool:
    """*a* and *b* are one family name, however written ("Tomás García" is Tomás)."""
    ka, kb = keys(a), keys(b)
    if ka & kb:
        return True
    wa, wb = _words(a), _words(b)
    # a compound name and one of its parts: "Tomás García" / "Tomás", "van der Meer" / "Meer"
    return any(x & kb for x in wa) or any(y & ka for y in wb)


def slip(a: str, b: str) -> bool:
    """*a* is *b* with one letter or two wrong ("Xiao"/"Xiang", "Tomaás"/"Tomás")."""
    for x in keys(a):
        for y in keys(b):
            if min(len(x), len(y)) >= 4 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.8:
                return True
    return False


Person = tuple[str, str]          # (family, given) as the record writes them


def place(family: str, persons: list[Person]) -> tuple[str, int]:
    """How *family* (written) is among the record's *persons*: ("same", i), ("order", i)
    (the given name written as the family name), ("slip", i), or ("", -1)."""
    for i, (fam, _) in enumerate(persons):
        if same(family, fam):
            return "same", i
    for i, (_, given) in enumerate(persons):
        if given and any(same(family, g) for g in re.split(r"[\s.]+", given) if len(g) > 2):
            return "order", i
    for i, (fam, _) in enumerate(persons):
        if slip(family, fam):
            return "slip", i
    return "", -1


def is_among(family: str, persons: list[Person]) -> bool:
    """*family* is one of the record's people, however (mis)written."""
    return place(family, persons)[0] != ""


__all__ = ["keys", "same", "slip", "place", "is_among", "readable", "Person"]
