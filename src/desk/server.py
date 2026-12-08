"""A local review desk: one page, no terminal, no git.

Runs a small web server on this machine only (``127.0.0.1``) and opens a
browser at it. Nothing leaves the computer and nothing is installed. The
editor sees a list of papers, opens one, works through it, closes it and moves
to the next.

Deliberately built on the standard library alone. Adding a web framework would
mean the editor's machine needs a working package install before they can
review a paper, and the whole point of this module is that they should not have
to know what a package is.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from functools import partial
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from src.desk import claim as claim_module
from src.desk import indico as indico_module
from src.desk import locks
from src.desk import me as me_module
from src.desk import paper as paper_module
from src.desk import remote as remote_module
from src.desk import state as state_module
from src.desk.handler import query_value
from src.desk.jobs import JobRunner
from src.desk.routes_files import FileRoutes
from src.desk.routes_paper import PaperRoutes
from src.desk.routes_study import StudyRoutes
from src.desk.routes_team import TeamRoutes

log = logging.getLogger(__name__)

#: Where the editor's name used to be kept: in the paper folder, shared by
#: every desk opened on it. Now kept per person (see ``src.desk.me``); the
#: name is still git-ignored so an old file never ends up in a commit.
LEGACY_CONFIG_FILENAME = ".aiagent_desk.json"

#: What the chief editor's managing page may change. It manages: Indico, the
#: download, preparing papers, the editors' door. Papers are edited on an
#: editor's desk, the chief's own included (src.desk.editing).
MANAGING_ROUTES = frozenset({
    "/api/editor", "/api/prepare", "/api/indico-refresh", "/api/format-references",
    "/api/indico-account", "/api/chief/event", "/api/chief/papers",
    "/api/chief/download", "/api/chief/indico-sync", "/api/chief/given-up",
    "/api/chief/free", "/api/chief/editing-desk",
})
NOT_ON_THE_MANAGING_PAGE = ("This is the chief editor's managing page: papers are not "
                            "edited here. Click Edit papers at the top to open your "
                            "editing desk.")

#: What a study desk does not do: it talks to no Indico and no other desk, and
#: nobody claims a paper in a finished conference.
NOT_IN_STUDY = frozenset({
    "/api/indico-refresh", "/api/indico-account", "/api/claim", "/api/qa",
    "/api/chief/event", "/api/chief/papers", "/api/chief/download", "/api/chief/indico-sync",
    "/api/chief/given-up", "/api/chief/free", "/api/chief/editing-desk",
    "/api/pool/papers", "/api/pool/take", "/api/pool/send",
})
STUDY_REFUSAL = ("This desk is studying a finished conference: it talks to no Indico and "
                 "no other desk.")


# ---------------------------------------------------------------------------
# The handler
# ---------------------------------------------------------------------------

class DeskHandler(PaperRoutes, TeamRoutes, FileRoutes, StudyRoutes):
    """The desk: which address goes to which route."""

    server_version = "JACoWReviewDesk/1.0"

    # -- routing --------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        refusal = self._refusal(write=False)
        if refusal:
            self._error(refusal, HTTPStatus.FORBIDDEN)
            return
        parsed = urlparse(self.path)
        route = parsed.path
        query = parse_qs(parsed.query)
        try:
            if route in ("/", "/index.html"):
                self._page()
            elif route.startswith("/static/"):
                self._static(route[len("/static/"):])
            elif route == "/references":
                self._references_page()
            elif route == "/api/setup":
                me = self._me()
                self._json({
                    "root": str(self.root),
                    "root_name": self.root.name,
                    "editor": me.name,
                    "machine": me.machine,
                    "compile": self._config().get("compile", True),
                    "llm": _llm_state(self.jobs.llm),
                    "jobs": self.jobs.active(),
                    "chief": self.chief.view() if self.chief else None,
                    "sharing": self.sharing.view() if self.sharing else None,
                    "pool": self.pool.view() if self.pool else None,
                    "account": self._account(),
                    "indico_sync": self.sync.view() if self.sync else None,
                    "editing": self.editing.view() if self.editing else None,
                    "study": self.study.view() if self.study else None,
                    # Where the editor was when the page was last open.
                    "place": self._config().get("last_place") if not self.chief else None,
                })
            elif route == "/api/pool/status":
                # From the desk's own heartbeat: no request to the chief's desk.
                self._json(self.pool.status() if self.pool else {})
            elif route == "/api/worklist":
                conference = (indico_module.Conference.open(self.root)
                              if state_module.is_pulled_conference(self.root) else None)
                me = self._me()
                rows = [row.model_dump() for row in state_module.worklist(
                    self.root, me=me.name, desk_id=me.desk_id)]
                activity = self.sharing.activity().get("papers", {}) if self.sharing else {}
                studied = self._study_rows() if self.study else {}
                for row in rows:
                    if self.study:
                        row.update(studied.get(row["name"], {}))
                        row["claim"] = None
                    if self.pool:
                        row["sync"] = self.pool.sync_view(Path(row["folder"]))
                    if self.sharing:
                        row["received_at"] = activity.get(row["name"], {}).get(
                            "received_at", "")
                        # Taken here, in Indico, or both: what the chief frees.
                        row["holder"] = self.sharing.holder(
                            Path(row["folder"]), conference=conference, activity=activity)
                        # Whether the editor with the paper here is the one
                        # Indico says has it: the chief settles any difference.
                        indico_editor = (row.get("indico") or {}).get("editor", "")
                        who = (row.get("claim") or {}).get("who", "")
                        row["claim_vs_indico"] = "" if not (who and indico_editor) else (
                            "same" if indico_module.same_person(who, indico_editor)
                            else "differs")
                self._json({
                    "papers": rows,
                    "indico": conference.summary() if conference else None,
                    "sharing": self.sharing.view() if self.sharing else None,
                    "indico_sync": self.sync.view() if self.sync else None,
                })
            elif route == "/api/paper":
                # Showing a paper writes its editing version: one at a time.
                with self._paper_lock(query_value(query, "folder")):
                    self._json(self._view(self._folder(query_value(query, "folder"))))
            elif route == "/api/job":
                self._json(self.jobs.status(query_value(query, "id") or ""))
            elif route == "/api/study/compare" and self.study:
                from src.desk import study as study_module

                self._json(study_module.compare(self._folder(query_value(query, "folder"))))
            elif route == "/api/study/score" and self.study:
                from src.desk import study as study_module

                self._json({"score": study_module.last_score(self.study.workspace)})
            elif route == "/file":
                self._serve_file(query)
            elif route == "/api/tree-file":
                with self._paper_lock(query_value(query, "folder")):
                    self._tree_file(query)
            elif route == "/tree-raw":
                with self._paper_lock(query_value(query, "folder")):
                    self._tree_raw(query)
            else:
                self._error("unknown address", HTTPStatus.NOT_FOUND)
        except remote_module.PoolError as exc:
            self._error(str(exc), HTTPStatus.BAD_GATEWAY)
        except ValueError as exc:
            self._error(str(exc))
        except paper_module.DeskError as exc:
            self._error(str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("%s %s failed", self.command, urlparse(self.path).path)
            self._error(f"something went wrong: {exc}",
                        HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:  # noqa: N802
        refusal = self._refusal(write=True)
        if refusal:
            # Read (and discard) the request body before answering: closing
            # with unread data makes Windows reset the connection, so the
            # sender saw "connection aborted" instead of the 403.
            self._drain()
            self._error(refusal, HTTPStatus.FORBIDDEN)
            return
        route = urlparse(self.path).path
        if self.chief is not None and route not in MANAGING_ROUTES:
            self._drain()
            self._error(NOT_ON_THE_MANAGING_PAGE, HTTPStatus.FORBIDDEN)
            return
        if self.study is not None and route in NOT_IN_STUDY:
            self._drain()
            self._error(STUDY_REFUSAL, HTTPStatus.FORBIDDEN)
            return
        body = self._body()
        try:
            handler = {
                "/api/editor": self._set_editor,
                "/api/decide": self._decide,
                "/api/edit-note": self._edit_note,
                "/api/finding": self._finding,
                "/api/my-note": self._my_note,
                "/api/my-note/delete": self._delete_my_note,
                "/api/my-edit": self._my_edit,
                "/api/my-edit/delete": self._delete_my_edit,
                "/api/edit-text": self._edit_text,
                "/api/ref-text": self._ref_text,
                "/api/tags": self._tags,
                "/api/hold": self._hold,
                "/api/compile": self._compile,
                "/api/grammar": self._grammar,
                "/api/place": self._place,
                "/api/paper-note": self._paper_note,
                "/api/letter": self._letter,
                "/api/prepare": self._prepare,
                "/api/close": self._close,
                "/api/reopen": self._reopen,
                "/api/format-references": self._format_references,
                "/api/indico-refresh": self._indico_refresh,
                "/api/title-authors": self._title_authors,
                "/api/claim": self._claim,
                "/api/chief/event": self._chief_event,
                "/api/chief/papers": self._chief_papers,
                "/api/chief/download": self._chief_download,
                "/api/pool/papers": self._pool_papers,
                "/api/pool/take": self._pool_take,
                "/api/pool/send": self._pool_send,
                "/api/qa": self._qa,
                "/api/indico-account": self._indico_account,
                "/api/chief/indico-sync": self._chief_indico_sync,
                "/api/chief/given-up": self._chief_given_up,
                "/api/chief/free": self._chief_free,
                "/api/chief/editing-desk": self._chief_editing_desk,
                "/api/study/measure": self._study_measure,
            }.get(route)
            if handler is None:
                self._error("unknown address", HTTPStatus.NOT_FOUND)
                return
            with self._paper_lock(body.get("folder")):
                handler(body)
        except remote_module.Refused as exc:
            self._error(str(exc), HTTPStatus.CONFLICT)
        except remote_module.PoolError as exc:
            self._error(str(exc), HTTPStatus.BAD_GATEWAY)
        except claim_module.Held as exc:
            # 409: the paper is being edited at another desk. The page gets the
            # claim with the message so it can say who, without a reload.
            self._json({"error": str(exc), "claim": exc.view}, HTTPStatus.CONFLICT)
        except ValueError as exc:
            self._error(str(exc))
        except paper_module.DeskError as exc:
            self._error(str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("%s %s failed", self.command, urlparse(self.path).path)
            self._error(f"something went wrong: {exc}",
                        HTTPStatus.INTERNAL_SERVER_ERROR)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _settle_model(enabled: bool) -> tuple[bool, str]:
    """Decide once whether a model is really in play.

    Returns ``(in_use, line_for_the_launcher_window)``.  Asked here, at
    start-up, rather than discovered by each paper in turn: an editor who
    asked for a model and is quietly not getting one has the worst of both
    worlds — they wait for it and do not get it — so this says which of the
    two is happening, in words that suggest what to do about it.

    When the model is not usable the environment is put back to "off" as well
    as the flag, because one sanctioned use of a model reads the environment
    directly.  Half a model is worse than none: it is the state nobody can
    describe afterwards.
    """
    import os
    import textwrap

    if not enabled:
        return False, ""

    from src.llm import client

    ok, reason = client.reachable()
    if ok:
        return True, f"  Model:    {reason}\n"

    os.environ["LLM_ENABLED"] = "false"
    line = textwrap.fill(
        f"NOT USED — {reason} Papers are screened without it; "
        "every check that does not need a model still runs.",
        width=68, initial_indent="  Model:    ",
        subsequent_indent="            ",
    ) + "\n"
    return False, line


def _llm_state(enabled: bool) -> dict:
    """What to tell the page about the model backend."""
    from src.llm import client

    conf = client.settings()
    return {"enabled": bool(enabled), "model": conf["model"] if enabled else "",
            "base_url": conf["base_url"] if enabled else ""}


def serve(root: Path, *, host: str = "127.0.0.1", port: int = 8765,
          open_browser: bool = True, llm: bool = False,
          home: Path | None = None, chief=None, pool=None, sharing=None,
          sync=None, door_host: str = "0.0.0.0", editing=None,
          close_with_stdin: bool = False, study=None) -> None:
    """Start the desk and block until interrupted.

    *door_host*: where the chief's door for editors listens (127.0.0.1 with
    --no-share). *close_with_stdin*: the chief's own editing desk, started by
    the managing desk, closes when the managing desk does (src.desk.editing).
    """
    root = root.expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"{root} is not a folder.")

    from src.desk import desklog

    log_path = desklog.start(me_module.settings_dir(home))
    log.info("desk started on %s", root)
    jobs = JobRunner(llm=llm)
    if sharing is not None:
        from src.desk import pool as pool_module

        pool_module.start(sharing, host=door_host)
    handler = partial(DeskHandler, root=root, jobs=jobs, home=home, chief=chief,
                      pool=pool, sharing=sharing, sync=sync, editing=editing, study=study)

    # Find a free port rather than failing when one desk is already open.
    last_error: OSError | None = None
    httpd = None
    for candidate in range(port, port + 20):
        try:
            httpd = locks.DeskServer((host, candidate), handler)
            port = candidate
            break
        except OSError as exc:
            last_error = exc
    if httpd is None:
        raise SystemExit(f"Could not start the review desk: {last_error}")

    url = f"http://{host}:{port}/"
    stamp = datetime.now().strftime("%H:%M")
    if pool is not None:
        # So the chief's managing page, or a second start, finds this desk.
        from src.desk import editing as editing_module

        editing_module.mark_open(me_module.settings_dir(home), port)
    if close_with_stdin:
        import sys

        def close_when_the_managing_desk_does() -> None:
            try:
                sys.stdin.read()
            except (OSError, ValueError, AttributeError):
                pass
            print("\n  The managing desk closed, so this editing desk closes too.",
                  flush=True)
            httpd.shutdown()

        threading.Thread(target=close_when_the_managing_desk_does, daemon=True).start()

    jobs.llm, model_line = _settle_model(llm)
    mode_line = ""
    if chief is not None:
        mode_line = "\n  Mode:     chief editor, managing" + (
            f" (Indico event {chief.event_id})" if chief.event_id else " (no Indico event chosen yet)")
        mode_line += ("\n  Editing:  not on this page: its Edit papers button opens "
                      "your editing desk")
    if sharing is not None:
        view = sharing.view()
        if view["local_only"]:
            mode_line += ("\n  Editors:  this computer only (--no-share): your own "
                          "editing desk")
        else:
            mode_line += ("\n  Editors:  join at " + "  or  ".join(view["addresses"])
                          + f"\n            with the code {view['code']}")
    papers_line = f"Papers:   {root}"
    if pool is not None:
        mode_line += f"\n  Mode:     editor, joined to the chief's desk at {pool.pool.url}"
        papers_line = f"Copies:   {root}  (kept by the desk; nothing to set up)"
    # flush=True matters: Python buffers stdout when it is not a terminal, and
    # the launcher window is exactly where an editor reads the address if the
    # browser did not open by itself.  Without this the window stays blank.
    log_line = f"  If something goes wrong, the details are in:\n    {log_path}\n" if log_path else ""
    banner = f"""
  ┌──────────────────────────────────────────────────────────┐
  │  JACoW review desk                                       │
  └──────────────────────────────────────────────────────────┘

  {papers_line}{mode_line}
  Address:  {url}
{model_line}
  A browser window should have opened. If it did not, copy the
  address above into your browser.

  Leave this window open while you work.
  To finish for the day, close this window.

  Your work is saved as you go — there is nothing to save.
{log_line}  (started {stamp})
"""
    print(banner, flush=True)

    if open_browser:
        import webbrowser

        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  Review desk closed. Your work is saved.\n", flush=True)
    finally:
        httpd.server_close()
