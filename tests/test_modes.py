"""The command line's three modes (Dec 2026).

- production: ``aiagent serve`` on the chief editor's computer, ``aiagent join``
  on each editor's, and plain ``aiagent`` (the launchers) for the desk this
  computer joined;
- ``aiagent study CONFERENCE``: a finished conference, local only;
- ``aiagent download``: a conference from Indico, for study.

Working alone on a folder of papers is gone; its command lines say what to use.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import main
from src.desk import me as me_module


@pytest.fixture
def calls(monkeypatch):
    """Record what a run would serve, without serving."""
    seen: dict = {"serve": [], "kw": []}

    def fake(root, **kw):
        seen["serve"].append((Path(root), kw.get("chief")))
        seen["kw"].append(kw)

    monkeypatch.setattr("src.desk.server.serve", fake)
    monkeypatch.delenv("INDICO_EVENT", raising=False)
    monkeypatch.delenv("INDICO_URL", raising=False)
    monkeypatch.setattr("src.indico_client.client.TYPED_TOKEN_ONLY", False)
    return seen


def _run(*args: str) -> int:
    try:
        main.main(list(args))
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


JOIN = ("join", "127.0.0.1:9", "--code", "abcd-efgh-jkmn")   # nobody answers there


# ---------------------------------------------------------------------------
# Production: the chief's desk
# ---------------------------------------------------------------------------

def test_serve_opens_the_managing_page_on_the_event_even_with_an_empty_folder(tmp_path, calls):
    folder = tmp_path / "IPAC27TEST"                       # does not exist yet
    assert _run("serve", str(folder), "--event", "194") == 0
    root, chief = calls["serve"][0]
    assert root == folder.resolve() and folder.is_dir()
    assert (chief.url, chief.event_id) == ("https://indico.jacow.org", 194)


def test_serve_takes_the_event_from_the_folder_after_the_first_download(tmp_path, calls):
    (tmp_path / "index.json").write_text(json.dumps(
        {"event_id": 194, "base_url": "https://indico.example.org"}))
    assert _run("serve", str(tmp_path)) == 0
    chief = calls["serve"][0][1]
    assert (chief.url, chief.event_id) == ("https://indico.example.org", 194)


def test_serve_remembers_the_folder_and_lets_the_page_choose_the_event(tmp_path, calls):
    assert _run("serve", str(tmp_path)) == 0
    assert calls["serve"][0][1].event_id is None
    assert _run("serve") == 0
    assert calls["serve"][1][0] == tmp_path.resolve()


def test_serve_refuses_to_mix_two_conferences_in_one_folder(tmp_path, calls):
    (tmp_path / "index.json").write_text(json.dumps({"event_id": 97}))
    assert _run("serve", str(tmp_path), "--event", "194") == 1
    assert calls["serve"] == []


def test_an_event_in_the_environment_is_not_taken_for_a_new_folder(tmp_path, calls, monkeypatch):
    """.env may name another conference's event; a new folder must not fetch it."""
    monkeypatch.setenv("INDICO_EVENT", "97")
    assert _run("serve", str(tmp_path)) == 0
    assert calls["serve"][0][1].event_id is None


def test_the_chiefs_desk_always_opens_the_door_and_no_share_keeps_it_here(tmp_path, calls):
    assert _run("serve", str(tmp_path), "--no-share") == 0
    alone = calls["kw"][0]
    assert alone["door_host"] == "127.0.0.1" and alone["sharing"].local_only
    assert alone["sharing"].view()["addresses"] == ["http://127.0.0.1:8770"]
    # Edit papers starts an editor's desk with settings of its own, joined to the door.
    editing = alone["editing"]
    assert editing.home == me_module.settings_dir() / me_module.EDITOR_HOME
    assert "--no-compile" not in editing.extra_args
    assert _run("serve", str(tmp_path)) == 0
    assert calls["kw"][1]["door_host"] == "0.0.0.0" and not calls["kw"][1]["sharing"].local_only


def test_the_chiefs_editing_desk_is_started_with_join(tmp_path, calls, monkeypatch):
    started = []
    monkeypatch.setattr("subprocess.Popen", lambda args, **kw: started.append(args) or _Proc())
    assert _run("serve", str(tmp_path)) == 0
    editing = calls["kw"][0]["editing"]
    editing._start()
    editing.process = None                        # nothing real to close at exit
    assert started and started[0][2] == "join" and "--with-chief" in started[0]


class _Proc:
    pid = 1

    def poll(self):
        return None


def test_a_folder_the_chiefs_desk_is_sharing_is_not_opened_twice(tmp_path, calls):
    import socket

    listening = socket.socket()
    listening.bind(("127.0.0.1", 0))
    listening.listen()
    try:
        (tmp_path / ".pool_door.json").write_text(json.dumps(
            {"pid": 1, "port": listening.getsockname()[1]}))
        assert _run("serve", str(tmp_path)) == 1             # a second chief's desk
        assert calls["serve"] == []
    finally:
        listening.close()
    assert _run("serve", str(tmp_path)) == 0                # once that desk is gone


# ---------------------------------------------------------------------------
# Production: an editor's desk
# ---------------------------------------------------------------------------

def test_a_joined_editor_works_in_the_desks_own_folder(calls):
    assert _run(*JOIN) == 0
    working = me_module.settings_dir() / "working" / "127.0.0.1-9"
    assert calls["serve"][0][0] == working and working.is_dir()
    # Next time nothing needs to be given: plain 'aiagent' (the launcher) opens it.
    assert _run() == 0
    assert calls["serve"][1][0] == working
    assert _run("join") == 0                      # the remembered desk, by name
    assert calls["serve"][2][0] == working


def test_a_computer_that_joined_nothing_is_told_how_to_start(calls, capsys):
    assert _run() == 1
    out = capsys.readouterr().out
    assert "aiagent join" in out and "aiagent serve" in out and "aiagent study" in out
    assert calls["serve"] == []


def test_the_launcher_asks_for_the_address_and_code_the_first_time(calls, monkeypatch):
    monkeypatch.setattr(main.sys.stdin, "isatty", lambda: True, raising=False)
    answers = iter(["127.0.0.1:9", "abcd-efgh-jkmn"])
    monkeypatch.setattr(main.typer, "prompt", lambda *a, **k: next(answers))
    assert _run() == 0
    assert calls["serve"][0][0] == me_module.settings_dir() / "working" / "127.0.0.1-9"
    assert me_module.load_settings()["pool_url"] == "http://127.0.0.1:9"


def _the_chiefs_settings(papers: Path) -> dict:
    from src.desk import pool as pool_module

    pool_module.join_code()                      # the chief's door opened once
    me_module.update_settings(editor="EiC", papers=str(papers))
    return me_module.load_settings()


def test_an_editor_joining_on_the_chiefs_computer_is_not_the_chief(tmp_path, calls, monkeypatch):
    chief_home = me_module.settings_dir()
    _the_chiefs_settings(tmp_path)
    chief_id = me_module.current().desk_id
    chiefs = me_module.load_settings()

    assert _run(*JOIN) == 0
    editor_home = chief_home / me_module.EDITOR_HOME
    assert calls["serve"][0][0] == editor_home / "working" / "127.0.0.1-9"
    # This process is the editor's desk from here on: its own id, no name yet.
    assert me_module.settings_dir() == editor_home
    assert me_module.current().desk_id != chief_id and me_module.current().name == ""
    assert me_module.load_settings()["pool_url"] == "http://127.0.0.1:9"
    # The chief's settings are as they were: no join recorded in them.
    assert me_module.load_settings(chief_home) == chiefs
    # Nor is the chief's Indico token this desk's: only one typed into it.
    from src.indico_client import client

    monkeypatch.setenv("INDICO_TOKEN", "the-chiefs-token")
    with pytest.raises(client.IndicoAuthError, match="editor's own token"):
        client.load_token()
    client.saved_token_path().write_text("the-editors-token")
    assert client.saved_token_path().parent == editor_home
    assert client.load_token() == "the-editors-token"

    # Next time, plain 'aiagent' opens the same editor's desk; serve the chief's.
    monkeypatch.setenv(me_module.HOME_ENV, str(chief_home))
    assert _run() == 0
    assert calls["serve"][1][0] == editor_home / "working" / "127.0.0.1-9"
    monkeypatch.setenv(me_module.HOME_ENV, str(chief_home))
    assert _run("serve") == 0
    assert calls["serve"][2][0] == tmp_path.resolve() and calls["serve"][2][1] is not None
    assert me_module.current().desk_id == chief_id


def test_a_join_once_saved_with_the_chiefs_settings_is_dropped(tmp_path, calls):
    _the_chiefs_settings(tmp_path)
    me_module.update_settings(pool_url="http://10.9.0.3:8770", pool_join_code="abcd-efgh-jkmn")
    assert _run() == 1                            # not an editor's desk on the chief's id
    assert calls["serve"] == []
    assert "pool_url" not in me_module.load_settings()
    assert "pool_join_code" not in me_module.load_settings()


def test_an_editors_own_computer_keeps_its_settings_where_they_are(calls):
    home = me_module.settings_dir()
    assert _run(*JOIN) == 0
    assert me_module.settings_dir() == home
    assert me_module.load_settings()["pool_url"] == "http://127.0.0.1:9"
    from src.indico_client import client

    assert client.TYPED_TOKEN_ONLY is False


def test_a_second_desk_with_the_same_settings_sends_you_to_the_first(calls, monkeypatch):
    monkeypatch.setattr("src.desk.editing.open_desk", lambda home: "http://127.0.0.1:8766/")
    assert _run(*JOIN, "--no-open") == 0
    assert calls["serve"] == []


def test_serve_refuses_a_study_workspace(tmp_path, calls):
    workspace = tmp_path / "NAPAC2025.study"
    workspace.mkdir()
    (workspace / "study.json").write_text(json.dumps({"conference": str(tmp_path / "NAPAC2025")}))
    assert _run("serve", str(workspace)) == 1
    assert calls["serve"] == []


# ---------------------------------------------------------------------------
# Study and download
# ---------------------------------------------------------------------------

def _conference(root: Path) -> Path:
    conference = root / "NAPAC2025"
    paper = conference / "MOP001"
    for revision in ("original", "current"):
        (paper / revision / "Source_Files").mkdir(parents=True)
        (paper / revision / "Source_Files" / "MOP001.tex").write_text(
            "\\documentclass{jacow}\n\\begin{document}\n" + revision + "\n\\end{document}\n")
    (paper / "manifest.json").write_text(json.dumps({"code": "MOP001", "tags": []}))
    (conference / "index.json").write_text(json.dumps(
        {"event_id": 1, "papers": [{"code": "MOP001", "tags": []}]}))
    return conference


def test_study_opens_the_desk_on_a_workspace_beside_the_conference(tmp_path, calls):
    conference = _conference(tmp_path)
    assert _run("study", str(conference), "--no-open") == 0
    root, chief = calls["serve"][0]
    assert root == tmp_path.resolve() / "NAPAC2025.study" and chief is None
    study = calls["kw"][0]["study"]
    assert study.conference == conference.resolve() and study.workspace == root
    assert (root / "MOP001" / "original" / "Source_Files" / "MOP001.tex").is_file()
    # The workspace itself opens the same study.
    assert _run("study", str(root), "--no-open") == 0
    assert calls["kw"][1]["study"].conference == conference.resolve()


def test_study_refuses_a_folder_that_is_not_a_downloaded_conference(tmp_path, calls, capsys):
    assert _run("study", str(tmp_path)) == 1
    assert "aiagent download" in capsys.readouterr().out
    assert calls["serve"] == []


def test_download_reads_a_conference_from_indico(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(main, "_download", lambda destination, **kw: seen.append((destination, kw)))
    assert _run("download", str(tmp_path / "HIAT2025"), "--event", "82", "--dry-run") == 0
    destination, kw = seen[0]
    assert destination == tmp_path / "HIAT2025"
    assert kw["event"] == 82 and kw["dry_run"] and kw["which"] == "first-last"
    # The old name still works.
    assert _run("tools", "indico-pull", str(tmp_path / "X"), "--event", "82") == 0
    assert seen[1][1]["event"] == 82


# ---------------------------------------------------------------------------
# Old command lines, and the maintainers' commands
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("args", [
    ["--manage", "x"], ["--chief"], ["--join", "1.2.3.4", "--code", "c"],
    ["--alone-in", "submissions"],
])
def test_old_command_lines_say_what_to_use_now(args, calls, capsys):
    assert _run(*args) == 2
    assert "aiagent" in capsys.readouterr().out
    assert calls["serve"] == []


def test_working_alone_on_a_folder_is_gone(tmp_path, calls, capsys):
    assert _run(str(tmp_path)) == 2
    out = capsys.readouterr().out
    assert "aiagent study" in out and "aiagent serve" in out
    assert calls["serve"] == []


def test_maintainer_commands_answer_under_tools_and_their_old_names():
    assert main.route(["tools", "rules", "-q", "doi"]) == ("tools", ["rules", "-q", "doi"])
    assert main.route(["prescreen-all", "x"]) == ("tools", ["prescreen-all", "x"])
    assert main.route(["serve", "x"]) == ("start", ["serve", "x"])
    assert main.route([]) == ("start", [])


def test_the_commands_from_before_the_desk_are_gone():
    names = {c.name or c.callback.__name__ for c in main.app.registered_commands}
    assert not names & {"desk", "apply", "review", "report"}
    assert {"prescreen", "prescreen-all", "rules", "corpus-score", "indico-pull"} <= names
