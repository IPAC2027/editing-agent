"""Study mode (Dec 2026): a finished conference, opened to improve the tool.

The download is evidence and is never written: the work goes in
``<conference>.study`` beside it, with the conference's own layout, files
cloned. Work an earlier version left inside the download is moved there.
"""
from __future__ import annotations

import http.client
import json
import os
import threading
import time
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import pytest

from src.corpus import workspace as ws

ORIGINAL = r"""\documentclass{jacow}
\begin{document}
\title{A TITLE}
\author{A. Alpha}
\maketitle
\section{INTRODUCTION}
The layout is shown in Figure~\ref{fig:a} and the beam is stable here.
The the energy is high.
\begin{figure}[htb]
\centering
\includegraphics[width=\columnwidth]{f1}
\caption{The layout}
\label{fig:a}
\end{figure}
\end{document}
"""
# The editors made the Fig. change, left the doubled word, and fixed something else.
CURRENT = (ORIGINAL.replace("Figure~\\ref", "Fig.~\\ref")
           .replace("the beam is stable here", "the beam is very stable here"))


def _conference(root: Path) -> Path:
    conference = root / "NAPAC2025"
    paper = conference / "MOP001"
    for revision, text in (("original", ORIGINAL), ("current", CURRENT)):
        (paper / revision / "Source_Files").mkdir(parents=True)
        (paper / revision / "Source_Files" / "MOP001.tex").write_text(text, encoding="utf-8")
    (paper / "current" / "Source_Files" / "MOP001.pdf").write_bytes(b"%PDF-1.4 the editors'\n")
    (paper / "manifest.json").write_text(json.dumps(
        {"code": "MOP001", "contribution_id": 5, "title": "A title", "persons": ["A. Alpha"],
         "editor": "B. Editor", "tags": [{"code": "TC09", "title": "Fig."}]}), encoding="utf-8")
    (conference / "index.json").write_text(json.dumps(
        {"event_id": 1, "base_url": "https://indico.example.org", "papers": [
            {"code": "MOP001", "contribution_id": 5, "title": "A title", "editor": "B. Editor",
             "tags": [{"code": "TC09"}, {"code": "QA01"}]}]}), encoding="utf-8")
    return conference


def _snapshot(root: Path) -> dict:
    out = {}
    for directory, _subdirs, files in os.walk(root):
        for name in files:
            path = Path(directory) / name
            out[str(path.relative_to(root))] = path.read_bytes()
    return out


# ---------------------------------------------------------------------------
# The workspace
# ---------------------------------------------------------------------------

def test_the_workspace_mirrors_the_conference_and_never_writes_to_it(tmp_path):
    conference = _conference(tmp_path)
    before = _snapshot(conference)
    report = ws.ensure(conference)
    assert report.workspace == tmp_path.resolve() / "NAPAC2025.study"
    assert _snapshot(conference) == before
    work = report.workspace
    for name in ("index.json", "MOP001/manifest.json",
                 "MOP001/original/Source_Files/MOP001.tex",
                 "MOP001/current/Source_Files/MOP001.tex"):
        assert (work / name).read_bytes() == (conference / name).read_bytes()
    assert ws.conference_of(work) == conference.resolve()
    # The copy is the workspace's own: changing it does not reach the download,
    # and a second run does not put it back.
    (work / "MOP001/original/Source_Files/MOP001.tex").write_text("changed")
    assert (conference / "MOP001/original/Source_Files/MOP001.tex").read_text() == ORIGINAL
    assert ws.ensure(conference).files == 0
    assert (work / "MOP001/original/Source_Files/MOP001.tex").read_text() == "changed"
    # A newer download is brought in.
    newer = conference / "MOP001/current/Source_Files/MOP001.tex"
    newer.write_text(CURRENT + "% later\n")
    os.utime(newer, (time.time() + 10, time.time() + 10))
    assert ws.ensure(conference).files == 1
    assert (work / "MOP001/current/Source_Files/MOP001.tex").read_text().endswith("% later\n")


def test_work_an_earlier_version_left_in_the_download_is_moved_out(tmp_path):
    from src.desk.state import ReviewState
    from src.workflow.prescreen import prescreen

    conference = _conference(tmp_path)
    folder = conference / "MOP001" / "original"
    prescreen(folder, compile=False, git=False)           # as the old desk did
    state = ReviewState.load(folder)
    state.decide("E001", "accepted")
    state.save(folder)
    (conference / "_diffs").mkdir()
    (conference / "_diffs" / "MOP001.json").write_text("{}")
    (conference / ".aiagent_desk.json").write_text("{}")

    report = ws.ensure(conference)
    assert sorted(report.moved) == [".aiagent_desk.json", "MOP001/original/aiagent_prescreen",
                                    "_diffs"]
    assert not (folder / "aiagent_prescreen").exists()
    assert not (conference / "_diffs").exists() and not (conference / ".aiagent_desk.json").exists()
    moved = report.workspace / "MOP001" / "original"
    assert (moved / "aiagent_prescreen" / "report.json").is_file()
    assert ReviewState.load(moved).decision_for("E001") == "accepted"
    assert (report.workspace / "_diffs" / "MOP001.json").is_file()


def test_work_in_both_places_is_left_where_it_is(tmp_path):
    conference = _conference(tmp_path)
    ws.ensure(conference)
    (conference / "MOP001/original/aiagent_prescreen").mkdir()
    (conference / "MOP001/original/aiagent_prescreen/report.json").write_text("{}")
    (tmp_path / "NAPAC2025.study/MOP001/original/aiagent_prescreen").mkdir()
    report = ws.ensure(conference)
    assert report.left == ["MOP001/original/aiagent_prescreen"] and not report.moved
    assert (conference / "MOP001/original/aiagent_prescreen/report.json").is_file()


def test_only_a_downloaded_conference_gets_a_workspace(tmp_path):
    with pytest.raises(ws.NotAConference, match="aiagent download"):
        ws.ensure(tmp_path)
    report = ws.ensure(_conference(tmp_path))
    with pytest.raises(ws.NotAConference, match="study workspace"):
        ws.ensure(report.workspace)
    assert ws.resolve(report.workspace) == (tmp_path.resolve() / "NAPAC2025", report.workspace)


def test_the_measuring_commands_work_in_the_workspace(tmp_path, monkeypatch):
    import main

    monkeypatch.setenv("AIAGENT_OFFLINE", "1")
    conference = _conference(tmp_path)
    before = _snapshot(conference)
    for command in ("corpus-diff", "corpus-score"):
        try:
            main.main(["tools", command, str(conference)])
        except SystemExit as exc:
            assert not exc.code
    assert (tmp_path / "NAPAC2025.study" / "_diffs" / "MOP001.json").is_file()
    assert (tmp_path / "NAPAC2025.study/MOP001/original/aiagent_prescreen/report.json").is_file()
    assert _snapshot(conference) == before


# ---------------------------------------------------------------------------
# What the editors did, beside the tool
# ---------------------------------------------------------------------------

@pytest.fixture()
def studied(tmp_path: Path, monkeypatch):
    from src.desk.study import open_study
    from src.workflow.prescreen import prescreen

    monkeypatch.setenv("AIAGENT_OFFLINE", "1")
    study, _report = open_study(_conference(tmp_path))
    folder = study.workspace / "MOP001" / "original"
    prescreen(folder, compile=False, git=False)
    return study, folder


def test_each_suggestion_is_marked_with_what_the_editors_did(studied):
    from src.desk.study import compare

    _study, folder = studied
    result = compare(folder)
    assert result["available"] and result["editor"] == "B. Editor"
    verdicts = {s["check_id"]: s["verdict"] for s in result["suggestions"]}
    assert verdicts["BODY-FIG-01"] == "confirmed"
    assert verdicts["BODY-TYPO-01"] == "unconfirmed"
    assert any("very" in m["after"] for m in result["missed"])
    assert result["editors_tags"] == ["TC09"]                 # QA01 is not evidence
    assert "TC09" in result["tool_tags"]
    assert result["editors_pdf"] == "MOP001.pdf"


def test_the_conference_is_measured_from_the_prepared_papers(studied):
    from src.desk.study import last_score, measure

    study, _folder = studied
    result = measure(study.workspace)
    assert result["prepared"] == 1 and result["pairs"] == 1
    checks = {c["check_id"]: c for c in result["checks"]}
    assert checks["BODY-FIG-01"]["confirmed"] == 1
    assert last_score(study.workspace)["measured_at"] == result["measured_at"]


@pytest.fixture()
def study_desk(studied, tmp_path):
    from src.desk.server import DeskHandler, JobRunner

    study, _folder = studied
    handler = partial(DeskHandler, root=study.workspace, jobs=JobRunner(llm=False),
                      home=tmp_path / "home", study=study)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1], studied
    httpd.shutdown()
    httpd.server_close()


def _call(port: int, method: str, path: str, body: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    conn.request(method, path, body=json.dumps(body) if body is not None else None, headers={
        "Host": f"127.0.0.1:{port}", "Content-Type": "application/json",
        "Origin": f"http://127.0.0.1:{port}"})
    response = conn.getresponse()
    raw = response.read()
    conn.close()
    try:
        return response.status, json.loads(raw or b"{}")
    except ValueError:
        return response.status, raw


def test_the_study_desk(study_desk):
    port, (study, folder) = study_desk
    _, setup = _call(port, "GET", "/api/setup")
    assert setup["study"]["conference"] == "NAPAC2025"
    _, worklist = _call(port, "GET", "/api/worklist")
    row = worklist["papers"][0]
    assert row["name"] == "MOP001" and row["editors_tags"] == ["TC09"]
    assert row["edited_by"] == "B. Editor" and row["comparable"] and row["claim"] is None

    _, paper = _call(port, "GET", "/api/paper?folder=" + quote(str(folder)))
    choices = [c["name"] for c in paper["pdf"]["choices"]]
    assert "@editors/MOP001.pdf" in choices
    status, pdf = _call(port, "GET", "/file?folder=" + quote(str(folder))
                        + "&name=" + quote("@editors/MOP001.pdf"))
    assert status == 200 and pdf.startswith(b"%PDF")
    status, _ = _call(port, "GET", "/file?folder=" + quote(str(folder))
                      + "&name=" + quote("@editors/../../manifest.json"))
    assert status == 400

    _, compared = _call(port, "GET", "/api/study/compare?folder=" + quote(str(folder)))
    assert compared["counts"]["confirmed"] >= 1

    # A decision claims nothing: nobody else edits a finished conference.
    edit = next(d for d in paper["decisions"] if d["check_id"] == "BODY-TYPO-01")
    status, _ = _call(port, "POST", "/api/decide",
                      {"folder": str(folder), "id": edit["id"], "decision": "accepted"})
    assert status == 200
    assert not (folder / "aiagent_prescreen" / "claim.json").exists()


@pytest.mark.parametrize("route", ["/api/indico-refresh", "/api/indico-account", "/api/claim",
                                   "/api/pool/take", "/api/chief/download", "/api/qa"])
def test_a_study_desk_talks_to_no_indico_and_no_other_desk(study_desk, route):
    port, (_study, folder) = study_desk
    status, data = _call(port, "POST", route, {"folder": str(folder)})
    assert status == 403 and "finished conference" in data["error"]


def test_measuring_runs_in_the_background(study_desk):
    port, (study, _folder) = study_desk
    status, data = _call(port, "POST", "/api/study/measure", {})
    assert status == 200
    job_id = data["job"]["id"]
    for _ in range(200):
        _, job = _call(port, "GET", "/api/job?id=" + job_id)
        if job.get("finished"):
            break
        time.sleep(0.05)
    assert job["finished"] and not job["errors"]
    _, score = _call(port, "GET", "/api/study/score")
    assert score["score"]["prepared"] == 1
