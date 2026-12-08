"""The desk's routes that serve files: the page itself, the review files of a
paper, and the file tree of the paper tab.
"""

from __future__ import annotations

import logging
import mimetypes
from http import HTTPStatus

from src.desk import paper as paper_module
from src.desk import ui, workfolder
from src.desk.handler import BaseDeskHandler, query_value

log = logging.getLogger(__name__)


class FileRoutes(BaseDeskHandler):
    """Routes that serve files."""

    # -- the page -------------------------------------------------------
    def _page(self) -> None:
        """The desk's page (src/desk/static/index.html, see src.desk.ui)."""
        self._send(HTTPStatus.OK, ui.page(), "text/html; charset=utf-8",
                   {"Content-Security-Policy": ui.CONTENT_SECURITY_POLICY})

    def _static(self, name: str) -> None:
        """One of the page's own files: its stylesheet or a script."""
        found = ui.asset(name)
        if found is None:
            self._error("unknown address", HTTPStatus.NOT_FOUND)
            return
        self._send(HTTPStatus.OK, found[0], found[1])

    def _references_page(self) -> None:
        """The page that checks a pasted reference list."""
        from src.desk.references_page import PAGE

        self._send(HTTPStatus.OK, PAGE.encode("utf-8"), "text/html; charset=utf-8")

    # -- files ----------------------------------------------------------
    def _serve_file(self, query: dict) -> None:
        folder = self._folder(query_value(query, "folder"))
        name = query_value(query, "name") or ""
        if not name or "\\" in name:
            raise ValueError("no file was named")

        base = (folder / "aiagent_prescreen").resolve()
        if name.startswith("@editors/") and self.study:
            # A study desk shows the editors' final PDF beside the tool's work.
            from src.desk import study as study_module

            target = study_module.editors_pdf_path(folder, name[len("@editors/"):])
        else:
            target = (base / name).resolve()
        # Allow the author's original PDF, which sits one level up (in PDF/, or
        # beside the source in a paper downloaded from Indico).
        if base not in target.parents and target.parent != base and not name.startswith("@"):
            allowed = {(folder / "PDF").resolve(), (folder / "Source_Files").resolve()}
            if target.parent not in allowed or (target.parent != (folder / "PDF").resolve()
                                                and target.suffix.lower() != ".pdf"):
                raise ValueError("that file is not part of this paper")
        if not target.is_file():
            self._error("that file does not exist", HTTPStatus.NOT_FOUND)
            return

        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix.lower() in (".tex", ".md", ".txt", ".bib", ".patch", ".log"):
            content_type = "text/plain; charset=utf-8"
        data = target.read_bytes()
        disposition = "inline" if target.suffix.lower() == ".pdf" else "inline"
        self._send(HTTPStatus.OK, data, content_type,
                   {"Content-Disposition": f'{disposition}; filename="{target.name}"'})

    # -- the file tree of the paper tab -----------------------------------
    def _tree_file(self, query: dict) -> None:
        """One file of the editing version or of the submission, for the source pane."""
        folder = self._folder(query_value(query, "folder"))
        paper = paper_module.Paper(folder)
        side = query_value(query, "side") or ""
        if side == "editing":
            workfolder.sync(paper)              # written before it is read
        try:
            self._json(workfolder.file_view(paper, side, query_value(query, "path") or ""))
        except workfolder.WorkfolderError as exc:
            self._error(str(exc), HTTPStatus.NOT_FOUND)

    #: Served as what they are; anything else goes as a download. An author's
    #: HTML or SVG must never run as a page of the desk.
    _RAW_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                  ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
                  ".pdf": "application/pdf"}

    def _tree_raw(self, query: dict) -> None:
        """A file of the tree as it is: an image, a PDF, or a download."""
        folder = self._folder(query_value(query, "folder"))
        side = query_value(query, "side") or ""
        if side == "editing" and not (folder / workfolder.EDITING_DIR).is_dir():
            workfolder.sync(paper_module.Paper(folder))
        try:
            target = workfolder.resolve(folder, side, query_value(query, "path") or "")
        except workfolder.WorkfolderError as exc:
            self._error(str(exc), HTTPStatus.NOT_FOUND)
            return
        suffix = target.suffix.lower()
        name = target.name.replace('"', "")
        extra = {"Content-Security-Policy": "sandbox; default-src 'none'; "
                                            "img-src 'self' data:; style-src 'unsafe-inline'"}
        if suffix in self._RAW_TYPES:
            content_type, disposition = self._RAW_TYPES[suffix], "inline"
            if suffix == ".pdf":
                extra = {}      # the browser's PDF viewer does not run in a sandbox
        elif suffix == ".svg":
            content_type, disposition = "image/svg+xml", "inline"
        else:
            content_type, disposition = "application/octet-stream", "attachment"
        extra["Content-Disposition"] = f'{disposition}; filename="{name}"'
        self._send(HTTPStatus.OK, target.read_bytes(), content_type, extra)
