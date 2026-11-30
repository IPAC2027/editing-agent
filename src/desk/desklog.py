"""The desk's log: what went wrong that the page did not show.

The launcher window belongs to the instructions an editor reads, so the desk
prints nothing there while it runs. But much of the desk is written never to
stop over one failure (one unreadable file, one lookup out of reach, a
background thread's bad moment), and a failure that is only swallowed cannot
be found afterwards. So those are written here instead: ``desk.log`` beside
the desk's settings, kept small (three files of 1 MB at most).

Nothing leaves this computer, and the log holds no tokens: it records which
step failed and the error it failed with.

``AIAGENT_DEBUG=1`` also records the failures that are expected in ordinary
use (no model running, a lookup with no answer).
"""

from __future__ import annotations

import logging
import os
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FILENAME = "desk.log"
DEBUG_ENV = "AIAGENT_DEBUG"

_started: Path | None = None
_guard = threading.Lock()


def start(directory: Path) -> Path | None:
    """Write the log of everything under ``src`` to *directory*; returns the file.

    Called once when a desk starts. Returns None (and the desk runs without a
    log file) when the folder cannot be written.
    """
    global _started
    with _guard:
        if _started is not None:
            return _started
        path = Path(directory) / LOG_FILENAME
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2,
                                          encoding="utf-8", delay=True)
        except OSError:
            return None
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s [%(threadName)s] %(message)s"))
        debug = os.environ.get(DEBUG_ENV, "").strip() not in ("", "0")
        root = logging.getLogger("src")
        root.setLevel(logging.DEBUG if debug else logging.INFO)
        root.addHandler(handler)
        root.propagate = False          # the launcher window stays as it is

        def thread_failed(args) -> None:
            if args.exc_type is SystemExit:
                return
            logging.getLogger("src.desk").error(
                "a background thread stopped (%s)",
                args.thread.name if args.thread else "?",
                exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

        threading.excepthook = thread_failed
        _started = path
        return path


def stop() -> None:
    """Close the log file and put logging back as it was (the tests use this)."""
    global _started
    with _guard:
        root = logging.getLogger("src")
        for handler in list(root.handlers):
            if isinstance(handler, RotatingFileHandler):
                root.removeHandler(handler)
                handler.close()
        root.propagate = True
        root.setLevel(logging.NOTSET)
        threading.excepthook = threading.__excepthook__
        _started = None


__all__ = ["LOG_FILENAME", "start", "stop"]
