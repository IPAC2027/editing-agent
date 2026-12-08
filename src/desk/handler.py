"""The desk's request handler, the part every route shares.

The routes themselves are grouped by what they are about: one paper
(:mod:`src.desk.routes_paper`), working with the chief editor and Indico
(:mod:`src.desk.routes_team`), and files (:mod:`src.desk.routes_files`).
:class:`src.desk.server.DeskHandler` puts them together and says which address
goes to which.
"""

from __future__ import annotations

import contextlib
import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

from src.desk import account as account_module
from src.desk import claim as claim_module
from src.desk import locks, paper_view
from src.desk import me as me_module
from src.desk import state as state_module
from src.desk.jobs import JobRunner
from src.desk.state import ReviewState

log = logging.getLogger(__name__)


class BaseDeskHandler(BaseHTTPRequestHandler):
    """What every route of the desk relies on: who may talk to it, reading a
    request, answering it, and finding the paper it names (and its lock, its
    claim and its review state)."""

    def __init__(self, *args, root: Path, jobs: JobRunner,
                 home: Path | None = None, chief=None, pool=None, sharing=None,
                 sync=None, editing=None, study=None, **kwargs) -> None:
        self.root = root
        self.jobs = jobs
        # Study mode (src.desk.study.Study): *root* is a finished conference's
        # workspace. No Indico, no claims, nothing sent anywhere.
        self.study = study
        # An editor's desk joined to the chief's (src.desk.remote.Joined):
        # *root* then holds this editor's copies, and the papers themselves
        # live on the chief's desk. None for a desk on its own folder.
        self.pool = pool
        # The chief's door for editors (src.desk.pool.Pool), or None.
        self.sharing = sharing
        # The chief's desk keeping Indico in step (src.desk.indico_sync), or None.
        self.sync = sync
        # The chief editor's Indico event (src.desk.chief.Event), or None for
        # an editor's desk: then the chief's routes do not exist.
        self.chief = chief
        # Where this editor's own settings live; None means their home folder.
        self.home = home
        # The chief's own editing desk (src.desk.editing.EditingDesk), or None.
        self.editing = editing
        super().__init__(*args, **kwargs)

    # -- plumbing -------------------------------------------------------
    def log_message(self, format: str, *args) -> None:  # noqa: A002, A003
        return  # the console belongs to the launcher's instructions, not to logs

    def _send(self, status: HTTPStatus, body: bytes, content_type: str,
              extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    # -- who may talk to the desk ----------------------------------------
    # The desk listens on 127.0.0.1, but any web page the editor visits can
    # still send requests to it.  Two checks close that door:
    #   * Host must name this server, which defeats DNS rebinding (a hostile
    #     domain re-pointed at 127.0.0.1 sends its own name as Host);
    #   * a write must be a JSON request from this page.  A cross-site page
    #     can only send JSON after a CORS preflight, which the desk never
    #     approves, and browsers label its requests with a foreign Origin.
    def _allowed_hosts(self) -> set[str]:
        address: Any = self.server.server_address      # (host, port, ...)
        addr, port = address[:2]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if addr not in ("", "0.0.0.0", "::"):
            hosts.add(f"{addr}:{port}")
        return hosts

    def _refusal(self, *, write: bool) -> str | None:
        hosts = self._allowed_hosts()
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in hosts:
            return "The review desk only answers requests addressed to this computer."
        if write:
            origin = self.headers.get("Origin")
            if origin is not None and origin.strip().lower() not in {f"http://{h}" for h in hosts}:
                return "The review desk only accepts changes made from its own page."
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                return "The review desk only accepts changes made from its own page."
        return None

    def _json(self, payload, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, message: str, status: HTTPStatus = HTTPStatus.BAD_REQUEST) -> None:
        self._json({"error": message}, status)

    def _drain(self, limit: int = 1 << 20) -> None:
        try:
            length = min(int(self.headers.get("Content-Length") or 0), limit)
        except ValueError:
            return
        if length > 0:
            self.rfile.read(length)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def _paper_lock(self, raw):
        """The lock of the paper a request names (see :mod:`src.desk.locks`).

        Held for the whole request, so reading a paper's state, changing it and
        writing it back is never interleaved with another request doing the
        same. A request that names no paper, or one this desk does not have,
        locks nothing: its handler says what is wrong with it.
        """
        if not isinstance(raw, str) or not raw:
            return contextlib.nullcontext()
        try:
            return locks.paper(self._folder(raw))
        except (ValueError, OSError):
            return contextlib.nullcontext()

    def _folder(self, raw: str | None) -> Path:
        """Resolve a folder from a request, refusing anything outside the root."""
        if not raw:
            raise ValueError("no paper was named")
        candidate = Path(raw).expanduser().resolve()
        root = self.root.resolve()
        if candidate != root and root not in candidate.parents:
            raise ValueError("that paper is outside the folder this desk was opened on")
        if not candidate.is_dir():
            raise ValueError("that paper folder no longer exists")
        return candidate

    # -- the editor's own settings ----------------------------------------
    # Kept on this computer, not in the paper folder, which other editors'
    # desks may be reading too.
    def _config(self) -> dict:
        return me_module.load_settings(self.home)

    def _me(self) -> me_module.Me:
        return self.pool.me() if self.pool else me_module.current(self.home)

    def _account(self) -> dict:
        return account_module.view(self.home, typed_only=self.pool is not None)

    def _view(self, folder: Path) -> dict:
        me = self._me()
        view = paper_view.view(folder, default_editor=me.name)
        view["claim"] = claim_module.view(folder, me.desk_id)
        if self.pool:
            # The claim that counts is the one on the chief's desk.
            sync = self.pool.sync_view(folder)
            view["claim"] = {"state": "mine" if sync["held"] else "copy",
                             "who": me.name, "machine": me.machine, "since": ""}
            view["sync"] = sync
        if self.study:
            from src.desk import study as study_module

            view["claim"] = None                  # nobody claims a finished conference
            name = study_module.editors_pdf(folder)
            if name:
                view.setdefault("pdf", {"choices": []})["choices"].append(
                    {"name": "@editors/" + name, "label": "The editors' final version",
                     "at": ""})
        if view.get("screened") and view.get("kind") in ("latex", "word"):
            from src.desk.jobs import grammar_label

            label = grammar_label(view.get("paper_id", ""))
            grammar = view.setdefault("grammar", {})
            grammar["available"] = bool(self.jobs.llm)
            grammar["job"] = next((job for job in self.jobs.active()
                                   if job.get("label") == label), None)
        review = ReviewState.load(folder)
        view["qa"] = state_module.qa_view(review)
        view["stage"] = state_module.stage_of(review, prepared=bool(view.get("screened")))
        return view

    def _with_state(self, body: dict):
        """The paper named in *body* and its review state, ready to change.

        Every change to a paper comes through here, so this is where the paper
        is claimed: the first change claims a free paper, and a paper another
        desk is editing refuses the change (``claim.Held``) before anything is
        written.
        """
        folder = self._folder(body.get("folder"))
        if self.study:
            return folder, ReviewState.load(folder)      # nobody to claim it from
        me = self._me()
        if self.pool:
            self.pool.require_held(folder)
            # Sent to the chief's desk a few seconds after the last change
            # (marked before the change is saved; the send comes after it).
            self.pool.changed(folder)
        was_free = claim_module.current(folder) is None
        claim_module.take(folder, me)
        if was_free:
            self._indico_wants(folder)
        review = ReviewState.load(folder)
        if self.pool and self.pool.mode_of(folder) == "qa":
            return folder, review       # a QA does not make anyone the paper's editor
        # Whoever picks a free paper up is its editor from now on, so a paper
        # reopened for the author's next round is signed by the editor doing
        # that round, not the one who did the last.
        if not review.editor or (was_free and me.name):
            review.editor = me.name or review.editor
        return folder, review

    # -- Indico: who took a paper on the chief's own desk ----------------------
    def _indico_wants(self, folder: Path, *, unassign: bool = False) -> None:
        """The chief's own desk took (or let go of) a paper: tell Indico."""
        if not self.sync:
            return
        found = account_module.user(self.home)
        self.sync.want(state_module.submission_name(folder), indico_id=found.get("id"),
                       name=found.get("name") or self._me().name, unassign=unassign)


def query_value(query: dict, key: str) -> str | None:
    """The first value of *key* in a parsed query string, or None."""
    values = query.get(key)
    return values[0] if values else None
