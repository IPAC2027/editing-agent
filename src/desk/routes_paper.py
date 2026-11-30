"""The desk's routes that change or show one paper.

Deciding suggestions, notes and hand edits, the references' own text, tags,
setting a paper aside, compiling the preview, the letter, preparing papers,
finishing and reopening. Every change goes through ``_with_state``, which
claims the paper and loads its review state; the whole request holds the
paper's lock (see :mod:`src.desk.locks`).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from src.desk import claim as claim_module
from src.desk import finish, paper_view, workfolder
from src.desk import indico as indico_module
from src.desk import letter as letter_module
from src.desk import me as me_module
from src.desk import paper as paper_module
from src.desk import remote as remote_module
from src.desk import state as state_module
from src.desk.handler import BaseDeskHandler
from src.desk.state import EditorNote, ManualEdit, ReviewState

log = logging.getLogger(__name__)


class PaperRoutes(BaseDeskHandler):
    """Routes about one paper."""

    def _title_authors(self, body: dict) -> None:
        from src.desk import title_check

        folder, review = self._with_state(body)
        conference = indico_module.Conference.open(folder.parent.parent)
        action = str(body.get("action", ""))
        title_check.act(
            review, action, body,
            front=title_check.front_for(folder, paper_module.Paper(folder).report),
            record=conference.record(folder) if conference else None,
        )
        if action in ("agreed", "declined", "apply", "restart"):
            # The author answered (or the wait is over): the paper is back in work.
            review.hold = state_module.HoldState()
        review.touch()
        review.save(folder)
        self._json(self._view(folder))

    def _format_references(self, body: dict) -> None:
        from src.desk.references_page import check_reference_list

        text = str(body.get("text") or "")
        if not text.strip():
            raise ValueError("paste at least one reference")
        self._json(check_reference_list(text))     # always looked up

    def _claim(self, body: dict) -> None:
        """Take a paper, take it over from a colleague, or let it go."""
        folder = self._folder(body.get("folder"))
        me = self._me()
        action = str(body.get("action", ""))
        if self.pool:
            paper = self.pool.paper_of(folder)
            problem = ""
            if action == "take":
                folder = self.pool.take(paper)
            elif action == "release":
                # Giving the paper up: the work so far goes first, and the
                # chief's page is told, with the editor's reason.
                reason = " ".join(str(body.get("reason", "")).split())[:500]
                try:
                    self.pool.give_back(folder, reason=reason)
                except remote_module.Refused as exc:
                    problem = str(exc)
                except remote_module.PoolError as exc:
                    problem = (f"{exc} The paper is given up as soon as the chief "
                               "editor's desk answers.")
                claim_module.release(folder, me)
            elif action == "send":
                self.pool.send(folder)
            else:
                raise ValueError("only the chief editor can take a paper over from a "
                                 "colleague; ask them")
            view = self._view(folder)
            if problem:
                view["pool_error"] = problem
            self._json(view)
            return
        if action == "take":
            claim_module.take(folder, me)
        elif action == "take_over":
            claim_module.take_over(folder, me)
            self._indico_wants(folder)
            # The letter is signed by the paper's editor: from now on, that is us.
            if me.name:
                review = ReviewState.load(folder)
                review.editor = me.name
                review.save(folder)
        elif action == "release":
            if claim_module.release(folder, me) and ReviewState.load(folder).status not in (
                    "done", "needs_author"):
                self._indico_wants(folder, unassign=True)
        else:
            raise ValueError("a claim is take, take_over or release")
        self._json(self._view(folder))

    def _set_editor(self, body: dict) -> None:
        changes: dict[str, object] = {"editor": str(body.get("editor", "")).strip()[:120]}
        if "compile" in body:
            changes["compile"] = bool(body.get("compile"))
        config = me_module.update_settings(self.home, **changes)
        self._json({"editor": config.get("editor", ""),
                    "compile": config.get("compile", True)})

    def _decide(self, body: dict) -> None:
        folder, review = self._with_state(body)
        edit_id = str(body.get("id", ""))
        decision = str(body.get("decision", "undecided"))
        if decision not in ("accepted", "rejected", "reverted", "undecided"):
            raise ValueError(
                "a decision is accept, reject, revert or undecided"
            )
        review.decide(edit_id, decision)
        review.save(folder)
        self._json(self._view(folder))

    def _edit_note(self, body: dict) -> None:
        folder, review = self._with_state(body)
        review.set_edit_note(str(body.get("id", "")), str(body.get("note", "")))
        review.save(folder)
        self._json({"ok": True})

    def _finding(self, body: dict) -> None:
        folder, review = self._with_state(body)
        key = str(body.get("key", ""))
        if "handled" in body:
            review.set_handled(key, bool(body.get("handled")))
        if "note" in body:
            review.set_finding_note(key, str(body.get("note", "")))
        review.save(folder)
        self._json({"ok": True})

    def _my_note(self, body: dict) -> None:
        folder, review = self._with_state(body)
        text = str(body.get("text", "")).strip()
        if not text:
            raise ValueError("the note is empty")
        severity = str(body.get("severity", "worth_a_look"))
        if severity not in state_module.SEVERITY_CHOICES:
            severity = "worth_a_look"
        note = review.add_note(EditorNote(
            text=text[:4000],
            where=str(body.get("where", "")).strip()[:200],
            severity=severity,
            for_author=bool(body.get("for_author", True)),
        ))
        review.save(folder)
        self._json({"note": note.model_dump(), "paper": self._view(folder)})

    def _delete_my_note(self, body: dict) -> None:
        folder, review = self._with_state(body)
        review.remove_note(str(body.get("id", "")))
        review.save(folder)
        self._json(self._view(folder))

    def _my_edit(self, body: dict) -> None:
        folder, review = self._with_state(body)
        try:
            line = int(str(body.get("line")))
        except (TypeError, ValueError) as exc:
            raise ValueError("no line number was given") from exc
        before = str(body.get("before", ""))
        after = str(body.get("after", ""))
        if before == after:
            raise ValueError("that line is unchanged, so there is nothing to save")
        if "\n" in after or "\r" in after:
            raise ValueError("a line edit cannot add new lines — edit one line at a time")

        # A line of another file of the editing version (an \\input file, the
        # .bib…), or of the paper's main .tex.
        paper = paper_module.Paper(folder)
        name = str(body.get("file") or "")
        if name == workfolder.project_name(folder, paper.source_path):
            name = ""
        if name and not workfolder.editable(paper, name):
            raise ValueError("that file is not a text file of the editing version")

        # Verify the line still says what the editor was shown: at its number,
        # or (when an addition above it moved it) anywhere in the text.
        current = workfolder.text_of(paper, name) if name else paper_module.compose(paper)
        lines = current.splitlines()
        if not (0 < line <= len(lines)) or lines[line - 1] != before:
            if before not in lines:
                raise ValueError(
                    "that line has changed since the page was loaded. Reload the paper "
                    "and try again — nothing was saved."
                )

        edit = review.add_manual_edit(ManualEdit(
            line=line, before=before, after=after, file=name,
            note=str(body.get("note", "")).strip()[:2000],
        ))
        review.save(folder)
        self._json({"edit": edit.model_dump(), "paper": self._view(folder)})

    def _edit_text(self, body: dict) -> None:
        """Accept a suggestion in the editor's own wording (``text`` null: drop it)."""
        folder, review = self._with_state(body)
        edit_id = str(body.get("id", ""))
        edit = paper_module.Paper(folder).find_edit(edit_id)
        if edit is None:
            raise ValueError("that suggestion is not part of this paper any more; reload it")
        text = body.get("text")
        if text is not None:
            text = str(text)[:20000]
            if text == edit.before:
                raise ValueError("that is the text as submitted: choose “Keep as submitted”")
        review.set_edit_text(edit_id, text)
        review.save(folder)
        self._json(self._view(folder))

    def _ref_text(self, body: dict) -> None:
        """The editor's own text for a whole reference (``text`` null: drop it)."""
        folder, review = self._with_state(body)
        ref = str(body.get("ref", ""))
        paper = paper_module.Paper(folder)
        record = next((r for r in paper.reference_records
                       if paper_module.ref_id(r) == ref), None)
        if record is None:
            raise ValueError("that reference is not part of this paper any more; reload it")
        text = body.get("text")
        if text is not None:
            text = str(text).strip()[:20000]
            if not text:
                raise ValueError("the reference is empty")
            if record.get("origin") == "bibitem" and "\\bibitem" in text:
                raise ValueError("write the reference without its \\bibitem{…}: only the "
                                 "text after it")
            if record.get("origin") == "bib":
                if not text.startswith("@") or text.count("{") != text.count("}"):
                    raise ValueError("a .bib entry starts with @type{key, and its braces "
                                     "must balance")
            if record.get("origin") == "word" and record.get("paragraph_count", 1) != 1:
                raise ValueError("this reference spans several paragraphs in the Word file, "
                                 "so it is changed in Word; add a note instead")
        review.set_ref_text(ref, text)
        review.save(folder)
        self._json(self._view(folder))

    def _tags(self, body: dict) -> None:
        """Tick or untick one JACoW tag (``reset``: back to what the desk proposes)."""
        from src.indico_client.tags import SERVICE_OWNED, VOCABULARY

        folder, review = self._with_state(body)
        if body.get("reset"):
            review.tags = {}
        else:
            code = str(body.get("code", "")).strip()
            if code not in VOCABULARY or code in SERVICE_OWNED:
                raise ValueError(f"{code or 'that'} is not a tag an editor sets")
            review.tags[code] = bool(body.get("on"))
        review.touch()
        review.save(folder)
        self._json(self._view(folder))

    def _hold(self, body: dict) -> None:
        """Set a paper aside while waiting for the author, or take it up again.

        The paper stays this editor's: it only leaves their list of papers to
        work on now. Until when is the deadline in the email to the author, if
        one was sent.
        """
        folder, review = self._with_state(body)
        action = str(body.get("action", ""))
        if action == "set":
            ta = review.title_authors
            review.hold = state_module.HoldState(
                since=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                until=ta.deadline if ta.sent_at else "",
                reason=" ".join(str(body.get("reason", "")).split())[:300]
                or "waiting for the author's reply",
                by=self._me().name)
            review.touch()
        elif action == "clear":
            review.hold = state_module.HoldState()
        else:
            raise ValueError("set a paper aside (set) or take it up again (clear)")
        review.save(folder)
        if self.pool:
            try:
                self.pool.send(folder)
            except remote_module.PoolError:
                pass                  # sent with the next change, as any change is
        self._json(self._view(folder))

    def _place(self, body: dict) -> None:
        """Remember the paper and tab the editor is on, to come back to them."""
        folder = str(body.get("folder") or "")
        place = None
        if folder:
            self._folder(folder)                 # inside this desk's folder, or refused
            place = {"folder": folder, "tab": str(body.get("tab") or "")[:20]}
        me_module.update_settings(self.home, last_place=place)
        self._json({"ok": True})

    def _compile(self, body: dict) -> None:
        """Compile the paper as it stands into ``<ID>_preview.pdf``, in the background."""
        folder = self._folder(body.get("folder"))
        paper = paper_module.Paper(folder)
        if paper.kind != "latex" or not paper.source:
            raise ValueError("only a LaTeX paper is compiled here; a Word paper's PDF is the "
                             "author's")
        label = f"Compiling {paper.paper_id}"
        if any(job.get("label") == label for job in self.jobs.active()):
            raise ValueError("this paper is already being compiled")

        def work(progress) -> None:
            fresh = paper_module.Paper(folder)
            text = paper_module.compose(fresh)
            stem = paper_view.preview_name(fresh)[:-4]
            result = finish.build_pdf(fresh, text, stem)
            if result is None:
                progress(error="No LaTeX was found on this computer, so the paper could "
                               "not be compiled.")
            elif not result.success:
                first = (result.errors or [result.log_excerpt or "the build failed"])[0]
                progress(error=f"The paper did not compile: {first}")

        job_id = self.jobs.start_task(label, work)
        self._json({"job": self.jobs.status(job_id)})

    def _grammar(self, body: dict) -> None:
        """Check the paper's grammar with the local model, in the background.

        Paragraph by paragraph, about half a minute each. What comes back is
        written to ``edits_grammar.json`` as suggestions (src.autofix.grammar);
        running it again replaces them, and a fix found again keeps its id and
        so the editor's decision on it.
        """
        from src.desk import locks
        from src.desk.jobs import grammar_label

        folder, _review = self._with_state(body)       # claims the paper, like any change
        if not self.jobs.llm:
            raise ValueError("The grammar check needs the local model, and this desk was "
                             "started without one. Start the desk with --llm while Ollama "
                             "is running.")
        paper = paper_module.Paper(folder)
        word = paper.kind == "word"
        if word:
            if not paper.screened or paper.source_path is None \
                    or paper.source_path.suffix.lower() != ".docx":
                raise ValueError("The grammar check is for a prepared paper (.docx or LaTeX).")
        elif paper.kind != "latex" or not paper.source or not paper.editset \
                or paper.source_path is None:
            raise ValueError("The grammar check is for a prepared LaTeX paper.")
        label = grammar_label(paper.paper_id)
        if any(job.get("label") == label for job in self.jobs.active()):
            raise ValueError("this paper's grammar is already being checked")
        pool = self.pool
        file = paper.source_path.name

        def word_work(progress) -> None:
            from src.autofix import word_grammar
            from src.llm import client

            fresh = paper_module.Paper(folder)
            doc = fresh.source_path
            if doc is None:
                progress(error="The paper's Word file is gone, so its grammar was not checked.")
                return
            sha = word_grammar.file_sha256(doc)
            # The paper's own corrections come first; earlier grammar ones are replaced.
            taken: dict[int, list[tuple[int, int]]] = {}
            for c in fresh.word_corrections:
                if str(c.get("id", "")).startswith("G"):
                    continue
                for span in c.get("spans") or []:
                    taken.setdefault(c.get("paragraph_index", -1), []).append(
                        (span["start"], max(span["end"], span["start"] + 1)))
            model = client.settings()["model"]
            progress(current="reading the paper")
            try:
                corrections, summary = word_grammar.grammar_corrections(
                    doc, taken=taken, model=model,
                    progress=lambda done, total: progress(
                        done=done, total=total, current=f"paragraph {done} of {total}"))
            except Exception:  # noqa: BLE001 — said on the page in plain words, logged in full
                log.warning("grammar check of %s failed", folder.name, exc_info=True)
                progress(error="The local model did not answer, so the grammar was not "
                               "checked and earlier suggestions are kept. Is Ollama running?")
                return
            with locks.paper(folder):
                now = paper_module.Paper(folder)
                if now.source_path is None or word_grammar.file_sha256(now.source_path) != sha \
                        or not now.out_dir.is_dir():
                    progress(error="The paper changed while its grammar was being checked, "
                                   "so nothing was kept. Check it again.")
                    return
                word_grammar.write(now.out_dir, now.source_path, corrections, summary, model)
            if pool:
                pool.changed(folder)            # the suggestions travel with the paper

        def work(progress) -> None:
            from src.autofix import grammar
            from src.llm import client

            fresh = paper_module.Paper(folder)
            source = fresh.source
            # The paper's own suggestions come first; earlier grammar ones are replaced.
            taken = [(e.start, max(e.end, e.start + 1))
                     for e in (fresh.editset.edits if fresh.editset else [])
                     if not e.id.startswith("G")]
            model = client.settings()["model"]
            progress(current="reading the paper")
            try:
                edits, summary = grammar.grammar_edits(
                    source, file=file, taken=taken, model=model,
                    progress=lambda done, total: progress(
                        done=done, total=total, current=f"paragraph {done} of {total}"))
            except Exception:  # noqa: BLE001 — said on the page in plain words, logged in full
                log.warning("grammar check of %s failed", folder.name, exc_info=True)
                progress(error="The local model did not answer, so the grammar was not "
                               "checked and earlier suggestions are kept. Is Ollama running?")
                return
            with locks.paper(folder):
                now = paper_module.Paper(folder)
                if now.source != source or not now.out_dir.is_dir():
                    progress(error="The paper changed while its grammar was being checked, "
                                   "so nothing was kept. Check it again.")
                    return
                grammar.write(now.out_dir, source, file, edits, summary, model)
            if pool:
                pool.changed(folder)            # the suggestions travel with the paper

        job_id = self.jobs.start_task(label, word_work if word else work)
        self._json({"job": self.jobs.status(job_id)})

    def _delete_my_edit(self, body: dict) -> None:
        folder, review = self._with_state(body)
        review.remove_manual_edit(str(body.get("id", "")))
        review.save(folder)
        self._json(self._view(folder))

    def _paper_note(self, body: dict) -> None:
        folder, review = self._with_state(body)
        review.paper_note = str(body.get("note", "")).strip()[:8000]
        review.touch()
        review.save(folder)
        self._json({"ok": True})

    def _letter(self, body: dict) -> None:
        folder, review = self._with_state(body)
        text = str(body.get("letter", ""))
        review.letter_override = "" if body.get("reset") else text[:40000]
        review.touch()
        review.save(folder)
        self._json({"letter": letter_module.letter_text(paper_module.Paper(folder)),
                    "letter_override": review.letter_override})

    def _prepare(self, body: dict) -> None:
        # Preparing rewrites the agent's files under a paper (the editor's
        # decisions are kept), so a paper another desk is editing is left alone.
        if self.pool:
            raise ValueError("Papers are prepared on the chief editor's desk. Ask them "
                             "to prepare this one again if it needs it.")
        compile_pdf = bool(self._config().get("compile", True))
        desk_id = self._me().desk_id

        def theirs(folder: Path) -> claim_module.Claim | None:
            held = claim_module.current(folder)
            return held if held and held.desk_id != desk_id else None

        skipped = 0
        left = {"held": 0, "finished": 0}
        if body.get("all"):
            from src.desk.reprepare import left_alone

            folders = []
            for folder in state_module.submission_folders(self.root):
                prepared = (folder / "aiagent_prescreen" / "report.json").exists()
                if not body.get("force") and prepared:
                    continue
                if body.get("force"):
                    # Prepare all again: not a paper someone is editing, and not
                    # one whose reviewed files are written (unless asked).
                    why = left_alone(folder, desk_id)
                    if why == "finished" and body.get("include_finished"):
                        why = ""
                    if why:
                        left[why] += 1
                        continue
                if theirs(folder):
                    skipped += 1
                    continue
                folders.append(folder)
            label = (f"Preparing {len(folders)} paper(s) again" if body.get("force")
                     else f"Preparing {len(folders)} paper(s)")
            if body.get("dry_run"):
                from src.workflow.prescreen import preparation_build

                build = preparation_build()
                outdated = sum(1 for f in folders if json.loads(
                    (f / "aiagent_prescreen" / "report.json").read_text(encoding="utf-8")
                    if (f / "aiagent_prescreen" / "report.json").exists() else "{}"
                ).get("prepared_by") != build)
                self._json({"would_prepare": len(folders), "outdated": outdated,
                            "held": left["held"] + skipped, "finished": left["finished"]})
                return
        else:
            folders = [self._folder(body.get("folder"))]
            held = theirs(folders[0])
            if held:
                raise claim_module.Held(held, desk_id)
            label = f"Preparing {state_module.submission_name(folders[0])}"
        held = skipped + left["held"]
        if not folders:
            message = "Every paper is already prepared."
            if held or left["finished"]:
                message = "Nothing to prepare: " + "; ".join(part for part in (
                    f"{held} paper(s) left alone because another editor is working on them"
                    if held else "",
                    f"{left['finished']} finished paper(s) left alone" if left["finished"]
                    else "") if part) + "."
            self._json({"job": None, "message": message})
            return
        job_id = self.jobs.start(label, folders, compile_pdf=compile_pdf, desk_id=desk_id)
        self._json({"job": self.jobs.status(job_id), "skipped": held,
                    "finished": left["finished"]})

    def _close(self, body: dict) -> None:
        if self.pool and self.pool.mode_of(self._folder(body.get("folder"))) == "qa":
            raise ValueError("this paper was taken for QA: pass or fail its QA instead")
        folder, review = self._with_state(body)
        # Edited again after a failed QA: it waits for a new QA (the failed one
        # stays in the history).
        if review.qa.status == "failed":
            review.qa = state_module.QAState(history=review.qa.history)
        editor = str(body.get("editor", "")).strip()
        if editor:
            review.editor = editor[:120]
        status = str(body.get("status", "done"))
        if status not in ("done", "needs_author"):
            status = "done"
        review.save(folder)
        result = finish.close_paper(
            folder, status=status,
            compile_pdf=bool(self._config().get("compile", True)),
        )
        # Finished, or back with the author: either way nobody is editing it now.
        claim_module.release(folder, self._me())
        if self.pool:
            # Sent to the chief one last time, and given back. If the chief's
            # desk cannot be reached now, it is sent (and given back) later.
            try:
                self.pool.give_back(folder)
                result["pool"] = "sent"
            except remote_module.Refused as exc:
                result["pool_error"] = str(exc)
            except remote_module.PoolError as exc:
                result["pool_error"] = (f"{exc} It is sent as soon as the chief "
                                        "editor's desk answers.")
        self._json(result)

    def _reopen(self, body: dict) -> None:
        folder, review = self._with_state(body)
        review.status = "in_review"
        review.closed_at = ""
        review.save(folder)
        self._json(self._view(folder))
