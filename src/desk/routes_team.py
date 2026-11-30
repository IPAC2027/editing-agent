"""The desk's routes for working with others.

The chief editor's managing page (the Indico event, the download, keeping
Indico in step, papers given up, freeing a paper), the editor's Indico account,
and an editor's desk joined to the chief's (taking papers, sending them, QA).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from http import HTTPStatus

from src.desk import account as account_module
from src.desk import claim as claim_module
from src.desk import indico as indico_module
from src.desk import remote as remote_module
from src.desk import state as state_module
from src.desk.handler import BaseDeskHandler

log = logging.getLogger(__name__)


class TeamRoutes(BaseDeskHandler):
    """Routes for the chief editor, Indico and the editors' pool."""

    # -- the chief editor's actions ----------------------------------------
    def _chief_only(self):
        if self.chief is None:
            raise ValueError("only the chief editor's desk (aiagent --manage) fetches papers")
        return self.chief

    def _chief_event(self, body: dict) -> None:
        chief = self._chief_only()
        try:
            event_id = int(str(body.get("event", "")).strip())
        except ValueError:
            raise ValueError("an event id is a number, e.g. 194") from None
        chief.choose(self.root, event_id)
        self._json(chief.view())

    def _chief_papers(self, body: dict) -> None:
        import httpx

        from src.desk import chief as chief_module
        from src.indico_client.client import IndicoError

        chief = self._chief_only()
        try:
            self._json(chief_module.papers(chief, self.root))
        except IndicoError as exc:
            self._error(str(exc), HTTPStatus.BAD_GATEWAY)
        except httpx.HTTPError as exc:
            self._error(f"Could not reach Indico ({type(exc).__name__}). Check the "
                        "internet connection.", HTTPStatus.BAD_GATEWAY)

    def _chief_download(self, body: dict) -> None:
        from src.desk import chief as chief_module
        from src.desk.reprepare import prepare_keeping_work
        from src.indico_client.client import IndicoError
        from src.workflow.prescreen import prescreen

        chief = self._chief_only()
        try:
            chief.client()                # no event or no token: say so now, not in a job
        except IndicoError as exc:
            raise ValueError(str(exc)) from None
        if any(job.get("label", "").startswith(("Downloading", "Asking Indico", "Preparing"))
               for job in self.jobs.active()):
            raise ValueError("a download or preparation is already running")
        compile_pdf = bool(self._config().get("compile", True))
        llm = self.jobs.llm
        root = self.root

        def work(progress) -> None:
            chief_module.download_and_prepare(
                chief, root, progress,
                prepare=lambda folder: prepare_keeping_work(folder, lambda f: prescreen(
                    f, compile=compile_pdf, git=True, llm=llm)))

        job_id = self.jobs.start_task("Asking Indico what is new", work)
        self._json({"job": self.jobs.status(job_id)})

    # -- Indico: its answer, the editor's account, keeping it in step ----------
    def _indico_refresh(self, body: dict) -> None:
        import httpx

        from src.indico_client.client import IndicoError

        if self.pool:
            # An editor joined to the chief's desk has no Indico token: the
            # chief's desk keeps Indico's answer, and this copies it.
            self._json(self.pool.refresh_conference())
            return
        try:
            self._json(indico_module.refresh(self.root))
        except IndicoError as exc:
            self._error(str(exc), HTTPStatus.BAD_GATEWAY)
        except httpx.HTTPError as exc:
            self._error(f"Could not reach Indico ({type(exc).__name__}). Check the "
                        "internet connection; the list still shows what the pull "
                        "recorded.", HTTPStatus.BAD_GATEWAY)

    def _indico_url(self) -> str:
        if self.chief:
            return self.chief.url
        if self.pool:
            url = self.pool.view().get("indico", "")
            if not url:
                raise ValueError("the chief editor's desk has not said which Indico it uses "
                                 "yet; try again once it is reachable")
            return url
        conference = indico_module.Conference.open(self.root)
        from src.desk.chief import DEFAULT_URL

        return (conference.base_url if conference and conference.base_url else DEFAULT_URL)

    def _indico_account(self, body: dict) -> None:
        if body.get("disconnect"):
            account_module.disconnect(self.home)
            self._json(self._account())
            return
        account_module.connect(str(body.get("token", "")), self._indico_url(), self.home)
        if self.sync:
            self.sync.wake.set()              # read Indico with it straight away
        self._json(self._account())

    def _chief_indico_sync(self, body: dict) -> None:
        if not self.sync:
            raise ValueError("only the chief editor's desk keeps Indico in step")
        was_on = self.sync.enabled
        self.sync.set_enabled(bool(body.get("enabled")))
        if self.sync.enabled and not was_on and self.sharing:
            # Papers taken while it was off are assigned now.
            self.sharing.assign_held()
        self._json(self.sync.view())

    def _chief_given_up(self, body: dict) -> None:
        """Papers editors gave up; with ``dismiss``, the chief has seen one (or "all")."""
        if not self.sharing:
            raise ValueError("only the chief editor's desk hears from editors")
        notice = str(body.get("dismiss", "")).strip()
        if notice:
            self.sharing.dismiss(notice)
        self._json({"given_up": self.sharing.given_up()})

    def _chief_free(self, body: dict) -> None:
        """Free a paper from whoever holds it, so any editor can take it."""
        if not self.sharing:
            raise ValueError("only the chief editor's desk frees papers")
        folder = self._folder(body.get("folder"))
        self._json({"freed": self.sharing.free(state_module.submission_name(folder))})

    def _chief_editing_desk(self, body: dict) -> None:
        """Open the chief's own editing desk (starting it if need be)."""
        if not self.editing:
            raise ValueError("this desk cannot open an editing desk")
        self._json({"url": self.editing.open()})

    # -- an editor joined to the chief's desk ------------------------------
    def _joined(self):
        if self.pool is None:
            raise ValueError("this desk is not joined to a chief editor's desk "
                             "(start it with --join)")
        return self.pool

    def _pool_papers(self, body: dict) -> None:
        self._json(self._joined().listing())

    def _pool_take(self, body: dict) -> None:
        mode = str(body.get("mode") or "edit")
        folder = self._joined().take(str(body.get("paper", "")), mode)
        self._json({"folder": str(folder), "mode": mode})

    def _qa(self, body: dict) -> None:
        """The QA of a paper taken for QA: passed, or failed back to editing."""
        pool = self._joined()
        folder = self._folder(body.get("folder"))
        if pool.mode_of(folder) != "qa":
            raise ValueError("this paper was taken to edit it, not for QA")
        verdict = str(body.get("verdict", ""))
        if verdict not in ("passed", "failed"):
            raise ValueError("a QA is passed or failed")
        note = " ".join(str(body.get("note", "")).split())[:2000]
        if verdict == "failed" and not note:
            raise ValueError("say what needs fixing: the editor who takes it to re-edit "
                             "reads it")
        folder, review = self._with_state(body)
        me = self._me()
        at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        review.qa.status, review.qa.by, review.qa.at, review.qa.note = verdict, me.name, at, note
        review.qa.history.append({"status": verdict, "by": me.name, "at": at, "note": note})
        if verdict == "failed":
            review.status, review.closed_at = "in_review", ""    # back to editing
        review.save(folder)
        claim_module.release(folder, me)
        result = {"verdict": verdict}
        # Sent to the chief one last time, and given back, as when finishing.
        try:
            pool.give_back(folder)
            result["pool"] = "sent"
        except remote_module.Refused as exc:
            result["pool_error"] = str(exc)
        except remote_module.PoolError as exc:
            result["pool_error"] = (f"{exc} It is sent as soon as the chief editor's "
                                    "desk answers.")
        self._json(result)

    def _pool_send(self, body: dict) -> None:
        pool = self._joined()
        folder = self._folder(body.get("folder"))
        pool.require_held(folder)
        pool.send(folder)
        self._json(self._view(folder))
