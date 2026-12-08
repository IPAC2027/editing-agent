"""JACoW conference-paper pre-screening agent — command line.

Three modes (see the front door at the end of this file):

    aiagent serve [FOLDER] [--event N]   production, the chief editor's computer:
                                         the managing page (Indico, download,
                                         preparing) and the editors' door
    aiagent join ADDRESS --code CODE     production, each editor's computer
    aiagent                              the desk this computer joined (launchers)

    aiagent study CONFERENCE             a finished conference, to improve the tool:
                                         local only, never writes to the download

    aiagent download FOLDER --event N    a conference from Indico, for study and
                                         training material (reads only)

Everything else is ``aiagent tools <command>`` (old names still work):

    prescreen       screen one submission folder
    prescreen-all   screen every submission under a directory
    rules           inspect the versioned JACoW rule pack
    indico          list a conference's papers in Indico (reads only)
    corpus, corpus-diff, corpus-score   measure the tool against the editors
    finetune-data, finetune-eval        the reference model's training data
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import typer
from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

load_dotenv()

app = typer.Typer(
    name="aiagent",
    help="Pre-screening agent for JACoW/IPAC conference paper submissions.",
    add_completion=False,
)
console = Console()


# ---------------------------------------------------------------------------
# Shared presentation
# ---------------------------------------------------------------------------

def _configure_llm(llm: bool | None, model: str | None,
                   base_url: str | None) -> bool:
    """Settle whether a model is in play, and return the answer.

    ``--llm`` / ``--no-llm`` wins; with neither, ``LLM_ENABLED`` from the
    environment or ``.env`` decides.  There is one answer, and every part of a
    run reads it from here: the alternative was a half-on state where the flag
    governed some uses of a model and the environment governed others, so a
    ``.env`` saying ``LLM_ENABLED=true`` bought an editor part of a model
    without saying which part.
    """
    if model:
        os.environ["LLM_MODEL"] = model
    if base_url:
        os.environ["LLM_BASE_URL"] = base_url
    if llm is None:
        from src.llm.client import is_enabled

        return is_enabled()
    os.environ["LLM_ENABLED"] = "true" if llm else "false"
    return llm


def _counts(paper) -> tuple[int, int, int, int]:
    """``(errors, warnings, auto_applied, decisions_pending)``.

    Read from the EditSet, never from a per-finding flag: that is what keeps
    the console, the report and the file on disk in agreement.
    """
    findings = getattr(paper, "findings", [])
    errors = sum(1 for f in findings if f.severity.value == "error")
    warnings = sum(1 for f in findings if f.severity.value == "warning")
    editset = paper.__dict__.get("editset")
    auto = len(editset.auto) if editset else paper.__dict__.get("auto_applied", 0)
    pending = len(editset.suggested) if editset else paper.__dict__.get(
        "decisions_pending", 0
    )
    structural = paper.__dict__.get("structural")
    if structural is not None:
        pending += len(structural.decisions)
    return errors, warnings, auto, pending


def _verdict(errors: int, warnings: int, pending: int) -> str:
    if errors:
        return "[red]needs work[/red]"
    if pending:
        return "[yellow]decisions waiting[/yellow]"
    if warnings:
        return "[yellow]review[/yellow]"
    return "[green]clean[/green]"


def _one_line(paper) -> None:
    errors, warnings, auto, pending = _counts(paper)
    icon = "🔴" if errors else ("🟡" if (pending or warnings) else "🟢")
    console.print(
        f"{icon} [bold]{paper.paper_id:8}[/bold] "
        f"auto={auto:<3} decisions={pending:<3} "
        f"problems={errors:<3} style={warnings}"
    )


# ---------------------------------------------------------------------------
# indico — the editor's own credential against the editing API
# ---------------------------------------------------------------------------

@app.command()
def indico(
    url: str = typer.Option("https://indico.jacow.org", "--url",
                            envvar="INDICO_URL", help="Indico site."),
    event: int = typer.Option(..., "--event", envvar="INDICO_EVENT",
                              help="Event id, e.g. 82."),
    editable_type: str = typer.Option("paper", "--type", help="paper, slides or poster."),
    show_tags: bool = typer.Option(False, "--tags",
                                   help="List the event's tag vocabulary instead."),
    todo: bool = typer.Option(False, "--todo", help="Only papers with no editor yet."),
) -> None:
    """List a conference's papers from Indico, using your own token.

    Reads only.  The token is the one pasted into the desk's Indico box (else
    ``INDICO_TOKEN`` or your OS keyring) and is never printed.  Create one at
    ``<indico>/user/tokens/`` with the ``read:everything`` scope.
    """
    from src.indico_client.client import IndicoClient, IndicoError, load_token

    try:
        client = IndicoClient(base_url=url, event_id=event,
                              token=load_token(), editable_type=editable_type,
                              read_only=True)
        if show_tags:
            table = Table(title=f"Tag vocabulary — event {event}")
            table.add_column("Code"); table.add_column("Used"); table.add_column("Title")
            for tag in client.tags():
                table.add_row(tag.code, "yes" if tag.is_used_in_revision else "",
                              tag.title[:78])
            console.print(table)
            return

        rows = client.list_editables()
    except IndicoError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)

    submitted = [r for r in rows if r.submitted]
    if todo:
        submitted = [r for r in submitted if not r.editor_name]

    table = Table(title=f"Event {event} — {len(submitted)} of {len(rows)} submitted")
    table.add_column("Paper"); table.add_column("Title", max_width=48)
    table.add_column("Rev", justify="right"); table.add_column("Status")
    table.add_column("Editor"); table.add_column("Tags")
    for row in submitted:
        table.add_row(row.label, row.title, str(row.editable.revision_count),
                      row.state.replace("_", " "), row.editor_name,
                      " ".join(row.tag_codes))
    console.print(table)
    not_submitted = len(rows) - len([r for r in rows if r.submitted])
    if not_submitted:
        console.print(f"[dim]{not_submitted} contribution(s) with nothing "
                      f"submitted yet.[/dim]")


@app.command("indico-pull")
def indico_pull(
    destination: Path = typer.Argument(..., help="Folder to write the conference into."),
    url: str = typer.Option("https://indico.jacow.org", "--url", envvar="INDICO_URL"),
    event: int = typer.Option(..., "--event", envvar="INDICO_EVENT"),
    editable_type: str = typer.Option("paper", "--type"),
    which: str = typer.Option("first-last", "--revisions",
                              help="first-last, latest or all."),
    only: str = typer.Option("", "--only",
                             help="Comma-separated paper codes, e.g. MOX01,TUZ02."),
    refresh: bool = typer.Option(False, "--refresh",
                                 help="Ask Indico about every paper again, even those already downloaded."),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="Say what would be fetched and how big it is."),
) -> None:
    """The old name of 'aiagent download'."""
    _download(destination, url=url, event=event, editable_type=editable_type, which=which,
              only=only, refresh=refresh, dry_run=dry_run)


def _download(destination: Path, *, url: str, event: int, editable_type: str = "paper",
              which: str = "first-last", only: str = "", refresh: bool = False,
              dry_run: bool = False) -> None:
    """Download a conference from Indico (reads only; see 'aiagent download')."""
    from src.indico_client.client import IndicoClient, IndicoError, load_token
    from src.indico_client.pull import build_plan, _human, pull

    codes = {c.strip() for c in only.split(",") if c.strip()} or None
    try:
        client = IndicoClient(base_url=url, event_id=event, token=load_token(),
                              editable_type=editable_type, read_only=True)
        console.print(f"[dim]Reading event {event}…[/dim]")

        def _reading(index: int, total: int) -> None:
            if index == 1 or index % 50 == 0 or index == total:
                console.print(f"[dim]  reading {index}/{total}[/dim]")

        # Papers already fully downloaded are not asked about again, so a
        # restarted pull starts downloading almost at once (--refresh: ask anyway).
        plan = build_plan(client, which=which, only=codes,
                          destination=None if refresh else destination, on_read=_reading)
    except IndicoError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)

    console.print(f"[bold]{plan.summary()}[/bold]")
    if dry_run:
        table = Table(title="What would be downloaded")
        table.add_column("Paper"); table.add_column("Revisions")
        table.add_column("Size", justify="right"); table.add_column("Tags")
        for paper in plan.papers[:400]:
            table.add_row(
                paper.folder,
                ", ".join(r.role for r in paper.revisions) or f"[dim]{paper.note}[/dim]",
                _human(paper.bytes) if paper.revisions else "",
                " ".join(paper.row.tag_codes))
        console.print(table)
        console.print("[dim]Nothing was downloaded. Drop --dry-run to fetch.[/dim]")
        return

    def _progress(index: int, total: int, paper) -> None:
        console.print(f"  [{index}/{total}] {paper.folder} "
                      f"[dim]{_human(paper.bytes)}[/dim]")

    try:
        pull(client, destination, which=which, only=codes, plan=plan,
             on_paper=_progress)
    except IndicoError as exc:
        console.print(f"[red]{exc}[/red]")
        console.print("[dim]Already-downloaded files are kept; run again to "
                      "resume.[/dim]")
        raise typer.Exit(1)

    console.print(f"\n[green]Done.[/green] {destination}")
    if plan.failures:
        console.print(f"[yellow]{len(plan.failures)} file(s) could not be fetched "
                      "(run again to retry them):[/yellow]")
        for line in plan.failures[:20]:
            console.print(f"  {line}")
    console.print("[dim]index.json lists every paper; each folder has a "
                  "manifest.json with the editors' tags. File names Windows cannot "
                  "store (e.g. with '*') are saved with '_' instead; manifest.json "
                  "keeps the original name.[/dim]")
    console.print(f"Next: [bold]aiagent study {destination}[/bold]")


@app.command()
def corpus(
    folder: Path = typer.Argument(..., help="A conference pulled by 'indico-pull'."),
    usable_only: bool = typer.Option(False, "--usable-only",
                                     help="Count tags only on pairs we can learn from."),
    show_papers: bool = typer.Option(False, "--papers", help="List every paper."),
) -> None:
    """Describe a pulled conference: what can be learned from it, and what cannot.

    Runs no checks and scores nothing.  It answers how many papers give a real
    before/after pair, in what format, and what the editors said was wrong —
    joined with whether this agent can propose the same thing.
    """
    from src.corpus.index import load, measurable_sample, summary, tag_report

    try:
        data = load(folder)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)

    console.print(f"[bold]{summary(data)}[/bold]\n")

    sizes = Table(title="How much evidence there is")
    sizes.add_column("Checks"); sizes.add_column("Pairs to score on", justify="right")
    for label, count in measurable_sample(data).items():
        sizes.add_row(label, str(count))
    console.print(sizes)

    reasons = data.reasons()
    if reasons:
        skipped = Table(title="Why the rest cannot be used")
        skipped.add_column("Reason"); skipped.add_column("Papers", justify="right")
        for reason, count in reasons.most_common():
            skipped.add_row(reason, str(count))
        console.print(skipped)

    tags = Table(title="What the editors corrected"
                       + (" (usable pairs only)" if usable_only else ""))
    tags.add_column("Tag"); tags.add_column("Papers", justify="right")
    tags.add_column("Us"); tags.add_column("What it means", max_width=44)
    tags.add_column("Detail", max_width=40)
    from rich.markup import escape as _escape

    for row in tag_report(data, usable_only=usable_only):
        tags.add_row(row.code, str(row.papers), row.status,
                     _escape(row.title), _escape(row.detail))
    console.print(tags)

    if show_papers:
        listing = Table(title="Papers")
        listing.add_column("Paper"); listing.add_column("Format")
        listing.add_column("Usable"); listing.add_column("Tags")
        for paper in data.papers:
            usable, reason = paper.usability()
            listing.add_row(paper.code, paper.kind,
                            "yes" if usable else f"[dim]{reason}[/dim]",
                            " ".join(paper.tags))
        console.print(listing)


@app.command("corpus-diff")
def corpus_diff(
    folder: Path = typer.Argument(..., help="A conference pulled by 'indico-pull'."),
    top: int = typer.Option(25, "--top", help="How many recurring corrections to show."),
    only: str = typer.Option("", "--only", help="Comma-separated paper codes."),
) -> None:
    """Extract what the editors actually changed, paper by paper.

    Writes one json per paper into ``_diffs`` in the conference's study
    workspace (``<folder>.study``; the download itself is never written) and
    prints the corrections that recur most often across the conference — which
    is where candidate new checks come from.
    """
    from collections import Counter

    from rich.markup import escape

    from src.corpus.diff import diff_paper, write
    from src.corpus.index import load

    try:
        data = load(folder)
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)

    codes = {c.strip() for c in only.split(",") if c.strip()}
    papers = [p for p in data.usable if not codes or p.code in codes]
    if not papers:
        console.print("[yellow]No usable pairs to diff.[/yellow]")
        raise typer.Exit(1)

    diffs = [diff_paper(p) for p in papers]
    out = write(diffs, _study_workspace(folder) / "_diffs")

    total = sum(len(d.hunks) for d in diffs)
    small = sum(len(d.small) for d in diffs)
    per_paper = sorted(len(d.small) for d in diffs)

    shape = Table(title="What the editors changed")
    shape.add_column("Measure"); shape.add_column("Value", justify="right")
    shape.add_row("papers compared", str(len(diffs)))
    shape.add_row("corrections found", str(small))
    shape.add_row("whole-paragraph rewrites (excluded)", str(total - small))
    shape.add_row("median corrections per paper",
                  str(per_paper[len(per_paper) // 2]) if per_paper else "0")
    by_source = Counter(h.source for d in diffs for h in d.small)
    for source, count in by_source.most_common():
        shape.add_row(f"  from {source}", str(count))
    console.print(shape)

    notes = Counter(d.note for d in diffs if d.note)
    if notes:
        skipped = Table(title="Papers that yielded nothing")
        skipped.add_column("Reason"); skipped.add_column("Papers", justify="right")
        for note, count in notes.most_common():
            skipped.add_row(escape(note), str(count))
        console.print(skipped)

    recurring = Counter(h.signature for d in diffs for h in d.small)
    table = Table(title=f"The {top} most repeated corrections "
                        "(digits shown as #)")
    table.add_column("Times", justify="right"); table.add_column("Correction")
    for signature, count in recurring.most_common(top):
        # LaTeX is full of [!htb] and [width=...]; Rich would read those as
        # markup and silently render the row blank.
        table.add_row(str(count), escape(signature))
    console.print(table)
    console.print(f"[dim]{out}[/dim]")


@app.command("corpus-score")
def corpus_score(
    folder: Path = typer.Argument(..., help="A conference pulled by 'indico-pull'."),
    top: int = typer.Option(20, "--top", help="How many missed corrections to list."),
    only: str = typer.Option("", "--only", help="Comma-separated paper codes."),
    json_out: Path | None = typer.Option(None, "--json",
                                         help="Also write the zone and check scores as JSON."),
) -> None:
    """Score the agent's proposals against what the editors actually did.

    Prepares every author revision again — in the conference's study workspace
    (``<folder>.study``), never in the download — and looks for each proposed
    edit in the editors' real diff. Reports confirmed, contradicted and
    unconfirmed per check — and unconfirmed is not evidence of error.
    """
    from rich.markup import escape

    from src.corpus.diff import diff_paper
    from src.corpus.index import load
    from src.corpus.score import (
        by_check,
        by_editor,
        by_zone,
        missed_signatures,
        score_paper,
        totals,
    )
    from src.corpus.zones import STRICTNESS

    try:
        data = load(_study_workspace(folder))
    except FileNotFoundError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)

    codes = {c.strip() for c in only.split(",") if c.strip()}
    papers = [p for p in data.usable if not codes or p.code in codes]
    if not papers:
        console.print("[yellow]No usable pairs to score.[/yellow]")
        raise typer.Exit(1)

    console.print(f"[dim]Screening {len(papers)} paper(s)…[/dim]")
    diffs = [diff_paper(p) for p in papers]
    scores = [score_paper(p, d) for p, d in zip(papers, diffs)]

    shape = Table(title="Overall")
    shape.add_column("Measure"); shape.add_column("Value", justify="right")
    for label, value in totals(scores).items():
        shape.add_row(label, str(value))
    console.print(shape)

    zones = Table(title="By zone — editors are not equally strict everywhere")
    zones.add_column("Zone"); zones.add_column("Strictness")
    zones.add_column("Proposed", justify="right")
    zones.add_column("Confirmed", justify="right")
    zones.add_column("Contradicted", justify="right")
    zones.add_column("Their corrections", justify="right")
    zones.add_column("We explained", justify="right")
    for zone in by_zone(scores):
        zones.add_row(zone.zone, STRICTNESS[zone.zone], str(zone.proposals),
                      f"{zone.confirmed} ({zone.rate:.0%})",
                      str(zone.contradicted) or "", str(zone.corrections),
                      f"{zone.explained} ({zone.recall:.0%})")
    console.print(zones)
    if json_out is not None:
        import json as _json

        payload = {
            "papers": len(papers),
            "zones": {z.zone: {"proposals": z.proposals, "confirmed": z.confirmed,
                               "contradicted": z.contradicted, "rate": z.rate}
                      for z in by_zone(scores)},
            "checks": {c.check_id: {"proposals": c.proposals, "confirmed": c.confirmed,
                                    "contradicted": c.contradicted, "rate": c.rate}
                       for c in by_check(scores)},
        }
        json_out.write_text(_json.dumps(payload, indent=1), encoding="utf-8")
    console.print("[dim]A rate in a strict zone is evidence about the check. A "
                  "rate in running text is evidence about editorial appetite: "
                  "the editors disagree with each other there.[/dim]\n")

    editors = Table(title="By editor — how much, and where they spend it")
    editors.add_column("Editor"); editors.add_column("Papers", justify="right")
    editors.add_column("Edits/paper", justify="right")
    for label in ("front matter", "references", "figures and tables",
                  "running text"):
        editors.add_column(label.split()[0].title(), justify="right")
    for record in by_editor(papers, diffs):
        if record.papers < 3:
            continue
        editors.add_row(escape(record.editor[:24]), str(record.papers),
                        f"{record.per_paper:.0f}",
                        *(f"{record.share(z):.0%}" for z in
                          ("front matter", "references", "figures and tables",
                           "running text")))
    console.print(editors)

    checks = Table(title="Per check — against what the editors really did")
    checks.add_column("Zone")
    checks.add_column("Check"); checks.add_column("Tier")
    checks.add_column("Proposed", justify="right")
    checks.add_column("Confirmed", justify="right")
    checks.add_column("Contradicted", justify="right")
    checks.add_column("Papers", justify="right"); checks.add_column("Verdict")
    for score in by_check(scores):
        checks.add_row(score.zone, score.check_id, score.tier, str(score.proposals),
                       f"{score.confirmed} ({score.rate:.0%})",
                       str(score.contradicted) or "", str(len(score.papers)),
                       escape(score.verdict))
    console.print(checks)

    disagreements = [(c, e) for c in by_check(scores) for e in c.examples]
    if disagreements:
        table = Table(title="Where the editors did something else "
                            "(the strongest evidence against a rule)")
        table.add_column("Check"); table.add_column("What happened", max_width=88)
        for check, example in disagreements:
            table.add_row(check.check_id, escape(example))
        console.print(table)

    missed = Table(title=f"The {top} most common corrections nothing proposed")
    missed.add_column("Times", justify="right"); missed.add_column("Correction")
    for signature, count in missed_signatures(scores, top=top):
        missed.add_row(str(count), escape(signature))
    console.print(missed)

    failed = [s for s in scores if s.error]
    if failed:
        console.print(f"[yellow]{len(failed)} paper(s) could not be "
                      f"screened:[/yellow]")
        for score in failed[:8]:
            console.print(f"  {score.paper}: {escape(score.error[:100])}")


# ---------------------------------------------------------------------------
# prescreen
# ---------------------------------------------------------------------------

def _study_workspace(folder: Path) -> Path:
    """The study workspace of a downloaded conference (or *folder*, if it is one)."""
    from src.corpus import workspace as workspace_module

    try:
        conference, _ = workspace_module.resolve(folder)
        return workspace_module.ensure(conference).workspace
    except workspace_module.NotAConference as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)


@app.command()
def prescreen(
    paper_folder: Path = typer.Argument(..., help="Path to one submission folder."),
    llm: bool = typer.Option(None, "--llm/--no-llm", help="Use a local model where one is sanctioned (default: LLM_ENABLED in .env)."),
    compile_pdf: bool = typer.Option(True, "--compile/--no-compile",
                                     help="Compile the edited source as proof it builds."),
    git: bool = typer.Option(True, "--git/--no-git",
                             help="Write a git history with one commit per edit."),
    model: str = typer.Option(None, envvar="LLM_MODEL", help="Model name."),
    base_url: str = typer.Option(None, envvar="LLM_BASE_URL", help="Model base URL."),
    open_browser: bool = typer.Option(False, "--open", help="Open the report when done."),
) -> None:
    """Pre-screen a single submission folder."""
    llm = _configure_llm(llm, model, base_url)

    if not paper_folder.is_dir():
        console.print(f"[red]Not a directory:[/red] {paper_folder}")
        raise typer.Exit(1)

    console.print(f"[bold]Pre-screening[/bold] {paper_folder.name}")

    from src.workflow.prescreen import WordSubmissionError
    from src.workflow.prescreen import prescreen as run

    try:
        paper = run(paper_folder, llm=llm, compile=compile_pdf, git=git)
    except WordSubmissionError as exc:
        console.print(f"[yellow]Skipped (Word):[/yellow] {exc}")
        raise typer.Exit(0)
    except FileNotFoundError as exc:
        console.print(f"[red]Error:[/red] {exc}")
        raise typer.Exit(1)

    out_dir = paper_folder / "aiagent_prescreen"
    is_word = hasattr(paper, "total_refs") and not hasattr(paper, "source_path")

    if is_word:
        _report_word(paper, out_dir, open_browser)
        return

    errors, warnings, auto, pending = _counts(paper)
    table = Table(title=f"{paper.paper_id} — {_verdict(errors, warnings, pending)}",
                  title_justify="left")
    table.add_column("Applied automatically", style="cyan", justify="right")
    table.add_column("Awaiting decision", style="yellow", justify="right")
    table.add_column("Needs a human", style="red", justify="right")
    table.add_column("Style points", style="magenta", justify="right")
    table.add_row(str(auto), str(pending), str(errors), str(warnings))
    console.print(table)

    console.print(f"\nOutputs in [cyan]{out_dir}[/cyan]")
    console.print(f"  [bold]{paper.paper_id}_edited.tex[/bold]  the {auto} automatic change(s), already applied")
    console.print("  [bold]edits/[/bold]             one applicable patch per edit")
    if (out_dir / "history").exists():
        console.print("  [bold]history/[/bold]           git repo, one commit per edit")
    console.print("  [bold]report.md[/bold]          findings, and which checks did not run")

    if open_browser:
        _open(out_dir / "report.md")


def _report_word(paper, out_dir: Path, open_browser: bool) -> None:
    tracked = getattr(paper, "tracked_docx", None)
    revisions = getattr(paper, "revisions", 0)
    table = Table(title=f"{paper.paper_id} — Word submission", title_justify="left")
    table.add_column("References", justify="right")
    table.add_column("Tracked changes", justify="right", style="cyan")
    table.add_column("Needs a human", justify="right", style="red")
    errors = sum(1 for f in getattr(paper, "findings", []) if f.severity.value == "error")
    table.add_row(str(getattr(paper, "total_refs", 0)), str(revisions), str(errors))
    console.print(table)
    console.print(f"\nOutputs in [cyan]{out_dir}[/cyan]")
    if tracked:
        console.print(
            f"  [bold green]{tracked}[/bold green]  open in Word and use "
            "Review → Accept / Reject on each change"
        )
    console.print("  [bold]word_references.html[/bold]  the same changes as a web page")
    console.print("  [bold]report.md[/bold]             findings")
    if open_browser:
        _open(out_dir / "word_references.html")


# ---------------------------------------------------------------------------
# prescreen-all
# ---------------------------------------------------------------------------

def prescreen_targets(submissions_dir: Path, *, skip_prepared: bool = False
                      ) -> tuple[list[Path], list[tuple[Path, str]]]:
    """The papers ``prescreen-all`` should prepare, and those it must leave alone.

    Returns ``(to_prepare, held)``, where *held* pairs each paper an editor is
    working on with who that is. Uses the desk's own idea of a submission, so a
    pulled conference (``<CODE>/original``) is found as well as an ordinary
    folder of submissions.
    """
    from src.desk import claim as claim_module
    from src.desk.state import submission_folders

    to_prepare: list[Path] = []
    held: list[tuple[Path, str]] = []
    for folder in submission_folders(submissions_dir.expanduser().resolve()):
        if skip_prepared and (folder / "aiagent_prescreen" / "report.json").exists():
            continue
        claim = claim_module.current(folder)
        if claim is not None:
            held.append((folder, claim.who))
            continue
        to_prepare.append(folder)
    return to_prepare, held


@app.command("prescreen-all")
def prescreen_all(
    submissions_dir: Path = typer.Argument(..., help="Directory of submission folders."),
    llm: bool = typer.Option(None, "--llm/--no-llm", help="Use a local model where one is sanctioned (default: LLM_ENABLED in .env)."),
    compile_pdf: bool = typer.Option(True, "--compile/--no-compile"),
    git: bool = typer.Option(True, "--git/--no-git"),
    workers: int = typer.Option(1, "--workers", "-j", help="Parallel workers."),
    skip_prepared: bool = typer.Option(
        False, "--skip-prepared",
        help="Leave papers that already have a report alone (e.g. after a new pull)."),
    model: str = typer.Option(None, envvar="LLM_MODEL"),
    base_url: str = typer.Option(None, envvar="LLM_BASE_URL"),
) -> None:
    """Pre-screen every submission folder under a directory.

    Understands a conference pulled with ``indico-pull`` as well as a folder of
    submissions. Papers an editor is working on at the desk are skipped, so the
    chief can prepare new papers while the others edit.
    """
    from src.desk.state import submission_name

    folders, held = prescreen_targets(submissions_dir, skip_prepared=skip_prepared)
    for folder, who in held:
        console.print(f"⏭  [yellow]{submission_name(folder)}[/yellow]: "
                      f"{who} is editing it — left alone")
    if not folders:
        if held:
            console.print("Nothing else to prepare.")
            return
        console.print(f"[red]No submission folders under {submissions_dir}[/red]")
        raise typer.Exit(1)

    console.print(f"Found [bold]{len(folders)}[/bold] submission(s) to prepare.\n")
    llm = _configure_llm(llm, model, base_url)
    _prepare(folders, llm=llm, compile_pdf=compile_pdf, git=git, workers=workers)


def _prepare(folders: list[Path], *, llm: bool, compile_pdf: bool, git: bool = True,
             workers: int = 1) -> None:
    """Pre-screen *folders*, one line each, and a total."""
    from src.desk.state import submission_name
    from src.workflow.prescreen import WordSubmissionError
    from src.workflow.prescreen import prescreen as run

    totals = {"auto": 0, "pending": 0, "errors": 0, "papers": 0}

    def _record(paper) -> None:
        errors, _warnings, auto, pending = _counts(paper)
        totals["auto"] += auto
        totals["pending"] += pending
        totals["errors"] += errors
        totals["papers"] += 1
        _one_line(paper)

    if workers > 1:
        from concurrent.futures import ThreadPoolExecutor, as_completed

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(run, folder, llm=llm, compile=compile_pdf, git=git): folder
                for folder in folders
            }
            for future in as_completed(futures):
                folder = futures[future]
                try:
                    _record(future.result())
                except WordSubmissionError as exc:
                    console.print(f"⏭  [yellow]{submission_name(folder)}[/yellow]: {exc}")
                except Exception as exc:  # noqa: BLE001
                    console.print(f"[red]{submission_name(folder)}[/red]: {exc}")
    else:
        for folder in folders:
            try:
                _record(run(folder, llm=llm, compile=compile_pdf, git=git))
            except WordSubmissionError as exc:
                console.print(f"⏭  [yellow]{submission_name(folder)}[/yellow]: {exc}")
            except Exception as exc:  # noqa: BLE001
                console.print(f"[red]{submission_name(folder)}[/red]: {exc}")

    if totals["papers"]:
        console.print(
            f"\n[bold]{totals['papers']}[/bold] papers · "
            f"[cyan]{totals['auto']}[/cyan] changes applied automatically · "
            f"[yellow]{totals['pending']}[/yellow] decisions waiting · "
            f"[red]{totals['errors']}[/red] problems needing a human "
            f"({totals['pending'] / totals['papers']:.1f} decisions per paper)"
        )


# ---------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------

@app.command("rules")
def rules(
    query: str = typer.Option("", "--query", "-q", help="Text to search the rule pack."),
    category: str = typer.Option(None, "--category", "-c", help="Filter by category."),
    source_format: str = typer.Option(None, "--format", help="latex or word."),
    version: str = typer.Option(None, "--version", help="Rule-pack version."),
    as_json: bool = typer.Option(False, "--json", help="Print matching rules as JSON."),
) -> None:
    """Inspect the versioned JACoW editorial rules the agent applies."""
    from src.knowledge import agent_context, search_rules

    categories = [category] if category else None
    if as_json:
        import json

        console.print_json(json.dumps(search_rules(
            query, categories=categories, applies_to=source_format, version=version,
        )))
        return
    console.print(agent_context(
        query, categories=categories, applies_to=source_format, version=version,
    ))


def _open(path: Path) -> None:
    if not path.exists():
        console.print(f"[yellow]Nothing to open at {path}[/yellow]")
        return
    import webbrowser

    webbrowser.open(path.resolve().as_uri())



@app.command("finetune-data")
def finetune_data(
    corpus: Path = typer.Argument(..., help="A conference pulled with indico-pull."),
    out: Path = typer.Option(Path("data/refs"), "--out", help="Where to write the JSONL files."),
    lookups: bool = typer.Option(True, "--lookups/--offline",
                                 help="Look references up, so added DOIs and pages are supported."),
) -> None:
    """Build training data for the reference model from editors' corrections."""
    from src.finetune.dataset import build

    counts = build(corpus, out, lookups=lookups)
    console.print(counts)
    console.print(f"Wrote {out}/train.jsonl, eval.jsonl and rejected.jsonl "
                  "(the editor changes not used, with the reason).")


@app.command("finetune-eval")
def finetune_eval(
    eval_jsonl: Path = typer.Argument(..., help="eval.jsonl from finetune-data."),
    model: str = typer.Option("", "--model", help="Served model to score, e.g. jacow-refs."),
    limit: int = typer.Option(0, "--limit", help="Score only the first N examples."),
) -> None:
    """Score the reference model against the editors, next to the rule-based formatter."""
    from src.finetune.evaluate import evaluate

    if model:
        os.environ["LLM_ENABLED"] = "true"
    console.print(evaluate(eval_jsonl, model or None, limit or None))


# ---------------------------------------------------------------------------
# The front door: three modes
# ---------------------------------------------------------------------------
#
#     aiagent serve [FOLDER] [--event N]    production, the chief editor's computer:
#                                           the managing page and the editors' door
#     aiagent join ADDRESS --code CODE      production, each editor's computer
#     aiagent                               the desk this computer joined (launchers)
#     aiagent study CONFERENCE              a finished conference, to improve the tool
#     aiagent download FOLDER --event N     a conference from Indico, for study
#     aiagent tools <command> ...           maintainers

PAPERS_SETTING = "papers"

start = typer.Typer(add_completion=False, no_args_is_help=False,
                    help="The JACoW review desk.")


def _papers_folder(given: Path | None) -> Path:
    """The folder named, else the one this computer used last, else here."""
    from src.desk import me as me_module

    if given is not None:
        return given.expanduser().resolve()
    remembered = me_module.load_settings().get(PAPERS_SETTING)
    if remembered and Path(remembered).is_dir():
        return Path(remembered)
    return Path(".").resolve()


@start.callback(invoke_without_command=True)
def default(ctx: typer.Context) -> None:
    """With nothing after it: the editor's desk this computer joined.

    This is what the launchers run. A computer that has not joined a chief
    editor's desk yet is asked for the address and join code once.
    """
    if ctx.invoked_subcommand is not None:
        return
    from src.desk import me as me_module
    from src.desk import remote

    settings = _editors_own_settings(me_module.load_settings(), joining=False, folder=None)
    address = settings.get(remote.URL_SETTING)
    code = None
    if not address:
        if not sys.stdin.isatty():
            console.print(
                "This computer has not joined a chief editor's desk yet.\n"
                "  Editor:        aiagent join ADDRESS --code CODE  (as the chief's page shows them)\n"
                "  Chief editor:  aiagent serve [FOLDER] --event N\n"
                "  Study:         aiagent study CONFERENCE_FOLDER")
            raise typer.Exit(1)
        console.print("\n  This computer has not joined a chief editor's desk yet.\n"
                      "  The chief editor's page shows the address and the join code.\n")
        address = typer.prompt("  Address of the chief editor's desk").strip()
        code = typer.prompt("  Join code").strip()
        settings = _editors_own_settings(me_module.load_settings(), joining=True, folder=None)
    _run_joined(None, address, code, settings, port=8765, open_browser=True,
                llm=_configure_llm(None, None, None),
                compile_pdf=bool(settings.get("compile", True)))


@start.command()
def serve(
    folder: Path = typer.Argument(
        None, show_default=False,
        help="The conference's papers folder. Default: the one this computer used last."),
    event: int = typer.Option(
        None, "--event",
        help="The Indico event id (or choose it on the page). Needed only the first "
             "time; the folder remembers it."),
    url: str = typer.Option(None, "--url", envvar="INDICO_URL",
                            help="The Indico site. Default: indico.jacow.org."),
    share: bool = typer.Option(
        True, "--share/--no-share",
        help="Let editors' desks on the network take papers (--no-share: only your own "
             "editing desk, on this computer)."),
    pool_port: int = typer.Option(8770, "--pool-port",
                                  help="The port editors' desks connect to."),
    port: int = typer.Option(8765, "--port", help="Port to serve the page on."),
    open_browser: bool = typer.Option(True, "--open/--no-open",
                                      help="Open a browser automatically."),
    compile_pdf: bool = typer.Option(True, "--compile/--no-compile",
                                     help="Build a PDF when preparing a paper."),
    llm: bool = typer.Option(None, "--llm/--no-llm",
                             help="Use a local model where one is sanctioned "
                                  "(default: LLM_ENABLED in .env)."),
    model: str = typer.Option(None, envvar="LLM_MODEL", help="Model name."),
    base_url: str = typer.Option(None, envvar="LLM_BASE_URL", help="Model base URL."),
) -> None:
    """Production, on the chief editor's computer: the managing page.

    Lists the conference's papers in Indico, downloads and prepares them, and
    opens a door for editors' desks on the network (their join code is on the
    page). Papers are not edited on the managing page: Edit papers opens the
    chief's own editor's desk, joined to it like everyone else's.
    """
    from src.desk import me as me_module
    from src.desk import pool as pool_module
    from src.desk.chief import Event
    from src.desk.editing import EditingDesk
    from src.desk.indico_sync import IndicoSync
    from src.desk.server import serve as serve_desk

    root = _papers_folder(folder)
    root.mkdir(parents=True, exist_ok=True)
    _refuse_a_study_folder(root)
    _refuse_a_shared_folder(root, chief=True)
    llm_choice = llm
    llm = _configure_llm(llm, model, base_url)
    try:
        event_for_chief = Event.for_folder(root, url=url, event_id=event)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    sync = IndicoSync(root, event_for_chief)
    # The door is always open: the chief edits through it too, on an editor's
    # desk of their own. --no-share keeps it to this computer.
    sharing = pool_module.Pool(root, code=pool_module.join_code(), port=pool_port,
                               sync=sync, local_only=not share)
    passed_on = ["--compile" if compile_pdf else "--no-compile"]
    if llm_choice is not None:
        passed_on.append("--llm" if llm_choice else "--no-llm")
    editing = EditingDesk(
        sharing, command=[sys.executable, str(Path(__file__).resolve())],
        home=me_module.settings_dir() / me_module.EDITOR_HOME, extra_args=passed_on)
    me_module.update_settings(None, compile=compile_pdf, **{PAPERS_SETTING: str(root)})
    serve_desk(root, port=port, open_browser=open_browser, llm=llm, chief=event_for_chief,
               sharing=sharing, sync=sync, editing=editing,
               door_host="0.0.0.0" if share else "127.0.0.1")


@start.command()
def join(
    address: str = typer.Argument(
        None, show_default=False,
        help="The chief editor's desk, e.g. 192.168.1.20 (as the chief's page shows it). "
             "Default: the one this computer joined."),
    code: str = typer.Option(None, "--code", help="The join code the chief's page shows."),
    port: int = typer.Option(8765, "--port", help="Port to serve the page on."),
    open_browser: bool = typer.Option(True, "--open/--no-open",
                                      help="Open a browser automatically."),
    compile_pdf: bool = typer.Option(True, "--compile/--no-compile",
                                     help="Build a PDF when compiling a paper."),
    llm: bool = typer.Option(None, "--llm/--no-llm",
                             help="Use a local model where one is sanctioned "
                                  "(default: LLM_ENABLED in .env)."),
    model: str = typer.Option(None, envvar="LLM_MODEL", help="Model name."),
    base_url: str = typer.Option(None, envvar="LLM_BASE_URL", help="Model base URL."),
    with_chief: bool = typer.Option(
        False, "--with-chief", hidden=True,
        help="The chief's own editing desk, started by the managing page: it closes "
             "when the managing desk does."),
) -> None:
    """Production, on an editor's computer: work from the chief editor's desk.

    The desk keeps its own copies of the papers you take, sends your work back
    to the chief's desk as you go, and clears a copy once it is given back.
    After the first time, plain 'aiagent' (or the launcher) opens it again.
    """
    from src.desk import me as me_module

    settings = _editors_own_settings(me_module.load_settings(), joining=True, folder=None)
    _run_joined(None, address, code, settings, port=port, open_browser=open_browser,
                llm=_configure_llm(llm, model, base_url), compile_pdf=compile_pdf,
                with_chief=with_chief)


@start.command()
def study(
    conference: Path = typer.Argument(
        ..., help="A conference downloaded with 'aiagent download' (or its .study workspace)."),
    port: int = typer.Option(8765, "--port", help="Port to serve the page on."),
    open_browser: bool = typer.Option(True, "--open/--no-open",
                                      help="Open a browser automatically."),
    compile_pdf: bool = typer.Option(True, "--compile/--no-compile",
                                     help="Build a PDF when preparing a paper."),
    llm: bool = typer.Option(None, "--llm/--no-llm",
                             help="Use a local model where one is sanctioned "
                                  "(default: LLM_ENABLED in .env)."),
    model: str = typer.Option(None, envvar="LLM_MODEL", help="Model name."),
    base_url: str = typer.Option(None, envvar="LLM_BASE_URL", help="Model base URL."),
) -> None:
    """Study a finished conference, to improve the tool. Local only.

    Every paper as its author sent it, prepared by the tool, beside what the
    editors made of it, and the measurement over the conference. The download
    is never written: the work goes in CONFERENCE.study beside it (files cloned,
    so it takes almost no space where the disk allows it).
    """
    from src.corpus import workspace as workspace_module
    from src.desk import me as me_module
    from src.desk.server import serve as serve_desk
    from src.desk.study import Study

    try:
        found, _ = workspace_module.resolve(conference)

        def shown(done: int, total: int, paper: str) -> None:
            if done == 1 or done % 100 == 0 or done == total:
                console.print(f"[dim]  workspace {done}/{total}[/dim]")

        report = workspace_module.ensure(found, progress=shown)
    except workspace_module.NotAConference as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    console.print(f"[bold]{report.conference.name}[/bold] → {report.workspace}  "
                  f"[dim]({report.summary()})[/dim]")
    if report.moved:
        console.print(f"[dim]Moved {len(report.moved)} earlier result(s) out of the download "
                      f"into the workspace.[/dim]")
    if report.left:
        console.print(f"[yellow]{len(report.left)} earlier result(s) are in both places; the "
                      f"workspace's are used, the download's left as they are.[/yellow]")
    me_module.update_settings(compile=compile_pdf)
    serve_desk(report.workspace, port=port, open_browser=open_browser,
               llm=_configure_llm(llm, model, base_url),
               study=Study(conference=report.conference, workspace=report.workspace))


@start.command()
def download(
    destination: Path = typer.Argument(..., help="Folder to write the conference into."),
    url: str = typer.Option("https://indico.jacow.org", "--url", envvar="INDICO_URL"),
    event: int = typer.Option(..., "--event", envvar="INDICO_EVENT"),
    editable_type: str = typer.Option("paper", "--type"),
    which: str = typer.Option("first-last", "--revisions",
                              help="first-last, latest or all."),
    only: str = typer.Option("", "--only",
                             help="Comma-separated paper codes, e.g. MOX01,TUZ02."),
    refresh: bool = typer.Option(False, "--refresh",
                                 help="Ask Indico about every paper again, even those "
                                      "already downloaded."),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="Say what would be fetched and how big it is."),
) -> None:
    """Download a conference from Indico for study and training material.

    Reads only: the client refuses any request that is not a GET. Fetches each
    paper's first revision (what the author sent) and its current one (what the
    editors made of it), with a manifest carrying the editors' tags. Run again
    to resume, or to add what is new. Then: aiagent study FOLDER.
    """
    _download(destination, url=url, event=event, editable_type=editable_type, which=which,
              only=only, refresh=refresh, dry_run=dry_run)


def _refuse_a_study_folder(root: Path) -> None:
    from src.corpus import workspace as workspace_module

    if workspace_module.is_workspace(root):
        console.print(f"[red]{root} is a study workspace. Open it with: aiagent study "
                      f"{root}[/red]")
        raise typer.Exit(1)


def _editors_own_settings(settings: dict, *, joining: bool, folder: Path | None) -> dict:
    """On the chief's computer, an editor's desk is a desk of its own.

    These settings opened the chief's door once (they hold its join code), so
    they are the chief's: its desk id and Indico token. An editor's desk
    started with them would take papers as the chief. It keeps a name, desk id
    and token of its own instead, in a folder inside the chief's, and so does
    everything this process does from here on (hence the environment).
    """
    from src.desk import me as me_module
    from src.desk import pool as pool_module
    from src.desk import remote

    if not settings.get(pool_module.CODE_SETTING):
        return settings
    # A join made with the chief's own settings before this check existed.
    settings = me_module.forget_settings(remote.URL_SETTING, remote.CODE_SETTING)
    home = me_module.settings_dir() / me_module.EDITOR_HOME
    editor = me_module.load_settings(home)
    if not (joining or (folder is None and editor.get(remote.URL_SETTING))):
        return settings
    from src.indico_client import client as indico_client

    os.environ[me_module.HOME_ENV] = str(home)
    # INDICO_TOKEN and the keyring on this computer are the chief's too.
    indico_client.TYPED_TOKEN_ONLY = True
    console.print(f"[dim]These are the chief editor's settings, so this editor's desk "
                  f"keeps its own (name, desk id, Indico token) in {home}.[/dim]")
    return editor


def _refuse_a_shared_folder(root: Path, *, chief: bool) -> None:
    """A chief's desk is sharing *root*: nobody else opens it directly."""
    from src.desk import pool as pool_module

    door = pool_module.door_open(root)
    if not door:
        return
    port = door.get("port")
    if chief:
        console.print(f"[red]The chief editor's desk is already open on {root} "
                      f"(editors' door on port {port}). Use that one, or close it "
                      "first.[/red]")
    else:
        console.print(
            f"[red]{root} is the chief editor's papers folder, and the chief's desk is "
            f"sharing it right now.[/red]\n"
            "An editor never opens it directly. Join the chief's desk instead:\n"
            f"  aiagent join 127.0.0.1:{port} --code <the join code on the chief's page>")
    raise typer.Exit(1)


def _run_joined(folder: Path | None, join: str | None, code: str | None, settings: dict,
                *, port: int, open_browser: bool, llm: bool, compile_pdf: bool,
                with_chief: bool = False) -> None:
    """An editor's desk working from the chief's: copies here, the papers there."""
    from src.desk import editing
    from src.desk import me as me_module
    from src.desk import remote
    from src.desk.server import serve

    # One desk per settings folder: a second would hold the same papers.
    already = editing.open_desk(me_module.settings_dir())
    if already:
        console.print(f"This editor's desk is already open: {already}")
        if open_browser:
            import webbrowser

            webbrowser.open(already)
        return
    if with_chief:
        # Started by the chief's managing page: this computer's INDICO_TOKEN
        # and keyring are the chief's, not this desk's.
        from src.indico_client import client as indico_client

        indico_client.TYPED_TOKEN_ONLY = True

    try:
        url = remote.normalise_url(join or settings.get(remote.URL_SETTING, ""))
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(1)
    if not code and url == settings.get(remote.URL_SETTING):
        code = settings.get(remote.CODE_SETTING)
    if not code:
        console.print("[red]Give the join code the chief editor's page shows: "
                      "--code xxxx-xxxx-xxxx[/red]")
        raise typer.Exit(1)
    if folder is not None:
        console.print("[red]An editor joined to the chief's desk needs no folder: the "
                      "desk keeps the papers you take by itself. Leave the folder out.[/red]")
        raise typer.Exit(1)
    # The desk's own working folder, one per chief's desk: papers you hold,
    # and any work the chief has not received yet. Nothing else is kept.
    root = remote.working_folder(url)
    root.mkdir(parents=True, exist_ok=True)
    me_module.update_settings(compile=compile_pdf,
                              **{remote.URL_SETTING: url, remote.CODE_SETTING: code})
    joined = remote.Joined(root, remote.RemotePool(url, code))
    joined.tidy()
    reached = joined.view()
    if not reached["connected"]:
        console.print(f"[yellow]{reached['error']}[/yellow]\n"
                      "[yellow]The desk opens anyway and keeps trying.[/yellow]")
    serve(root, port=port, open_browser=open_browser, llm=llm, pool=joined,
          close_with_stdin=with_chief)


#: What the old command lines are now called.
_RENAMED = {
    "--manage": "aiagent serve [FOLDER] [--event N]",
    "--chief": "aiagent serve [FOLDER] [--event N]",
    "--join": "aiagent join ADDRESS --code CODE",
    "--alone-in": "aiagent  (the desk this computer joined), or aiagent study CONFERENCE",
}


def route(args: list[str]) -> tuple[str, list[str]]:
    """``("tools", rest)`` for a maintainer's command, ``("renamed", [new])`` for a
    command line from before the three modes, else ``("start", args)``."""
    commands = {c.name or c.callback.__name__.replace("_", "-") for c in app.registered_commands}
    if args and args[0] == "tools":
        return "tools", args[1:]
    if args and args[0] in commands:
        return "tools", args
    if args and args[0] in _RENAMED:
        return "renamed", [_RENAMED[args[0]]]
    modes = {c.name or c.callback.__name__ for c in start.registered_commands}
    if args and not args[0].startswith("-") and args[0] not in modes and Path(args[0]).exists():
        return "renamed", ["aiagent study CONFERENCE  (a finished conference), or "
                           "aiagent serve FOLDER  (the chief editor's desk)"]
    return "start", args


def main(argv: list[str] | None = None) -> None:
    """``aiagent``: the three modes, or ``aiagent tools …`` for everything else."""
    where, args = route(list(sys.argv[1:] if argv is None else argv))
    if where == "tools":
        app(args=args, prog_name="aiagent tools")
    elif where == "renamed":
        console.print("The desk has three modes now, and this command line is gone. Use:\n"
                      f"  {args[0]}\n(aiagent --help lists them.)")
        raise SystemExit(2)
    else:
        start(args=args, prog_name="aiagent")


if __name__ == "__main__":
    main()
