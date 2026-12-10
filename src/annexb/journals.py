"""A journal's name as Appendix B prints it: its ISO 4 abbreviation, Annex C's first.

In order:

1. Annex C of the JACoW style guide (the journals JACoW lists), by full name or
   abbreviation, ignoring case, full stops and "&"/"and";
2. the usual other ways of writing those journals ("Phys. Rev. ST Accel. Beams",
   "PRAB", "NIM A", "Nucl. Instr. Meth. A", "JINST");
3. Annex C again, allowing a typo (a letter wrong, missing or swapped);
4. abbrevIso (https://abbreviso.toolforge.org), the ISO 4 tool Appendix B cites [13];
5. JabRef's journal lists (18 000 journals), for when abbrevIso does not answer;
6. the journal's short title in the DOI's Crossref record.

A name none of these knows is kept as written and reported.
"""

from __future__ import annotations

import csv
import difflib
import io
import json
import re
import threading
import time
import urllib.parse
from pathlib import Path

_ANNEX_C_FILE = (Path(__file__).resolve().parents[1] / "knowledge" /
                 "jacow-paper-formatting-skill" / "references" / "journal-abbreviations.md")

#: Other ways of writing journals that Annex C lists (key -> Annex C abbreviation).
_VARIANTS = {
    "phys rev st accel beams": "Phys. Rev. Spec. Top. Accel. Beams",
    "phys rev stab": "Phys. Rev. Spec. Top. Accel. Beams",
    "prstab": "Phys. Rev. Spec. Top. Accel. Beams",
    "pr stab": "Phys. Rev. Spec. Top. Accel. Beams",
    "phys rev spec top accel beams": "Phys. Rev. Spec. Top. Accel. Beams",
    "physical review special topics accelerators and beams": "Phys. Rev. Spec. Top. Accel. Beams",
    "physical review special topics": "Phys. Rev. Spec. Top. Accel. Beams",
    "phys rev special topics accelerators and beams": "Phys. Rev. Spec. Top. Accel. Beams",
    "prab": "Phys. Rev. Accel. Beams", "pr ab": "Phys. Rev. Accel. Beams",
    "phys rev ab": "Phys. Rev. Accel. Beams", "phys rev accel beam": "Phys. Rev. Accel. Beams",
    "phys rev accelerators and beams": "Phys. Rev. Accel. Beams",
    "prl": "Phys. Rev. Lett.", "phys rev letters": "Phys. Rev. Lett.",
    "physical review letter": "Phys. Rev. Lett.",
    "nim a": "Nucl. Instrum. Methods Phys. Res. A", "nima": "Nucl. Instrum. Methods Phys. Res. A",
    "nim b": "Nucl. Instrum. Methods Phys. Res. B", "nimb": "Nucl. Instrum. Methods Phys. Res. B",
    "nucl instr meth a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instr meth phys res a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instr and meth a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instr and meth in phys res a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instrum meth a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instrum methods a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instrum meth phys res a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instrum methods phys res sect a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instrum methods phys res section a": "Nucl. Instrum. Methods Phys. Res. A",
    "nucl instr meth b": "Nucl. Instrum. Methods Phys. Res. B",
    "nucl instrum meth b": "Nucl. Instrum. Methods Phys. Res. B",
    "nucl instrum methods b": "Nucl. Instrum. Methods Phys. Res. B",
    "nucl instrum methods phys res sect b": "Nucl. Instrum. Methods Phys. Res. B",
    "nucl instrum meth phys res b": "Nucl. Instrum. Methods Phys. Res. B",
    "nucl instr meth": "Nucl. Instrum. Methods", "nucl instrum meth": "Nucl. Instrum. Methods",
    "nuclear instruments and methods in physics research a":
        "Nucl. Instrum. Methods Phys. Res. A",
    "nuclear instruments and methods in physics research b":
        "Nucl. Instrum. Methods Phys. Res. B",
    "nuclear instruments and methods in physics research section a":
        "Nucl. Instrum. Methods Phys. Res. A",
    "nuclear instruments and methods in physics research section b":
        "Nucl. Instrum. Methods Phys. Res. B",
    "jinst": "J. Instrum.", "j inst": "J. Instrum.", "journal of instrumentation": "J. Instrum.",
    "rev sci instr": "Rev. Sci. Instrum.", "rsi": "Rev. Sci. Instrum.",
    "review of scientific instruments": "Rev. Sci. Instrum.",
    "ieee trans nucl sci": "IEEE Trans. Nucl. Sci.",
    "ieee trans appl supercond": "IEEE Trans. Appl. Supercond.",
    "j synchrotron rad": "J. Synchrotron Radiat.", "j synchrotron radiation": "J. Synchrotron Radiat.",
    "nature comm": "Nat. Commun.", "nat comm": "Nat. Commun.",
    "nature communications": "Nat. Commun.", "nature physics": "Nat. Phys.",
    "nature photonics": "Nat. Photonics", "nat photon": "Nat. Photonics",
    "supercond sci tech": "Supercond. Sci. Technol.",
    "phys plasmas": "Phys. Plasmas", "physics of plasmas": "Phys. Plasmas",
    "opt express": "Opt. Express", "optics express": "Opt. Express",
    "science advances": "Sci. Adv.", "sci adv": "Sci. Adv.",
}

#: Where Annex C as printed is not ISO 4, which the guide says is mandatory ("the official
#: abbreviation of the journal, as mandated by the ISO 4 standard"): LTWA abbreviates
#: "Applied" as "Appl.", "Magnetics" as "Magn.", "Superconductivity" as "Supercond.",
#: "Communications" as "Commun."; "Plasmas" keeps its "s". Delete a line to follow Annex C.
ANNEX_C_ERRATA = {
    "App. Phys. A": "Appl. Phys. A", "App. Phys. B": "Appl. Phys. B",
    "App. Phys. B: Lasers Opt.": "Appl. Phys. B: Lasers Opt.",
    "App. Phys. Express": "Appl. Phys. Express", "App. Phys. Lett.": "Appl. Phys. Lett.",
    "App. Phys. Res.": "Appl. Phys. Res.", "App. Phys. Rev.": "Appl. Phys. Rev.",
    "App. Supercond.": "Appl. Supercond.", "IEEE Trans. Magnetics": "IEEE Trans. Magn.",
    "J. Superconductivity": "J. Supercond.", "Opt. Communic.": "Opt. Commun.",
    "Phys. Plasma": "Phys. Plasmas",
}

_lock = threading.Lock()
_annex: dict[str, str] | None = None
_annex_abbrevs: set[str] = set()
_annex_full_words: set[str] = set()      # every word of Annex C's full names


def _key(name: str) -> str:
    name = re.sub(r"<[^>]+>", "", name)
    name = name.replace("&", " and ").replace("–", "-").lower()
    name = re.sub(r"^\s*(?:the|il|la|le|les|lo|el|der|die|das)\s+", "", name)   # "Il Nuovo Cimento"
    name = re.sub(r"[.,:;()\"“”']", " ", name)
    name = re.sub(r"\s*-\s*", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def annex_c() -> dict[str, str]:
    """Annex C: key of the full name or of the abbreviation -> the abbreviation."""
    global _annex, _annex_abbrevs
    with _lock:
        if _annex is not None:
            return _annex
        table: dict[str, str] = {}
        try:
            lines = _ANNEX_C_FILE.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        for line in lines:
            m = re.match(r"\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*$", line)
            if not m or m.group(1) in ("Abbreviation",) or set(m.group(1)) <= {"-"}:
                continue
            printed, full = m.group(1).strip(), m.group(2).strip()
            abbreviation = ANNEX_C_ERRATA.get(printed, printed)
            _annex_abbrevs.add(abbreviation)
            _annex_full_words.update(_key(full).split())
            for name in (full, full.split(":")[0], abbreviation, printed):
                table.setdefault(_key(name), abbreviation)
        for k, v in _VARIANTS.items():
            table.setdefault(k, v)
        _annex = table
        return table


def in_annex_c(abbreviation: str) -> bool:
    annex_c()
    return abbreviation in _annex_abbrevs


# ---------------------------------------------------------------------------
# Online and offline ISO 4 sources
# ---------------------------------------------------------------------------

def _fetch_text(url: str, service: str) -> str | None:
    """A cached GET returning text, or None when the service does not answer."""
    import httpx

    from src.lookup_status import STATUS
    from src.refcheck import doi as registry

    hit = registry.CACHE.get(url)
    if hit:
        return hit["body"] if hit["status"] == 200 else ""
    with STATUS.attempt(service) as outcome:
        try:
            resp = httpx.get(url, timeout=15, follow_redirects=True,
                             headers={"User-Agent": "jacow-prescreen"})
        except Exception as exc:  # noqa: BLE001
            outcome.failed(f"{type(exc).__name__}: {exc}")
            return None
        if resp.status_code not in (200, 404):
            outcome.failed(f"HTTP {resp.status_code}")
            return None
        outcome.succeeded()
    body = resp.text if resp.status_code == 200 else ""
    registry.CACHE.put(url, resp.status_code, body)
    return body


def abbreviso(name: str) -> str | None:
    """abbrevIso's ISO 4 abbreviation of *name*; "" if it has none; None with no answer."""
    url = "https://abbreviso.toolforge.org/a/" + urllib.parse.quote(name.strip(), safe="")
    text = _fetch_text(url, "abbrevIso")
    if text is None:
        return None
    text = text.strip()
    if not text or len(text) > 2 * len(name) + 10 or "<" in text:
        return ""
    return text


_JABREF = ("general", "ieee", "acs", "mechanical")
_jabref: dict[str, str] | None = None
_jabref_abbrevs: set[str] = set()


def _jabref_table() -> dict[str, str]:
    """JabRef's lists, full name key -> abbreviation (downloaded once, kept 90 days)."""
    global _jabref, _jabref_abbrevs
    with _lock:
        if _jabref is not None:
            return _jabref
        from src.references import cache_dir
        path = cache_dir() / "jabref_journals.json"
        table: dict[str, str] = {}
        try:
            if time.time() - path.stat().st_mtime < 90 * 86400:
                table = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            table = {}
        if not table:
            for name in _JABREF:
                url = ("https://raw.githubusercontent.com/JabRef/abbrv.jabref.org/main/journals/"
                       f"journal_abbreviations_{name}.csv")
                text = _fetch_text(url, "JabRef")
                if not text:
                    continue
                for row in csv.reader(io.StringIO(text)):
                    if len(row) >= 2 and row[0] and row[1]:
                        table.setdefault(_key(row[0]), row[1].strip())
            if table:
                try:
                    path.write_text(json.dumps(table), encoding="utf-8")
                except OSError:
                    pass
        _jabref = table
        _jabref_abbrevs = set(table.values())
        _jabref_by_key.clear()
        for abbreviation in _jabref_abbrevs:
            k = _key(abbreviation)
            old = _jabref_by_key.get(k)
            if old is None or (abbreviation.count("."), -abbreviation.count(",")) > \
                    (old.count("."), -old.count(",")):
                # the dotted form, when two are listed; "J. Vac. Sci. Technol. A", not
                # "J. Vac. Sci. Technol., A"
                _jabref_by_key[k] = abbreviation
        return table


#: JabRef's abbreviations by their key (no periods, no case): "comput phys commun" ->
#: "Comput. Phys. Commun.".
_jabref_by_key: dict[str, str] = {}


def _dotted(written: str, key: str, online: bool) -> str:
    """The lists' own form of an abbreviation written without its periods or spaces
    ("Comput Phys Commun", "Med Phys", "Phys.Rev X"), or ""."""
    if not re.search(r"\b[A-Z][a-z]{0,8}\b(?!\.)|\.\S", written):
        return ""
    if online:
        _jabref_table()
        dotted = _jabref_by_key.get(key, "")
        # only the periods (and spaces) the author left out, never a comma or a word more
        if dotted and dotted != written and "." in dotted and \
                re.sub(r"[.\s]", "", dotted).lower() == re.sub(r"[.\s]", "", written).lower():
            return dotted
    return _with_periods(written)


_word_marks: dict[str, list[int]] | None = None


def _abbreviation_words() -> dict[str, list[int]]:
    """Each word of the lists' abbreviations: [times written with a period, without]
    ("Phys": [many, 0], "Methods": [0, many])."""
    global _word_marks
    with _lock:
        if _word_marks is not None:
            return _word_marks
    annex_c()
    marks: dict[str, list[int]] = {}
    for abbreviation in list(_annex_abbrevs) + list(_jabref_abbrevs):
        for word in abbreviation.split():
            bare = word.rstrip(".:,")
            if bare.isalpha():
                marks.setdefault(bare, [0, 0])[0 if word.rstrip(":,").endswith(".") else 1] += 1
    with _lock:
        _word_marks = marks
    return marks


_whole_counts: dict[str, int] | None = None


def _full_name_words() -> dict[str, int]:
    """How often each word is in the journals' full names (Annex C's, JabRef's), lower case."""
    global _whole_counts
    if _whole_counts is None:
        annex_c()
        counts: dict[str, int] = {w: 1 for w in _annex_full_words}
        for key in (_jabref or {}):
            for w in key.split():
                counts[w] = counts.get(w, 0) + 1
        _whole_counts = counts
    return _whole_counts


#: Words of a full title, not of an abbreviation (ISO 4 leaves them out)
_TITLE_WORDS = re.compile(r"\b(?:of|the|for|and|in|on|an|to|with|[Oo]f|The|For|And|In|On|An|To|With)\b")


def _with_periods(written: str) -> str:
    """An abbreviation written with no periods ("Nat Rev Phys", "Radiat Detect Technol
    Methods") with them where the lists put them: "Nat. Rev. Phys.", "Radiat. Detect.
    Technol. Methods"; "" when no word is a shortened one, or the name is a full title
    ("Progress In Electromagnetics Research"). A word gets its period only when the lists
    write it shortened far more often than whole ("Med." 189 times, "Med" once): "Methods",
    "Data", "Electron" (Electron. Lett., IEEE Trans. Electron Devices) stay as written."""
    words = written.split()
    if "." in written or len(words) < 2 or _TITLE_WORDS.search(written) or \
            not all(w[:1].isupper() for w in words):
        return ""
    marks = _abbreviation_words()
    whole = _full_name_words()
    out, changed = [], False
    for word in words:
        dotted, bare = marks.get(word, [0, 0])
        # a capital letter alone goes by the counts too: "J." (2211 to 1) takes its period,
        # a series letter ("Phys Rev A": "A" bare 126 times) does not; "CA", "EPJ" never
        if word.isalpha() and (len(word) == 1 or not word.isupper()) and dotted and \
                bare + whole.get(word.lower(), 0) <= max(1, dotted // 10):
            out.append(word + ".")
            changed = True
        else:
            out.append(word)
    return " ".join(out) if changed else ""


# ---------------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------------

_MINOR = {"of", "and", "on", "in", "the", "for", "to", "a", "an", "&", "at", "with", "de", "la"}


def _title_cased(name: str) -> str:
    """"IEEE transactions on neural networks" -> "IEEE Transactions on Neural Networks"."""
    words = name.split()
    return " ".join(w if (w.lower() in _MINOR and i) or not w[:1].islower() else
                    w[:1].upper() + w[1:] for i, w in enumerate(words))


def looks_abbreviated(name: str) -> bool:
    return bool(re.search(r"\b[A-Z][a-z]{0,8}\.(?:\s|$)", name)) or name.isupper()


_CONNECTORS = {"of", "and", "in", "on", "for", "the", "&", "de", "der", "für", "fur", "a", "b",
               "c", "d", "e"}


def listed(name: str) -> bool:
    """*name* is a journal JabRef's lists have (in full or abbreviated); False offline,
    when the lists were never downloaded."""
    from src.references import cache_dir
    if _jabref is None and not (cache_dir() / "jabref_journals.json").exists():
        return False
    table = _jabref_table()
    key = _key(name)
    return key in table or key in _jabref_by_key


def annex_c_knows(name: str) -> bool:
    """*name* is a journal Annex C lists (in full, abbreviated, or a usual variant)."""
    written = re.sub(r"\s+", " ", name).strip(" ,;")
    return bool(written) and _key(written) in annex_c()


def is_journal_name(name: str) -> bool:
    """*name* is a journal's name, not a title: one Annex C (or its usual variants)
    knows, or an abbreviation of capitalised words ("Phys. Rev. ST Accel. Beams",
    "Ann. Nucl. Energy", "NIM B", "PRAB") — never "Overview of the FLUKA code"."""
    written = re.sub(r"\s+", " ", name).strip(" ,;")
    if not written:
        return False
    if _key(written) in annex_c():
        return True
    words = written.split()
    if len(words) > 8 or not looks_abbreviated(written):
        return False
    return all(w[0].isupper() or not w[0].isalpha() or w.lower().strip(".:") in _CONNECTORS
               for w in words)


def _misspelt(key: str, known: str) -> bool:
    """*key* is *known* with a word misspelt ("instrumentaion"), not another journal of
    the family ("european physical journal plus" is not "… journal d")."""
    mine, theirs = key.split(), known.split()
    if len(mine) != len(theirs):
        return False
    differ = [(a, b) for a, b in zip(mine, theirs) if a != b]
    return len(differ) <= 1 and all(
        min(len(a), len(b)) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= 0.75
        for a, b in differ)


def _no_series_period(abbreviation: str) -> str:
    """"Proc. R. Soc. London A." -> "Proc. R. Soc. London A": a series letter at the end
    takes no period (the lists write "A" bare 126 times, with one 7), unlike "J."
    ("Eur. Phys. J.", "Astrophys. J."); nor a comma before it (JabRef's "J. Vac. Sci.
    Technol., A", "Mater. Sci. Eng., A": ISO 4 writes "J. Vac. Sci. Technol. A")."""
    abbreviation = re.sub(r"\.,\s+([A-Z])$", r". \1", abbreviation)
    m = re.search(r"\s([A-Z])\.$", abbreviation)
    if m:
        dotted, bare = _abbreviation_words().get(m.group(1), [0, 0])
        if bare > dotted:
            return abbreviation[:-1]
    return abbreviation


_full_by_abbreviation: dict[str, list[str]] | None = None


def full_names(name: str, *, online: bool = True) -> list[str]:
    """The full names a journal written short may stand for ("Front. Phys." ->
    "Frontiers in Physics"), as Annex C and JabRef's lists give them: a registry's search
    by the journal's name knows only the full one. A name already written out is itself."""
    global _full_by_abbreviation
    written = re.sub(r"\s+", " ", name).strip(" ,;")
    if not written:
        return []
    annex_c()
    jabref = _jabref_table() if online else {}
    with _lock:
        if _full_by_abbreviation is None or (online and not _full_by_abbreviation.get("", [])):
            table: dict[str, list[str]] = {"": ["jabref"] if jabref else []}
            try:
                lines = _ANNEX_C_FILE.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            for line in lines:
                m = re.match(r"\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*$", line)
                if not m or m.group(1) in ("Abbreviation",) or set(m.group(1)) <= {"-"}:
                    continue
                printed, full = m.group(1).strip(), m.group(2).strip()
                for abbreviation in {printed, ANNEX_C_ERRATA.get(printed, printed)}:
                    table.setdefault(_key(abbreviation), []).append(full)
            for full_key, abbreviation in jabref.items():
                names = table.setdefault(_key(abbreviation), [])
                if full_key not in (_key(n) for n in names):
                    names.append(full_key)
            _full_by_abbreviation = table
        table = _full_by_abbreviation
    out: list[str] = []
    if not looks_abbreviated(written):
        out.append(written)
    for key in dict.fromkeys((_key(written), _key(abbreviate(written, online=online)[0]))):
        for full in table.get(key, []) if key else []:
            if _key(full) not in (_key(x) for x in out):
                out.append(full)
    return out


def abbreviate(name: str, *, record_short: str = "", online: bool = True
               ) -> tuple[str, str, str]:
    """(the journal as Appendix B prints it, where that came from, a note for the editor)."""
    abbr, source, note = _abbreviate(name, record_short=record_short, online=online)
    if source and source != "Annex C":
        abbr = _no_series_period(abbr)
    return abbr, source, note


def _abbreviate(name: str, *, record_short: str = "", online: bool = True
                ) -> tuple[str, str, str]:
    written = re.sub(r"\s+", " ", name).strip(" ,;")
    written = re.sub(r"^(?:in|In)\s+", "", written)
    if not looks_abbreviated(written):
        written = written.rstrip(".")
    if not written:
        return "", "", ""
    table = annex_c()
    key = _key(written)
    if key in table:
        return table[key], "Annex C", ""
    # "Nuclear Instruments and Methods in Physics Research Section A: Accelerators, …"
    short_key = _key(re.split(r":\s", written)[0])
    if short_key in table:
        return table[short_key], "Annex C", ""
    close = [c for c in difflib.get_close_matches(key, list(table), n=3, cutoff=0.9)
             if abs(len(c) - len(key)) <= 3 and _misspelt(key, c)]
    if close and (len(close) == 1 or table[close[0]] == table[close[1]]) and len(key) > 8:
        return table[close[0]], "Annex C", f"“{written}” read as {table[close[0]]} (a typo)"
    abbreviated = looks_abbreviated(written)
    jabref = _jabref_table() if online else {}
    if key not in jabref:
        dotted = _dotted(written, key, online)
        if dotted:
            listed = _key(dotted) in table or dotted in _jabref_abbrevs
            return dotted, ("Annex C" if _key(dotted) in table else "JabRef" if listed
                            else "ISO 4"), ""
    if abbreviated:
        # Already abbreviated: abbrevIso would garble it ("Prog, Theor, Exp, Phys").
        if written in _jabref_abbrevs:
            return written, "JabRef", ""
        if key in jabref:
            return jabref[key], "JabRef", ""
        if record_short:
            return record_short, "Crossref", ""
    elif online:
        answer = abbreviso(_title_cased(written))
        if answer and "," not in answer.replace(written, ""):
            return answer, "abbrevIso", ""
    if key in jabref:
        return jabref[key], "JabRef", ""
    if record_short:
        return record_short, "Crossref", ""
    if looks_abbreviated(written):
        return written, "", (f"journal “{written}” is not in Annex C; check its ISO 4 "
                             "abbreviation")
    return written, "", f"journal “{written}” has no ISO 4 abbreviation in Annex C or online"


__all__ = ["abbreviate", "full_names", "annex_c", "annex_c_knows", "listed", "in_annex_c", "abbreviso",
           "looks_abbreviated", "is_journal_name"]
