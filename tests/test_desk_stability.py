"""The desk under its own concurrency, and what it records when something fails.

Every request runs on a thread of its own, and nearly every one reads a
paper's review state, changes it and writes it back. Two at once on the same
paper must not undo each other (``src.desk.locks``). And a failure the desk is
written to survive must still be findable afterwards (``src.desk.desklog``).
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.desk import desklog, locks
from src.desk import me as me_module
from src.desk.state import ReviewState

from functools import partial

from src.desk.server import DeskHandler, JobRunner

from tests.test_pool_door import _call
from tests.test_workfolder import paper_folder  # noqa: F401 — fixture


@pytest.fixture()
def desk(paper_folder: Path, tmp_path: Path):  # noqa: F811
    handler = partial(DeskHandler, root=paper_folder.parent, jobs=JobRunner(llm=False),
                      home=tmp_path / "home")
    httpd = locks.DeskServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def test_changes_made_at_the_same_moment_are_all_kept(desk: int, paper_folder: Path):  # noqa: F811
    """Twenty notes sent at once: twenty notes saved, not whichever wrote last."""
    def add(n: int) -> int:
        status, _ = _call(desk, "POST", "/api/my-note",
                          {"folder": str(paper_folder), "text": f"note {n}"})
        return status

    with ThreadPoolExecutor(max_workers=20) as pool:
        assert set(pool.map(add, range(20))) == {200}
    saved = {note.text for note in ReviewState.load(paper_folder).editor_notes}
    assert saved == {f"note {n}" for n in range(20)}


def test_a_paper_shown_while_it_is_changed_still_answers(desk: int, paper_folder: Path):  # noqa: F811
    """Showing the paper (which writes its editing version) beside changes to it."""
    def work(n: int) -> int:
        if n % 2:
            return _call(desk, "GET", f"/api/paper?folder={paper_folder}")[0]
        return _call(desk, "POST", "/api/my-note",
                     {"folder": str(paper_folder), "text": f"note {n}"})[0]

    with ThreadPoolExecutor(max_workers=12) as pool:
        assert set(pool.map(work, range(24))) == {200}
    assert len(ReviewState.load(paper_folder).editor_notes) == 12


def test_a_paper_has_one_lock_however_it_is_named(tmp_path: Path):
    folder = tmp_path / "conf" / "MOP001"
    folder.mkdir(parents=True)
    assert locks.paper(folder) is locks.paper(str(folder))
    assert locks.paper(folder) is locks.paper(folder / ".." / "MOP001")
    assert locks.paper(folder) is not locks.paper(tmp_path / "conf" / "MOP002")
    with locks.paper(folder), locks.paper(folder):       # taken again by its holder
        pass


def test_settings_changed_at_the_same_moment_are_all_kept(tmp_path: Path):
    home = tmp_path / "home"
    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(lambda n: me_module.update_settings(home, **{f"k{n}": n}), range(16)))
    settings = me_module.load_settings(home)
    assert all(settings.get(f"k{n}") == n for n in range(16))


@pytest.fixture()
def desk_log(tmp_path: Path):
    path = desklog.start(tmp_path / "home")
    assert path is not None
    yield path
    desklog.stop()


def _logged(path: Path) -> str:
    for handler in logging.getLogger("src").handlers:
        handler.flush()
    return path.read_text(encoding="utf-8") if path.exists() else ""


def test_a_broken_state_file_is_set_aside_and_said_so(desk_log: Path, tmp_path: Path):
    folder = tmp_path / "MOP001"
    state = ReviewState.path_for(folder)
    state.parent.mkdir(parents=True)
    state.write_text('{"decisions": ', encoding="utf-8")

    assert ReviewState.load(folder).decisions == {}
    assert state.with_suffix(".json.broken").read_text(encoding="utf-8") == '{"decisions": '
    logged = _logged(desk_log)
    assert "review_state.json is broken" in logged and "ERROR" in logged


def test_no_settings_yet_is_not_a_problem_but_unreadable_ones_are(desk_log: Path,
                                                                  tmp_path: Path):
    home = tmp_path / "elsewhere"
    assert me_module.load_settings(home) == {}
    assert "settings" not in _logged(desk_log)

    home.mkdir()
    me_module.settings_path(home).write_text("{not json", encoding="utf-8")
    assert me_module.load_settings(home) == {}
    assert "settings could not be read" in _logged(desk_log)


def test_a_background_thread_that_stops_is_recorded(desk_log: Path):
    def fails() -> None:
        raise RuntimeError("the sender met something new")

    thread = threading.Thread(target=fails, name="sender")
    thread.start()
    thread.join()
    logged = _logged(desk_log)
    assert "a background thread stopped (sender)" in logged
    assert "the sender met something new" in logged


def test_a_request_that_fails_is_recorded_with_what_failed(desk: int, paper_folder: Path,  # noqa: F811
                                                           desk_log: Path, monkeypatch):
    from src.desk import paper_view

    def broken(*args, **kwargs):
        raise RuntimeError("an unexpected failure")

    monkeypatch.setattr(paper_view, "view", broken)
    status, answer = _call(desk, "GET", f"/api/paper?folder={paper_folder}")
    assert status == 500 and "something went wrong" in answer["error"]
    logged = _logged(desk_log)
    assert "GET /api/paper failed" in logged and "an unexpected failure" in logged
