"""The editing version of a paper: ``Editing_Files/``, the working folder.

The author's files stay as they were sent; the editing version beside them is
the paper as it stands — corrections, decisions, references and lines changed
by hand, in any of its files — and it is what the preview is compiled from.
It is written by each desk from the review state, so it never travels.
"""

from __future__ import annotations

import http.client
import os
import threading
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from src.desk import bundle
from src.desk import finish
from src.desk import paper as paper_module
from src.desk import workfolder
from src.desk.paper import Paper
from src.desk.paper_view import view
from src.desk.server import DeskHandler, JobRunner
from src.desk.state import ManualEdit, ReviewState
from src.workflow.prescreen import prescreen

from tests.test_desk import TEX
from tests.test_pool_door import (  # noqa: F401 — fixtures
    _call,
    chief,
    editor_desk,
    pool_paper,
)

MACROS = "\\newcommand{\\gun}{RF gun}\n\\newcommand{\\linac}{linac}\n"


@pytest.fixture()
def paper_folder(tmp_path: Path) -> Path:
    folder = tmp_path / "IPAC26" / "AAA001-revision-1_author"
    source = folder / "Source_Files"
    (source / "figures").mkdir(parents=True)
    (source / "AAA001.tex").write_text(TEX.replace("\\begin{document}",
                                                   "\\input{macros}\n\\begin{document}"),
                                       encoding="utf-8")
    (source / "macros.tex").write_text(MACROS, encoding="utf-8")
    (source / "figures" / "beam.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
    (folder / "PDF").mkdir()
    (folder / "PDF" / "AAA001.pdf").write_bytes(b"%PDF-1.4 author")
    prescreen(folder, compile=False, git=False)
    return folder


def _editing(folder: Path, name: str) -> str:
    return (folder / workfolder.EDITING_DIR / name).read_text(encoding="utf-8")


def test_the_editing_version_is_the_paper_as_it_stands(paper_folder: Path):
    shown = view(paper_folder)
    editing = paper_folder / workfolder.EDITING_DIR
    # One project, as LaTeX reads it: the author's files, subfolders kept.
    assert sorted(p.relative_to(editing).as_posix() for p in editing.rglob("*") if p.is_file()) \
        == ["AAA001.tex", "figures/beam.png", "macros.tex"]
    # The corrections that stand are in it; the author's file is untouched.
    assert _editing(paper_folder, "AAA001.tex") == paper_module.compose(Paper(paper_folder))
    assert _editing(paper_folder, "AAA001.tex") != TEX
    assert "5 mhz" in (paper_folder / "Source_Files" / "AAA001.tex").read_text()

    tree = shown["tree"]
    rows = {f["path"]: f for f in tree["editing"]["files"]}
    assert rows["AAA001.tex"]["main"] and rows["AAA001.tex"]["edited"]
    assert not rows["macros.tex"]["edited"] and rows["figures/beam.png"]["kind"] == "image"
    submitted = {f["path"] for f in tree["submitted"]["files"]}
    assert {"Source_Files/AAA001.tex", "Source_Files/figures/beam.png", "PDF/AAA001.pdf"} <= submitted
    assert not any(p.startswith(("aiagent_prescreen", workfolder.EDITING_DIR)) for p in submitted)

    # A decision is in the editing version as soon as the paper is shown again.
    unit = next(d for d in shown["decisions"] if d["check_id"] == "FMT-UNIT-02")
    state = ReviewState.load(paper_folder)
    state.decide(unit["id"], "accepted")
    state.save(paper_folder)
    view(paper_folder)
    assert "5 mhz" not in _editing(paper_folder, "AAA001.tex")


def test_a_line_of_another_file_is_changed_in_the_editing_version_only(paper_folder: Path):
    view(paper_folder)
    state = ReviewState.load(paper_folder)
    state.add_manual_edit(ManualEdit(line=2, before="\\newcommand{\\linac}{linac}",
                                     after="\\newcommand{\\linac}{LINAC}", file="macros.tex"))
    state.save(paper_folder)
    main_before = _editing(paper_folder, "AAA001.tex")

    shown = view(paper_folder)
    assert _editing(paper_folder, "macros.tex").splitlines()[1] == "\\newcommand{\\linac}{LINAC}"
    assert (paper_folder / "Source_Files" / "macros.tex").read_text() == MACROS
    assert _editing(paper_folder, "AAA001.tex") == main_before      # not the main file's line
    assert {f["path"]: f for f in shown["tree"]["editing"]["files"]}["macros.tex"]["edited"]

    lines = workfolder.file_view(Paper(paper_folder), "editing", "macros.tex")["lines"]
    assert lines[1]["mine"] and lines[1]["was"] == "\\newcommand{\\linac}{linac}"
    # The author's copy reads as it was, and is never editable.
    theirs = workfolder.file_view(Paper(paper_folder), "submitted", "Source_Files/macros.tex")
    assert theirs["lines"][1]["text"] == "\\newcommand{\\linac}{linac}" and not theirs["editable"]

    # Undone: the editing version is the author's file again.
    state = ReviewState.load(paper_folder)
    state.remove_manual_edit(state.manual_edits[0].id)
    state.save(paper_folder)
    view(paper_folder)
    assert _editing(paper_folder, "macros.tex") == MACROS


def test_a_file_the_author_no_longer_has_leaves_the_editing_version(paper_folder: Path):
    view(paper_folder)
    (paper_folder / "Source_Files" / "figures" / "beam.png").unlink()
    view(paper_folder)
    assert not (paper_folder / workfolder.EDITING_DIR / "figures").exists()


def test_when_the_corrections_no_longer_fit_the_last_good_version_stays(paper_folder: Path):
    view(paper_folder)
    good = _editing(paper_folder, "AAA001.tex")
    source = paper_folder / "Source_Files" / "AAA001.tex"
    source.write_text(source.read_text().replace("Beam dynamics", "Beam optics"), "utf-8")

    # The page says so (as it always has); the editing version is not spoilt.
    with pytest.raises(paper_module.DeskError):
        view(paper_folder)
    synced = workfolder.sync(Paper(paper_folder))
    assert "Prepare this paper" in synced["error"]
    assert _editing(paper_folder, "AAA001.tex") == good
    assert "Prepare this paper" in workfolder.tree(Paper(paper_folder), synced)["editing"]["error"]


def test_only_files_of_the_paper_can_be_read(paper_folder: Path, tmp_path: Path):
    view(paper_folder)
    for side, name in (("editing", "../Source_Files/AAA001.tex"), ("editing", "/etc/hosts"),
                       ("submitted", "aiagent_prescreen/report.json"),
                       ("submitted", f"{workfolder.EDITING_DIR}/AAA001.tex"),
                       ("elsewhere", "AAA001.tex"), ("editing", "missing.tex")):
        with pytest.raises(workfolder.WorkfolderError):
            workfolder.resolve(paper_folder, side, name)
    outside = tmp_path / "secret.txt"
    outside.write_text("no")
    os.symlink(outside, paper_folder / "Source_Files" / "link.txt")
    with pytest.raises(workfolder.WorkfolderError):
        workfolder.resolve(paper_folder, "submitted", "Source_Files/link.txt")
    view(paper_folder)                                  # a link is never copied either
    assert not (paper_folder / workfolder.EDITING_DIR / "link.txt").exists()


def test_the_preview_is_compiled_from_the_editing_version(paper_folder: Path, monkeypatch):
    seen = {}

    def fake_compile(folder, tex, stem, out_dir, **kwargs):
        seen.update(kwargs)
        return None

    monkeypatch.setattr("src.latex_build.compile_tex", fake_compile)
    paper = Paper(paper_folder)
    finish.build_pdf(paper, paper_module.compose(paper), "AAA001_preview")
    assert seen["project_dir"] == paper_folder / workfolder.EDITING_DIR
    assert seen["replace_files"] == {}


# ---------------------------------------------------------------------------
# Through the desk
# ---------------------------------------------------------------------------

@pytest.fixture()
def desk(paper_folder: Path, tmp_path: Path):
    handler = partial(DeskHandler, root=paper_folder.parent, jobs=JobRunner(llm=False),
                      home=tmp_path / "home")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def _raw(port: int, path: str) -> tuple[int, dict]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request("GET", path, headers={"Host": f"127.0.0.1:{port}"})
    response = conn.getresponse()
    response.read()
    conn.close()
    return response.status, dict(response.getheaders())


def test_the_desk_edits_a_line_of_another_file(desk: int, paper_folder: Path):
    from urllib.parse import quote

    folder = str(paper_folder)
    status, shown = _call(desk, "GET", "/api/tree-file?folder=" + quote(folder)
                          + "&side=editing&path=macros.tex")
    assert status == 200 and shown["editable"] and shown["latex"]
    status, data = _call(desk, "POST", "/api/my-edit", {
        "folder": folder, "file": "macros.tex", "line": 1,
        "before": "\\newcommand{\\gun}{RF gun}", "after": "\\newcommand{\\gun}{RF~gun}"})
    assert status == 200 and data["edit"]["file"] == "macros.tex"
    assert _editing(paper_folder, "macros.tex").startswith("\\newcommand{\\gun}{RF~gun}")

    # Not a file of the editing version, or not one edited line by line here.
    for name in ("../Source_Files/macros.tex", "figures/beam.png"):
        status, data = _call(desk, "POST", "/api/my-edit", {
            "folder": folder, "file": name, "line": 1, "before": "x", "after": "y"})
        assert status == 400, name
    # The main file's name means the main file, with its own checks.
    status, data = _call(desk, "POST", "/api/my-edit", {
        "folder": folder, "file": "AAA001.tex", "line": 1, "before": "nothing like it",
        "after": "y"})
    assert status == 400 and "changed since the page was loaded" in data["error"]


def test_files_are_served_as_what_they_are_and_nothing_runs(desk: int, paper_folder: Path):
    from urllib.parse import quote

    (paper_folder / "Source_Files" / "notes.html").write_text("<script>alert(1)</script>")
    (paper_folder / "Source_Files" / "logo.svg").write_text("<svg><script/></svg>")
    view(paper_folder)
    base = "/tree-raw?folder=" + quote(str(paper_folder))
    status, headers = _raw(desk, base + "&side=editing&path=figures/beam.png")
    assert status == 200 and headers["Content-Type"] == "image/png"
    status, headers = _raw(desk, base + "&side=submitted&path=PDF/AAA001.pdf")
    assert status == 200 and headers["Content-Type"] == "application/pdf"
    status, headers = _raw(desk, base + "&side=submitted&path=Source_Files/notes.html")
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Disposition"].startswith("attachment")
    assert "sandbox" in headers["Content-Security-Policy"]
    status, headers = _raw(desk, base + "&side=submitted&path=Source_Files/logo.svg")
    assert "sandbox" in headers["Content-Security-Policy"]
    status, _ = _raw(desk, base + "&side=submitted&path=aiagent_prescreen/report.json")
    assert status == 404


# ---------------------------------------------------------------------------
# Between desks
# ---------------------------------------------------------------------------

def test_the_editing_version_never_travels_and_the_chief_writes_its_own(tmp_path, chief):
    pooled = pool_paper(chief)
    view(pooled)                                        # the chief's own editing version
    assert (pooled / workfolder.EDITING_DIR / "MOP001.tex").is_file()
    packed = bundle.read(bundle.pack(chief.root, pooled.parent), "MOP001/")
    assert not any(workfolder.EDITING_DIR in name for name in packed)

    ling = editor_desk(tmp_path, chief, "Ling Wang")
    folder = ling.take("MOP001")
    assert not (folder / workfolder.EDITING_DIR).exists()
    view(folder)                                        # written on the editor's desk
    lines = (folder / "Source_Files" / "MOP001.tex").read_text().splitlines()
    n = next(i for i, line in enumerate(lines, start=1) if line.startswith("\\author"))
    state = ReviewState.load(folder)
    state.add_manual_edit(ManualEdit(line=n, before=lines[n - 1], after="\\author{Y. Hidaka}"))
    state.save(folder)
    ling.changed(folder)
    ling.flush()
    # Only the review files went back; the chief's desk wrote the change itself.
    assert "\\author{Y. Hidaka}" in (pooled / workfolder.EDITING_DIR / "MOP001.tex").read_text()
