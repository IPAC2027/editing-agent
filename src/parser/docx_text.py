"""The text of a Word paragraph, and where each of its characters lives.

Every check on a Word paper reads a paragraph as one string, and every
correction is a span of that string. Writing the correction back as a tracked
change needs the reverse: which run, which ``w:t``, inside which hyperlink or
field each character came from. This module builds both at once.

The text is what python-docx's ``Paragraph.text`` gives for an ordinary
paragraph (tabs as ``\\t``, line breaks as ``\\n``), so offsets computed on
either agree. It differs where python-docx loses something:

* runs inside smart tags, content controls and simple fields are read;
* an equation, picture, footnote mark or symbol-font character becomes one
  :data:`OBJECT` character, so the words on either side are not joined and a
  rule cannot match across it;
* text an earlier reviewer inserted (``w:ins``) is read, and text they deleted
  is not.

Some characters must never be rewritten (*locked*): the objects, the result of
a field Word regenerates (a ``SEQ`` figure number, a ``REF`` cross-reference,
a citation manager's citation) and earlier reviewers' insertions. A hyperlink's
text, and the text shown by a ``HYPERLINK`` field, can be corrected.

:func:`body_paragraphs` is the one numbering of a document's paragraphs that
the Word path uses: the body's paragraphs in order, including those inside a
content control at body level (a citation manager's bibliography), which
python-docx's ``Document.paragraphs`` leaves out.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
_W = "{%s}" % W_NS
_M = "{%s}" % M_NS

#: Stands for an equation, picture, footnote mark or symbol in a paragraph's text.
OBJECT = "￼"

#: Field instructions whose shown text may be corrected; Word keeps it as typed.
_EDITABLE_FIELDS = frozenset({"HYPERLINK"})

_TEXT_CHARS = {_W + "tab": "\t", _W + "ptab": "\t", _W + "cr": "\n", _W + "noBreakHyphen": "-"}
_OBJECTS = frozenset({_W + "drawing", _W + "pict", _W + "object", _W + "footnoteReference",
                      _W + "endnoteReference", _W + "sym", _W + "ruby", _W + "embedObject"})
_CONTAINERS = frozenset({_W + "hyperlink", _W + "smartTag", _W + "customXml", _W + "dir",
                         _W + "bdo"})


@dataclass
class Piece:
    """One stretch of a paragraph's text and the element it comes from."""

    start: int
    text: str
    node: Any                     # w:t, w:tab, …, or the object element
    run: Any                      # the w:r holding it; None for an equation outside runs
    container: Any                # w:p, w:hyperlink, w:smartTag, …
    field: int = -1               # which field's shown text it is part of, -1 for none
    locked: bool = False

    @property
    def end(self) -> int:
        return self.start + len(self.text)


@dataclass
class ParagraphText:
    """A paragraph's text and the pieces it is made of."""

    paragraph: Any
    text: str = ""
    pieces: list[Piece] = field(default_factory=list)
    #: The run holding each field's closing ``fldChar``: where text added just
    #: after a field's shown text goes, so it does not join the field.
    field_ends: dict[int, Any] = field(default_factory=dict)

    def pieces_in(self, start: int, end: int) -> list[Piece]:
        return [p for p in self.pieces if p.text and p.start < end and start < p.end]

    def editable(self, start: int, end: int) -> bool:
        """Can ``[start, end)`` be rewritten as a tracked change, in place?

        Not if it touches a locked character, or crosses into or out of a
        field's shown text (the field's own markers would be deleted with it).
        An insertion (``start == end``) needs a run beside it to take its
        formatting from.
        """
        if not (0 <= start <= end <= len(self.text)):
            return False
        if start == end:
            return self.insertion_point(start) is not None
        pieces = self.pieces_in(start, end)
        if not pieces or any(p.locked or p.run is None for p in pieces):
            return False
        return len({p.field for p in pieces}) == 1

    def insertion_point(self, position: int) -> tuple[Piece, str] | None:
        """``(piece, "after" | "before")``: where text inserted at *position* goes.

        The character before is preferred, so an insertion takes the formatting
        of the text it continues, unless that character is inside a hyperlink
        or field and the one after is not: text added after a link is not part
        of the link.
        """
        before = next((p for p in self.pieces if p.text and p.start < position <= p.end), None)
        after = next((p for p in self.pieces if p.text and p.start <= position < p.end), None)
        usable = [(p, side) for p, side in ((before, "after"), (after, "before"))
                  if p is not None and not p.locked and p.run is not None]
        if not usable:
            return None
        outer = [(p, side) for p, side in usable
                 if p.container is self.paragraph and p.field < 0]
        if outer and (before is None or before.container is not self.paragraph
                      or before.field >= 0):
            return outer[0]
        return usable[0]


def _instruction_name(instruction: str) -> str:
    words = instruction.strip().split()
    return words[0].upper() if words else ""


def read_paragraph(p) -> ParagraphText:
    """The text of the paragraph element *p* (a ``w:p``) and where it lives."""
    result = ParagraphText(paragraph=p)
    parts: list[str] = []
    position = 0
    # Open fields, innermost last: [number, "instr" | "result", instruction, locked]
    fields: list[list] = []
    numbers = iter(range(1, 1 << 30))

    def add(text: str, node, run, container, locked: bool) -> None:
        nonlocal position
        field_no = -1
        in_result_locked = False
        for f in fields:
            if f[1] == "result":
                field_no = f[0]
                in_result_locked = in_result_locked or f[3]
        result.pieces.append(Piece(position, text, node, run, container, field_no,
                                   locked or in_result_locked))
        parts.append(text)
        position += len(text)

    def in_instruction() -> bool:
        return any(f[1] == "instr" for f in fields)

    def read_run(run, container, locked: bool) -> None:
        for child in run:
            tag = child.tag
            if tag == _W + "fldChar":
                kind = child.get(_W + "fldCharType")
                if kind == "begin":
                    fields.append([next(numbers), "instr", "", False])
                elif kind == "separate" and fields:
                    fields[-1][1] = "result"
                    fields[-1][3] = _instruction_name(fields[-1][2]) not in _EDITABLE_FIELDS
                elif kind == "end" and fields:
                    result.field_ends[fields[-1][0]] = run
                    fields.pop()
                continue
            if tag == _W + "instrText":
                if fields and fields[-1][1] == "instr":
                    fields[-1][2] += child.text or ""
                continue
            if in_instruction():
                continue
            if tag == _W + "t":
                if child.text:
                    add(child.text, child, run, container, locked)
            elif tag == _W + "br":
                if child.get(_W + "type") in (None, "textWrapping"):
                    add("\n", child, run, container, locked)
            elif tag in _TEXT_CHARS:
                add(_TEXT_CHARS[tag], child, run, container, locked)
            elif tag in _OBJECTS:
                add(OBJECT, child, run, container, True)

    def walk(element, container, locked: bool) -> None:
        for child in element:
            tag = child.tag
            if tag == _W + "r":
                read_run(child, container, locked)
            elif tag in _CONTAINERS:
                walk(child, child, locked)
            elif tag == _W + "sdt":
                content = child.find(_W + "sdtContent")
                if content is not None:
                    walk(content, content, locked)
            elif tag == _W + "fldSimple":
                editable = _instruction_name(child.get(_W + "instr") or "") in _EDITABLE_FIELDS
                walk(child, child, locked or not editable)
            elif tag in (_W + "ins", _W + "moveTo"):
                walk(child, child, True)
            elif tag in (_M + "oMath", _M + "oMathPara"):
                if not in_instruction():
                    add(OBJECT, child, None, container, True)
            # w:del, w:moveFrom (not shown), bookmarks, proofing marks: no text

    walk(p, p, False)
    result.text = "".join(parts)
    return result


def body_paragraphs(document) -> list:
    """The document body's paragraphs in order, as python-docx ``Paragraph`` objects.

    The same as ``document.paragraphs`` unless the body holds a content control
    (``w:sdt``) or custom XML block, whose paragraphs are included where they
    stand — a Mendeley or Zotero bibliography is one.
    """
    from docx.text.paragraph import Paragraph

    body = document.element.body
    parent = document._body
    out = []

    def walk(element) -> None:
        for child in element:
            if child.tag == _W + "p":
                out.append(Paragraph(child, parent))
            elif child.tag == _W + "sdt":
                content = child.find(_W + "sdtContent")
                if content is not None:
                    walk(content)
            elif child.tag == _W + "customXml":
                walk(child)

    walk(body)
    return out


def in_content_control(paragraph) -> str:
    """The tag of the body-level content control holding *paragraph*, or ``""``.

    ``MENDELEY_BIBLIOGRAPHY``, ``ZOTERO_BIBL …``: the citation manager rewrites
    what is inside when the author refreshes it.
    """
    element = paragraph._p.getparent()
    while element is not None and element.tag != _W + "body":
        if element.tag == _W + "sdt":
            tag = element.find(f"{_W}sdtPr/{_W}tag")
            alias = element.find(f"{_W}sdtPr/{_W}alias")
            for node in (tag, alias):
                if node is not None and node.get(_W + "val"):
                    return str(node.get(_W + "val"))
            return "content control"
        element = element.getparent()
    return ""


def paragraph_text(paragraph) -> str:
    """The text of a python-docx ``Paragraph`` as this module reads it."""
    return read_paragraph(paragraph._p).text


__all__ = ["OBJECT", "ParagraphText", "Piece", "body_paragraphs", "in_content_control",
           "paragraph_text", "read_paragraph"]
