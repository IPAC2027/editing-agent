"""The routes only a study desk has (``aiagent study``; src.desk.study)."""

from __future__ import annotations

from src.desk.handler import BaseDeskHandler


class StudyRoutes(BaseDeskHandler):
    """What the editors did with each paper, and the measurement over the conference."""

    def _study_rows(self) -> dict:
        """Per paper (by folder name): who edited it, their tags, whether it can be compared."""
        from src.desk import study as study_module

        if not self.study:
            return {}
        rows = {}
        for code, entry in study_module.entries(self.study.workspace).items():
            usable, reason = entry.usability()
            rows[code] = {"editors_tags": study_module.editors_tags(entry),
                          "edited_by": entry.editor,
                          "comparable": usable, "why_not": "" if usable else reason}
        return rows

    def _study_measure(self, body: dict) -> None:
        from src.desk import study as study_module

        if not self.study:
            raise ValueError("Measuring against the editors is for a study desk.")
        label = "Measuring against the editors"
        if any(job.get("label") == label for job in self.jobs.active()):
            raise ValueError("the conference is already being measured")
        workspace = self.study.workspace

        def work(progress) -> None:
            progress(current="reading the papers")
            study_module.measure(workspace, progress=progress)

        job_id = self.jobs.start_task(label, work)
        self._json({"job": self.jobs.status(job_id)})
