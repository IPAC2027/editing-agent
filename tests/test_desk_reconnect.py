"""An editor's desk that was closed, went to sleep or lost the network.

Two sides of the same thing. The chief's page must not keep showing a paper
as plainly "being edited" by a desk that stopped answering: it says the desk
is disconnected, and since when. And the editor's desk, started again or back
on the network, picks up where it was from the copies on its own computer:
unsent work is sent, a paper the chief freed meanwhile is marked so, and the
page comes back to the paper and tab the editor was on.
"""

from __future__ import annotations

import time

from src.desk import claim as claim_module
from src.desk import pool as pool_module
from src.desk import remote
from src.desk.state import ReviewState

from tests.test_pool_door import (  # noqa: F401 — fixtures
    _call,
    _decide,
    chief,
    editor_desk,
    ling_page,
    managing_page,
    pool_paper,
)


def _quiet_for(chief: pool_module.Pool, desk_id: str, seconds: float) -> None:
    """As if the desk had not been heard from for *seconds*."""
    chief.editors[desk_id]["seen"] = time.time() - seconds
    chief.started = time.time() - 3600


# ---------------------------------------------------------------------------
# The chief's page
# ---------------------------------------------------------------------------

def test_a_desk_that_stopped_answering_is_shown_disconnected(tmp_path, chief):
    ling = editor_desk(tmp_path, chief, "Ling Wang")
    ling.take("MOP001")
    desk_id = ling.me().desk_id
    chief.started = time.time() - 3600

    holder = chief.holder(pool_paper(chief))
    assert holder["here"]["who"] == "Ling Wang" and holder["here"]["connected"] is True

    _quiet_for(chief, desk_id, pool_module.ONLINE_FOR + 30)
    holder = chief.holder(pool_paper(chief))
    assert holder["here"]["connected"] is False and holder["here"]["last_seen"]
    assert holder["can_free"]                          # the chief can still free it
    editor = next(e for e in chief.view()["editors"] if e["name"] == "Ling Wang")
    assert editor["connected"] is False and editor["papers"] == ["MOP001"]

    ling.beat()                                        # the desk is back
    assert chief.holder(pool_paper(chief))["here"]["connected"] is True


def test_the_chief_remembers_desks_across_a_restart(tmp_path, chief):
    ling = editor_desk(tmp_path, chief, "Ling Wang")
    ling.take("MOP001")
    desk_id = ling.me().desk_id

    # The chief's desk restarts: it still knows Ling's desk, heard from just now.
    again = pool_module.Pool(chief.root, code="x", port=0, addresses=["127.0.0.1"])
    assert again.editors[desk_id]["name"] == "Ling Wang"
    assert again.connection(desk_id)["connected"] is True
    # Ling's desk was closed long ago: disconnected, not "never seen".
    again.started = time.time() - 3600
    again.editors[desk_id]["seen"] = time.time() - 600
    assert again.connection(desk_id) == {"connected": False,
                                         "last_seen": again.editors[desk_id]["last_seen"]}


def test_the_heartbeat_says_which_papers_are_still_the_desks(tmp_path, chief):
    ling = editor_desk(tmp_path, chief, "Ling Wang")
    ling.take("MOP001")
    assert ling.beat()["held"] == [{"paper": "MOP001", "mode": "edit"}]


# ---------------------------------------------------------------------------
# The editor's desk
# ---------------------------------------------------------------------------

def test_a_paper_freed_while_the_desk_was_away_is_marked_and_kept(tmp_path, chief):
    ling = editor_desk(tmp_path, chief, "Ling Wang")
    folder = ling.take("MOP001")
    _decide(folder, decision="rejected")
    ling.changed(folder)                               # not sent: the desk "closes"

    chief.free("MOP001")
    lost_before = ling.status()["freed"]
    ling.beat()                                        # started again, or back online

    assert lost_before == [] and ling.status()["freed"] == ["MOP001"]
    entry = ling.copy("MOP001")
    assert entry["held"] is False and "freed it" in entry["error"]
    # The copy and the unsent change are kept, never tidied away.
    assert ReviewState.load(folder).decisions == {"E001": "rejected"}
    assert ling.tidy() == [] and folder.is_dir()


def test_work_done_offline_is_sent_when_the_chief_answers_again(tmp_path, chief):
    ling = editor_desk(tmp_path, chief, "Ling Wang")
    folder = ling.take("MOP001")
    url = ling.pool.url

    ling.pool.url = "http://127.0.0.1:9"               # the network goes
    ling.beat()
    status = ling.status()
    assert status["connected"] is False and status["down_since"]
    _decide(folder)
    ling.changed(folder)
    ling.flush()                                       # tries, fails, keeps it
    assert ling.status()["unsent"] == ["MOP001"]
    assert ReviewState.load(pool_paper(chief)).decisions == {}

    ling.pool.url = url                                # and comes back
    ling.beat()
    assert ling.status()["connected"] is True and ling.copy("MOP001")["retry_at"] == 0
    ling.flush()
    assert ling.status()["unsent"] == []
    assert ReviewState.load(pool_paper(chief)).decisions == {"E001": "accepted"}


def test_a_desk_started_again_picks_up_its_copies(tmp_path, chief):
    ling = editor_desk(tmp_path, chief, "Ling Wang")
    folder = ling.take("MOP001")
    _decide(folder)
    ling.changed(folder)                               # closed before it was sent

    # Started again on the same computer: same settings, same working folder.
    again = remote.Joined(ling.root, remote.RemotePool(ling.pool.url, ling.pool.code,
                                                      timeout=5),
                          home=ling.home, delay=0, background=False)
    assert again.tidy() == []                          # nothing of it is cleared
    again.beat()
    assert again.copy("MOP001")["held"] is True and again.status()["freed"] == []
    again.flush()
    assert ReviewState.load(pool_paper(chief)).decisions == {"E001": "accepted"}
    assert claim_module.current(pool_paper(chief)).name == "Ling Wang"


def test_the_page_knows_the_connection_and_comes_back_to_its_place(ling_page, chief):
    ling, port = ling_page
    folder = ling.take("MOP001")

    status, data = _call(port, "GET", "/api/pool/status")
    assert status == 200 and "unsent" in data and "freed" in data
    # Out of reach, the answer still reads as an answer: the page's request
    # helper takes any "error" key for a failed request, and would hide the bar.
    url = ling.pool.url
    ling.pool.url = "http://127.0.0.1:9"
    ling.beat()
    status, data = _call(port, "GET", "/api/pool/status")
    assert status == 200 and data["connected"] is False and data["reason"]
    assert "error" not in data
    ling.pool.url = url

    status, _ = _call(port, "POST", "/api/place", {"folder": str(folder), "tab": "refs"})
    assert status == 200
    status, setup = _call(port, "GET", "/api/setup")
    assert setup["place"] == {"folder": str(folder), "tab": "refs"}
    _call(port, "POST", "/api/place", {"folder": ""})
    assert _call(port, "GET", "/api/setup")[1]["place"] is None

    # A folder outside the desk's is refused.
    status, _ = _call(port, "POST", "/api/place", {"folder": "/etc", "tab": "names"})
    assert status == 400


def test_a_paper_whose_copy_is_gone_can_be_downloaded_again(tmp_path, chief):
    import shutil

    ling = editor_desk(tmp_path, chief, "Ling Wang")
    folder = ling.take("MOP001")
    shutil.rmtree(folder.parent)                       # the copy was cleared
    rows = {r["paper"]: r for r in ling.papers()}
    assert rows["MOP001"]["claim"]["mine"] and not rows["MOP001"]["here"]
    again = ling.take("MOP001")                        # still Ling's: no one else's check
    assert again.is_dir()
