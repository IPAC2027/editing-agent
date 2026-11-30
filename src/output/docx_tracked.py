"""Write a ``.docx`` whose changes are Word's own tracked changes.

Why this exists
---------------
Word is the format most JACoW submissions arrive in, and the previous pipeline
abandoned it: for a Word paper it produced an HTML page of before/after cards
and no corrected document at all.  An editor's only option was to read the
suggestion in a browser and retype it into Word by hand.

A ``.docx`` containing ``w:ins`` and ``w:del`` runs opens in Word (and
LibreOffice, and Pages) with the Accept and Reject buttons the editor already
uses every day — one per edit, each attributable, each individually reversible,
with no new interface to learn and no export step.  ``python-docx`` was already
a dependency; it does not model revisions itself, so this module writes the
revision XML directly.

The mapping is deliberately literal:

* one :class:`~src.edits.Edit` becomes one ``w:del`` / ``w:ins`` pair;
* the revision author is ``JACoW prescreen (<CHECK-ID>)``, so Word's reviewing
  pane groups changes by the rule that produced them and the editor can accept
  every ``FMT-UNIT-01`` at once;
* character formatting is carried across from the character each fragment came
  from, so an italic journal title stays italic.

Corrections are written *in place* (:func:`apply_spans`): only the runs holding
the changed words are wrapped in ``w:del``, and the new words go beside them in
a ``w:ins``. Everything else in the paragraph — links, equations, fields,
pictures, the formatting of untouched words — is left exactly as it was. A
paragraph is located and read through :mod:`src.parser.docx_text`, so a span
computed by a check is the span written here.
"""

from __future__ import annotations

from collections.abc import Sequence
import copy
import difflib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

try:
    import docx
    from docx.oxml.ns import qn
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "python-docx is required to write tracked changes. "
        "Install with: uv add python-docx"
    ) from exc

from src.edits import Edit
from src.parser.docx_text import body_paragraphs, read_paragraph

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@dataclass
class ParagraphRewrite:
    """A paragraph's new text, to express as tracked changes.

    *spans* (``start``, ``end``, new text, on *before*) are the exact changes
    when the caller knows them; otherwise they are worked out from a word diff
    of *before* and *after*.
    """

    paragraph_index: int
    before: str
    after: str
    author: str = "JACoW prescreen"
    note: str = ""
    spans: list[tuple[int, int, str]] | None = None


def _revision_id() -> int:
    """Monotonic revision ids; Word only requires them to be unique."""
    _revision_id.counter += 1  # type: ignore[attr-defined]
    return _revision_id.counter  # type: ignore[attr-defined]


_revision_id.counter = 1000  # type: ignore[attr-defined]


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _char_formats(paragraph) -> list:
    """One ``rPr`` element (or None) per character of the paragraph's text."""
    formats: list = []
    for run in paragraph.runs:
        rpr = run._element.find(qn("w:rPr"))
        formats.extend([rpr] * len(run.text))
    return formats


# python-docx renders a <w:tab/> element as "\t" and a <w:br/> as "\n" when it
# reads a paragraph, so those characters arrive here standing for elements
# rather than for literal text.  Writing them back as literal characters
# inside <w:t> looks right in a text dump but is not the same document: a
# numbered reference list uses a real tab element against a tab stop to get
# its hanging indent, and a literal tab does not honour it.
_ELEMENT_CHARS = {"\t": "w:tab", "\n": "w:br", "\v": "w:br"}


def _make_run(text: str, rpr, *, deleted: bool):
    """Build a ``w:r`` carrying *text*, as delText when *deleted*.

    Tabs and line breaks are emitted as the elements Word uses for them, so a
    rewritten paragraph keeps the layout of the one it replaced.
    """
    from docx.oxml import OxmlElement

    run = OxmlElement("w:r")
    if rpr is not None:
        run.append(copy.deepcopy(rpr))

    buffer: list[str] = []

    def _flush() -> None:
        if not buffer:
            return
        node = OxmlElement("w:delText" if deleted else "w:t")
        node.set(qn("xml:space"), "preserve")
        node.text = "".join(buffer)
        run.append(node)
        buffer.clear()

    for char in text:
        tag = _ELEMENT_CHARS.get(char)
        if tag is None:
            buffer.append(char)
            continue
        _flush()
        run.append(OxmlElement(tag))
    _flush()
    return run


def _runs_for_range(text: str, start_char: int, formats: list, *, deleted: bool) -> list:
    """Split *text* into runs so each keeps the formatting it had in the source.

    Emitting one run for a whole diff segment would flatten formatting: an
    italic journal title inside an unchanged segment would come back upright,
    silently editing the document while claiming to leave it alone.  So the
    segment is cut wherever the character-level ``rPr`` changes.
    """
    if not text:
        return []
    runs = []
    segment_start = 0
    current = formats[start_char] if 0 <= start_char < len(formats) else None
    for offset in range(1, len(text)):
        index = start_char + offset
        rpr = formats[index] if 0 <= index < len(formats) else None
        if rpr is not current:
            runs.append(_make_run(text[segment_start:offset], current, deleted=deleted))
            segment_start = offset
            current = rpr
    runs.append(_make_run(text[segment_start:], current, deleted=deleted))
    return runs


def _wrap_revision(tag: str, runs: list, author: str):
    from docx.oxml import OxmlElement

    element = OxmlElement(tag)
    element.set(qn("w:id"), str(_revision_id()))
    element.set(qn("w:author"), author)
    element.set(qn("w:date"), _timestamp())
    for run in runs:
        element.append(run)
    return element


# ---------------------------------------------------------------------------
# In place: only the changed words become revisions
# ---------------------------------------------------------------------------

#: Words, spaces and single symbols; a URL or DOI is one token, so a link is
#: shown replaced whole rather than in fragments.
_DIFF_TOKEN_RE = re.compile(r"(?:https?://|doi:|www\.)\S+|\s+|\w+|[^\w\s]", re.IGNORECASE)


def diff_spans(before: str, after: str) -> list[tuple[int, int, str]]:
    """``(start, end, new text)`` turning *before* into *after*, word by word."""
    a, b = _DIFF_TOKEN_RE.findall(before), _DIFF_TOKEN_RE.findall(after)
    offsets = [0]
    for token in a:
        offsets.append(offsets[-1] + len(token))
    spans = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag != "equal":
            spans.append((offsets[i1], offsets[i2], "".join(b[j1:j2])))
    return spans


def _content(run) -> list:
    return [child for child in run if child.tag != qn("w:rPr")]


def _split_run_before(run, node) -> None:
    """Move *node* and what follows it in *run* into a new run just after it."""
    from docx.oxml import OxmlElement

    children = _content(run)
    if not children or node is children[0] or node not in children:
        return
    new = OxmlElement("w:r")
    rpr = run.find(qn("w:rPr"))
    if rpr is not None:
        new.append(copy.deepcopy(rpr))
    for child in children[children.index(node):]:
        new.append(child)
    run.addnext(new)


def _split_at(p, position: int) -> None:
    """Make *position* (in the paragraph's text) fall between two runs."""
    from docx.oxml import OxmlElement

    model = read_paragraph(p)
    for piece in model.pieces:
        if piece.text and piece.start < position < piece.end and piece.run is not None:
            node, cut = piece.node, position - piece.start
            text = node.text or ""
            node.text = text[:cut]
            node.set(qn("xml:space"), "preserve")
            rest = OxmlElement("w:t")
            rest.set(qn("xml:space"), "preserve")
            rest.text = text[cut:]
            node.addnext(rest)
            _split_run_before(piece.run, rest)
            return
    for piece in model.pieces:
        if not piece.text or piece.run is None:
            continue
        if piece.end == position:
            following = piece.node.getnext()
            if following is not None:
                _split_run_before(piece.run, following)
        elif piece.start == position:
            _split_run_before(piece.run, piece.node)


def _plain_rpr(rpr):
    """*rpr* without a hyperlink character style, for text added after a link."""
    if rpr is None:
        return None
    rpr = copy.deepcopy(rpr)
    for style in rpr.findall(qn("w:rStyle")):
        if "hyperlink" in (style.get(qn("w:val")) or "").lower():
            rpr.remove(style)
    return rpr


def _top_level(p, element):
    while element.getparent() is not None and element.getparent() is not p:
        element = element.getparent()
    return element


def _apply_span(p, start: int, end: int, after: str, author: str) -> int:
    from docx.oxml import OxmlElement

    if start == end:
        _split_at(p, start)
        model = read_paragraph(p)
        point = model.insertion_point(start)
        if point is None or not after:
            return 0
        piece, side = point
        rpr = piece.run.find(qn("w:rPr"))
        anchor, where = piece.run, side
        if side == "after":
            same = [q for q in model.pieces if q.container is piece.container and q.text]
            if piece.container is not model.paragraph and same and same[-1].end == start:
                anchor, rpr = _top_level(p, piece.container), _plain_rpr(rpr)
            elif piece.field >= 0 and piece.field in model.field_ends and \
                    max(q.end for q in model.pieces if q.field == piece.field) == start:
                anchor, rpr = model.field_ends[piece.field], _plain_rpr(rpr)
        inserted = _wrap_revision("w:ins", [_make_run(after, rpr, deleted=False)], author)
        if where == "after":
            anchor.addnext(inserted)
        else:
            anchor.addprevious(inserted)
        return 1

    _split_at(p, start)
    _split_at(p, end)
    model = read_paragraph(p)
    pieces = model.pieces_in(start, end)
    runs: list = []
    for piece in pieces:
        if piece.run is not None and piece.run not in runs:
            runs.append(piece.run)
    if not runs:
        return 0
    rpr = runs[0].find(qn("w:rPr"))
    wrappers = []
    for run in runs:
        for node in run.findall(qn("w:t")):
            gone = OxmlElement("w:delText")
            gone.set(qn("xml:space"), "preserve")
            gone.text = node.text
            node.addprevious(gone)
            run.remove(node)
        wrapper = _wrap_revision("w:del", [], author)
        run.addprevious(wrapper)
        wrapper.append(run)
        wrappers.append(wrapper)
    if after:
        containers = {id(piece.container) for piece in pieces}
        anchor = wrappers[-1] if len(containers) == 1 else _top_level(p, wrappers[-1])
        if anchor is not wrappers[-1]:
            rpr = _plain_rpr(rpr)
        anchor.addnext(_wrap_revision("w:ins", [_make_run(after, rpr, deleted=False)], author))
    return 1


def apply_spans(p, spans: Sequence[tuple[int, int, str]], author: str) -> int | None:
    """Write *spans* (on the text of the ``w:p`` *p*) as tracked changes, in place.

    All or nothing: ``None``, with the paragraph untouched, when any span
    overlaps another or touches text that cannot be rewritten
    (:meth:`~src.parser.docx_text.ParagraphText.editable`). Otherwise the
    number of changes written.
    """
    model = read_paragraph(p)
    ordered = sorted(spans, key=lambda s: (s[0], s[1]))
    for (a1, b1, _x), (a2, b2, _y) in zip(ordered, ordered[1:]):
        if a2 < b1 or (a1 == b1 == a2 == b2):
            return None
    if not all(model.editable(a, b) for a, b, _after in ordered):
        return None
    written = 0
    for a, b, after in reversed(ordered):        # from the end: earlier offsets hold
        if a == b and not after:
            continue
        written += _apply_span(p, a, b, after, author)
    return written


def _rewrite_paragraph(paragraph, rewrite: ParagraphRewrite) -> int:
    """Write *rewrite* into *paragraph* as tracked changes.

    In place when the paragraph still reads as *rewrite.before*; a paragraph
    whose text was taken another way (an older preparation) falls back to the
    whole-paragraph rewrite below.
    """
    model = read_paragraph(paragraph._p)
    if model.text == rewrite.before:
        spans = rewrite.spans
        if spans is not None:
            rebuilt = rewrite.before
            for a, b, new in sorted(spans, key=lambda s: s[0], reverse=True):
                rebuilt = rebuilt[:a] + new + rebuilt[b:]
            if rebuilt != rewrite.after:
                spans = None
        if spans is None:
            spans = diff_spans(rewrite.before, rewrite.after)
        if not spans:
            return 0
        return apply_spans(paragraph._p, spans, rewrite.author) or 0
    return _rebuild_paragraph(paragraph, rewrite)


def _rebuild_paragraph(paragraph, rewrite: ParagraphRewrite) -> int:
    """Replace *paragraph*'s content with a tracked before/after diff.

    Returns the number of revision blocks written.  The diff is computed on
    word boundaries rather than characters so the reviewing pane shows whole
    words changing, which is what an editor wants to judge.
    """
    from docx.oxml import OxmlElement

    formats = _char_formats(paragraph)
    original = "".join(run.text for run in paragraph.runs)
    if original != rewrite.before and paragraph._element.findall(qn("w:hyperlink")):
        # A paragraph holding a hyperlink (a reference's DOI or URL on its own
        # line): python-docx's runs omit the link text, so it is handled as a
        # whole — the old text deleted, the new inserted, a DOI kept linked.
        return _rewrite_link_paragraph(paragraph, rewrite)
    if original != rewrite.before:
        # The paragraph is not what we diffed against; refuse rather than
        # scramble the document.
        return 0

    def _tokens(text: str) -> list[str]:
        return re.findall(r"\s+|\w+|[^\w\s]", text)

    before_tokens = _tokens(rewrite.before)
    after_tokens = _tokens(rewrite.after)

    # Character offset of each token, so formatting can be looked up.
    offsets: list[int] = []
    position = 0
    for token in before_tokens:
        offsets.append(position)
        position += len(token)

    def _rpr_at(char_index: int):
        if 0 <= char_index < len(formats):
            return formats[char_index]
        return formats[-1] if formats else None

    # Remove existing content, keeping paragraph properties.
    for child in list(paragraph._element):
        if child.tag != qn("w:pPr"):
            paragraph._element.remove(child)

    revisions = 0
    matcher = difflib.SequenceMatcher(a=before_tokens, b=after_tokens, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        anchor = offsets[i1] if i1 < len(offsets) else max(0, len(rewrite.before) - 1)

        if tag == "equal":
            text = "".join(before_tokens[i1:i2])
            for run in _runs_for_range(text, anchor, formats, deleted=False):
                paragraph._element.append(run)
            continue

        if tag in ("replace", "delete"):
            text = "".join(before_tokens[i1:i2])
            if text:
                paragraph._element.append(_wrap_revision(
                    "w:del",
                    _runs_for_range(text, anchor, formats, deleted=True),
                    rewrite.author,
                ))
                revisions += 1
        if tag in ("replace", "insert"):
            text = "".join(after_tokens[j1:j2])
            if text:
                # Inserted text has no source formatting; it inherits the
                # formatting of the character it is being inserted at.
                paragraph._element.append(_wrap_revision(
                    "w:ins",
                    [_make_run(text, _rpr_at(anchor), deleted=False)],
                    rewrite.author,
                ))
                revisions += 1

    return revisions


def _rewrite_link_paragraph(paragraph, rewrite: ParagraphRewrite) -> int:
    """Tracked replacement of a paragraph that contains a hyperlink.

    Used for a reference's link line ("https://doi.org/10.23731/…" becoming
    "doi:10.23731/…").  The new text is a DOI hyperlink when it is a DOI —
    JACoW wants DOIs linked — and plain text otherwise, since other URLs must
    not be linked.
    """
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.oxml import OxmlElement

    if paragraph.text != rewrite.before:
        return 0
    first_run = paragraph._element.find(".//" + qn("w:r"))
    rpr = first_run.find(qn("w:rPr")) if first_run is not None else None
    plain_rpr = copy.deepcopy(rpr) if rpr is not None else None
    if plain_rpr is not None:
        for style in plain_rpr.findall(qn("w:rStyle")):
            plain_rpr.remove(style)

    for child in list(paragraph._element):
        if child.tag != qn("w:pPr"):
            paragraph._element.remove(child)

    paragraph._element.append(_wrap_revision(
        "w:del", [_make_run(rewrite.before, rpr, deleted=True)], rewrite.author))

    lead = rewrite.after[: len(rewrite.after) - len(rewrite.after.lstrip())]
    core = rewrite.after.strip()
    trail = rewrite.after[len(rewrite.after.rstrip()):]
    inserted = _wrap_revision("w:ins", [_make_run(core, rpr, deleted=False)], rewrite.author)
    doi = re.match(r"^doi:(10\.\S+?)[.,;]?$", core, re.IGNORECASE)
    if doi:
        r_id = paragraph.part.relate_to(f"https://doi.org/{doi.group(1)}",
                                        RT.HYPERLINK, is_external=True)
        link = OxmlElement("w:hyperlink")
        link.set(qn("r:id"), r_id)
        link.append(inserted)
        inserted = link
    if lead:
        paragraph._element.append(_wrap_revision(
            "w:ins", [_make_run(lead, plain_rpr, deleted=False)], rewrite.author))
    paragraph._element.append(inserted)
    if trail:
        paragraph._element.append(_wrap_revision(
            "w:ins", [_make_run(trail, plain_rpr, deleted=False)], rewrite.author))
    return 2


def _enable_revision_view(document) -> None:
    """Ask Word to show the reviewing pane when the file opens."""
    from docx.oxml import OxmlElement

    settings = document.settings.element
    for tag in ("w:trackChanges",):
        if settings.find(qn(tag)) is None:
            settings.append(OxmlElement(tag))


def write_tracked_docx(
    source_docx: Path,
    out_path: Path,
    rewrites: list[ParagraphRewrite],
    formats: Sequence[tuple[int, dict, str]] = (),
) -> tuple[Path, int, list[ParagraphRewrite]]:
    """Copy *source_docx* to *out_path* with *rewrites* as tracked changes.

    Returns ``(path, revisions_written, skipped)``.  A rewrite is skipped when
    the paragraph no longer matches the text it was computed against — the
    document is never edited on a stale assumption.
    """
    document = docx.Document(str(source_docx))
    paragraphs = body_paragraphs(document)
    # Revision ids must not repeat ones the document already has.
    ids = [int(v) for v in document.element.body.xpath(".//@w:id") if str(v).isdigit()]
    if ids and max(ids) >= _revision_id.counter:  # type: ignore[attr-defined]
        _revision_id.counter = max(ids) + 1  # type: ignore[attr-defined]
    written = 0
    skipped: list[ParagraphRewrite] = []

    for rewrite in rewrites:
        if not (0 <= rewrite.paragraph_index < len(paragraphs)):
            skipped.append(rewrite)
            continue
        count = _rewrite_paragraph(paragraphs[rewrite.paragraph_index], rewrite)
        if count:
            written += count
        else:
            skipped.append(rewrite)

    if written:
        _enable_revision_view(document)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    # Formatting changes (style, indent, keep-with-next…) after the text, so
    # the runs a text rewrite created get the same treatment.
    if formats:
        from src.autofix.word_format_fixes import apply_format_fix
        for index, spec, author in formats:
            if 0 <= index < len(paragraphs):
                written += 1 if apply_format_fix(paragraphs[index], spec, author) else 0
    document.save(str(out_path))
    return out_path, written, skipped


def rewrites_from_edits(
    edits: list[Edit],
    paragraph_text: dict[int, str],
) -> list[ParagraphRewrite]:
    """Group span edits by paragraph into whole-paragraph rewrites.

    Word revisions are expressed against paragraph content, so several span
    edits inside one reference collapse into one paragraph rewrite — but the
    revision author still names every check that contributed, so the reviewing
    pane stays attributable.
    """
    by_paragraph: dict[int, list[Edit]] = {}
    for edit in edits:
        index = int(edit.file) if edit.file.isdigit() else -1
        by_paragraph.setdefault(index, []).append(edit)

    rewrites: list[ParagraphRewrite] = []
    for index, group in sorted(by_paragraph.items()):
        text = paragraph_text.get(index)
        if text is None:
            continue
        rewritten = text
        for edit in sorted(group, key=lambda e: e.start, reverse=True):
            rewritten = rewritten[:edit.start] + edit.after + rewritten[edit.end:]
        if rewritten == text:
            continue
        checks = ", ".join(sorted({edit.check_id for edit in group}))
        rewrites.append(ParagraphRewrite(
            paragraph_index=index,
            before=text,
            after=rewritten,
            author=f"JACoW prescreen ({checks})",
            note="; ".join(edit.message for edit in group),
        ))
    return rewrites
