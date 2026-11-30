"""One change to a paper at a time.

The desk answers every request on a thread of its own, and almost every
request does the same three things: read the paper's review state, change it,
write it back. Two of them at once on the same paper (a suggestion accepted
while a note is saved, a second browser tab) would each read the same state,
and the one that writes last would silently undo the other.

So each paper has a lock, held for the whole of a request that names it and by
the background work that writes its files (the preview build bringing the
editing version up to date, a re-preparation carrying decisions over, the
chief's desk rewriting the editing version after an editor's send).

The lock is re-entrant, so code that already holds it can call code that takes
it again. It is local to this desk: between desks, a paper is kept to one
editor by its claim (:mod:`src.desk.claim`).

Order, where both are held: the paper's lock first, then any lock of the pool
(``Joined.lock``, ``Pool.lock``). Nothing takes a paper's lock while holding
one of those.
"""

from __future__ import annotations

import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

_guard = threading.Lock()
_papers: dict[str, threading.RLock] = {}


def _key(folder: Path | str) -> str:
    try:
        return str(Path(folder).expanduser().resolve())
    except (OSError, RuntimeError):
        return str(folder)


def paper(folder: Path | str) -> threading.RLock:
    """The lock of the paper in *folder* (the same one for every way of naming it)."""
    key = _key(folder)
    with _guard:
        lock = _papers.get(key)
        if lock is None:
            lock = _papers[key] = threading.RLock()
        return lock


class DeskServer(ThreadingHTTPServer):
    """The desk's web server (the page's, and the chief's door for editors).

    Python's default lets five connections wait and resets the sixth. A page
    asks for several things at once, and a room of editors' desks reach the
    chief's door together, so more are allowed to wait their turn.
    """

    request_queue_size = 64
    daemon_threads = True


__all__ = ["DeskServer", "paper"]
