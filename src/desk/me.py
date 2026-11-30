"""Who is at this desk: settings kept on the editor's own computer.

The editor's name used to live in the paper folder (``.aiagent_desk.json``).
That is right for one editor on one computer and wrong as soon as the folder is
shared: every desk on the share read the same file, so the last name typed
became "you" for everybody — the wrong papers showed as "Yours", and letters
went out signed by a colleague.

So the name, and the choice of whether to build PDFs (which depends on whether
*this* computer has TeX), are kept in the editor's home folder. Each desk also
has a random id, made once and kept there, which is what a claim on a paper
records: names can be blank, mistyped or shared, and a computer's network name
changes with the network it is on.
"""

from __future__ import annotations

import logging
import getpass
import json
import os
import socket
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path

from src.desk import files

log = logging.getLogger(__name__)

#: Set this to keep the settings somewhere else (the tests do).
HOME_ENV = "AIAGENT_HOME"
SETTINGS_FILENAME = "desk.json"
#: On the chief editor's computer, an editor's desk keeps its settings in
#: this folder inside the chief's: a name, desk id and Indico token of its own.
EDITOR_HOME = "editor"


def settings_dir(home: Path | None = None) -> Path:
    if home is not None:
        return Path(home)
    configured = os.environ.get(HOME_ENV)
    return Path(configured).expanduser() if configured else Path.home() / ".aiagent"


def settings_path(home: Path | None = None) -> Path:
    return settings_dir(home) / SETTINGS_FILENAME


#: Settings are read, changed and written back: one request at a time.
_SETTINGS_LOCK = threading.RLock()


def load_settings(home: Path | None = None) -> dict:
    try:
        data = json.loads(settings_path(home).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}                       # no settings yet
    except (OSError, ValueError):
        log.warning("the desk's settings could not be read", exc_info=True)
        return {}
    return data if isinstance(data, dict) else {}


def update_settings(home: Path | None = None, **changes) -> dict:
    """Change some settings and keep the rest; returns them all."""
    with _SETTINGS_LOCK:        # two requests at once must not undo each other
        settings = load_settings(home)
        settings.update(changes)
        try:
            files.write_text(settings_path(home), json.dumps(settings, indent=2))
        except OSError:
            log.warning("the desk's settings could not be saved", exc_info=True)
        return settings


def forget_settings(*keys: str, home: Path | None = None) -> dict:
    """Drop some settings and keep the rest; returns what is left."""
    with _SETTINGS_LOCK:
        settings = load_settings(home)
        if not any(key in settings for key in keys):
            return settings
        for key in keys:
            settings.pop(key, None)
        try:
            files.write_text(settings_path(home), json.dumps(settings, indent=2))
        except OSError:
            log.warning("the desk's settings could not be saved", exc_info=True)
        return settings


def _machine() -> str:
    try:
        return socket.gethostname().split(".")[0] or "this computer"
    except OSError:
        return "this computer"


def _account() -> str:
    try:
        return getpass.getuser()
    except Exception:  # noqa: BLE001 — no login name in this environment
        log.debug("ignored", exc_info=True)
        return ""


@dataclass(frozen=True)
class Me:
    """The editor at this desk."""

    desk_id: str
    name: str = ""
    machine: str = ""
    account: str = ""

    @property
    def label(self) -> str:
        """How others see this desk: the editor's name, else who and where."""
        if self.name:
            return self.name
        if self.account:
            return f"{self.account} on {self.machine}"
        return f"the editor on {self.machine}"


#: Desk ids that could not be saved (a read-only home folder), kept for as
#: long as the desk runs so its claims stay its own.
_UNSAVED_IDS: dict[str, str] = {}
_ID_LOCK = threading.Lock()


def current(home: Path | None = None) -> Me:
    """The editor at this desk, making the desk's id the first time.

    Made under a lock: the desk's heartbeat and its first page may both ask at
    once on a new desk, and two ids would make the chief's desk see two desks.
    """
    settings = load_settings(home)
    desk_id = str(settings.get("desk_id") or "")
    if not desk_id:
        with _ID_LOCK:
            settings = load_settings(home)
            desk_id = str(settings.get("desk_id") or "")
            if not desk_id:
                key = str(settings_path(home))
                desk_id = _UNSAVED_IDS.get(key) or uuid.uuid4().hex
                settings = update_settings(home, desk_id=desk_id)
                if load_settings(home).get("desk_id") != desk_id:
                    _UNSAVED_IDS[key] = desk_id
    return Me(desk_id=desk_id, name=str(settings.get("editor") or "").strip(),
              machine=_machine(), account=_account())
