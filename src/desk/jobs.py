"""Background jobs: preparing papers and compiling them without blocking the page.

The page asks for a job and then asks how it is going (``/api/job``); the work
runs on a thread of its own, and one bad paper never stops a batch.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from pathlib import Path

from src.desk import state as state_module

log = logging.getLogger(__name__)


def grammar_label(paper_id: str) -> str:
    """The job that checks one paper's grammar, as the page and the routes name it."""
    return f"Checking grammar of {paper_id}"


# ---------------------------------------------------------------------------
# Background jobs (preparing papers)
# ---------------------------------------------------------------------------

class JobRunner:
    """Runs a screening pass without blocking the page.

    Preparing a paper takes seconds without a build and a minute or so with
    one; the editor should see progress rather than a frozen tab.
    """

    def __init__(self, *, llm: bool = False) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}
        # Whether preparing a paper may consult a local model.  Held here
        # rather than read from the environment inside the worker, so that what
        # the launcher window announced is exactly what every paper gets.
        self.llm = llm

    def start(self, label: str, folders: list[Path], *, compile_pdf: bool,
              desk_id: str | None = None) -> str:
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {
                "id": job_id,
                "label": label,
                "total": len(folders),
                "done": 0,
                "current": "",
                "finished": False,
                "errors": [],
                "notes": [],
                "started": time.time(),
                "current_since": time.time(),
            }
        thread = threading.Thread(
            target=self._run, args=(job_id, folders, compile_pdf, desk_id), daemon=True,
        )
        thread.start()
        return job_id

    def _run(self, job_id: str, folders: list[Path], compile_pdf: bool,
             desk_id: str | None = None) -> None:
        from src.desk.reprepare import prepare_keeping_work
        from src.workflow.prescreen import prescreen

        for folder in folders:
            name = state_module.submission_name(folder)
            with self._lock:
                self._jobs[job_id]["current"] = name
                self._jobs[job_id]["current_since"] = time.time()
            try:
                # Prepared again, the editor's decisions follow their edits to
                # the new ids (src.desk.reprepare).
                kept = prepare_keeping_work(folder, lambda f: prescreen(
                    f, compile=compile_pdf, git=True, llm=self.llm), desk_id=desk_id)
                if kept.get("skipped"):
                    with self._lock:
                        self._jobs[job_id]["notes"].append(
                            f"{name}: left alone, an editor took it meanwhile")
                if kept["dropped"]:
                    with self._lock:
                        self._jobs[job_id]["notes"].append(
                            f"{name}: {len(kept['dropped'])} earlier decision(s) no longer "
                            "apply, because the suggestion changed")
            except Exception as exc:  # noqa: BLE001 — one bad paper must not stop a batch
                log.exception("preparing %s failed", folder.name)
                with self._lock:
                    self._jobs[job_id]["errors"].append(
                        f"{folder.name}: {type(exc).__name__}: {exc}"
                    )
            finally:
                with self._lock:
                    self._jobs[job_id]["done"] += 1
        with self._lock:
            self._jobs[job_id]["finished"] = True
            self._jobs[job_id]["current"] = ""

    def start_task(self, label: str, work) -> str:
        """Run *work(progress)* in the background; *progress* updates the job.

        ``progress(label=, done=, total=, current=)`` changes what the page
        shows; ``progress(error=...)`` adds a line to the job's errors.
        """
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {"id": job_id, "label": label, "total": 0, "done": 0,
                                  "current": "", "finished": False, "errors": [],
                                  "step": "", "started": time.time(),
                                  "current_since": time.time()}

        def progress(**changes) -> None:
            with self._lock:
                job = self._jobs[job_id]
                if "error" in changes:
                    job["errors"].append(str(changes.pop("error")))
                if changes.get("current") and changes["current"] != job["current"]:
                    job["current_since"] = time.time()
                job.update(changes)

        def run() -> None:
            try:
                work(progress)
            except Exception as exc:  # noqa: BLE001 — reported on the page, not lost
                log.exception("%s failed", label)
                progress(error=f"{type(exc).__name__}: {exc}")
            finally:
                progress(finished=True, current="")

        threading.Thread(target=run, daemon=True).start()
        return job_id

    @staticmethod
    def _view(job: dict) -> dict:
        """The job as the page shows it, with how long it and its paper have taken."""
        view = dict(job)
        now = time.time()
        if "started" in job:
            view["elapsed"] = round(now - job["started"])
            view["current_elapsed"] = round(now - job.get("current_since", now))
        return view

    def status(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            return self._view(job) if job else {"id": job_id, "missing": True}

    def active(self) -> list[dict]:
        with self._lock:
            return [self._view(job) for job in self._jobs.values() if not job["finished"]]
