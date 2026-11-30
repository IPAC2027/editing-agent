"""The review desk page: ``static/index.html``, its stylesheet and its scripts.

One page, served from the local machine, with no external requests — no web
fonts, no CDN, no analytics. An editor may be working on a train or behind a
lab firewall, and a review tool that needs the internet to render is a review
tool that sometimes does not.

The files, in ``src/desk/static/``:

* ``index.html``: the markup, and the order the scripts load in;
* ``desk.css``: every style;
* ``js/*.js``: plain scripts (not modules) sharing one scope, loaded in order.
  ``core.js`` comes first (the state ``S`` and the helpers every other file
  uses: ``$``, ``el``, ``api``, ``toast``) and ``boot.js`` last (it starts the
  page). The files in between only declare functions and constants, so their
  order among themselves does not matter; a statement that runs as a file loads
  may use only what ``core.js`` declares.

They are read from disk at each request, so a change to them shows at the next
reload of the page, without restarting the desk.

Written for someone who does not program. Rules the markup and copy follow:

* Nothing visible says ``FMT-UNIT-02``. Every card leads with what changed in
  words, and why JACoW cares. The check id is available in small grey type for
  the one editor in ten who wants to cite it in a mail to the tool's author.
* Work is sorted by *who has to act*: your decisions, then what only the author
  can fix, then things noted for the record.
* Every destructive-looking action is reversible and says so. Finishing a paper
  can be undone; the author's own files are never written.
* The keyboard works, because an editor doing forty papers will not reach for
  the mouse forty times per paper.
"""

from __future__ import annotations

import re
from pathlib import Path

STATIC = Path(__file__).with_name("static")

#: What the page's files are served as; nothing else in the folder is served.
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}

#: The page runs only its own scripts: text from a paper or from Indico that
#: ever reached the page as markup could not run as a script.
CONTENT_SECURITY_POLICY = ("script-src 'self'; object-src 'none'; base-uri 'none'; "
                           "frame-ancestors 'none'")


def page() -> bytes:
    """The page itself (``/``)."""
    return (STATIC / "index.html").read_bytes()


def asset(path: str) -> tuple[bytes, str] | None:
    """A file of the page, named as under ``/static/``: (its bytes, its type), or None."""
    parts = path.split("/")
    if not path or "\\" in path or any(p in ("", ".", "..") or p.startswith(".")
                                       for p in parts):
        return None
    target = STATIC.joinpath(*parts)
    content_type = TYPES.get(target.suffix.lower())
    if content_type is None or target.is_symlink() or not target.is_file():
        return None
    try:
        target.resolve().relative_to(STATIC.resolve())
    except (ValueError, OSError):
        return None
    return target.read_bytes(), content_type


def scripts() -> list[Path]:
    """The page's script files, in the order ``index.html`` loads them."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return [STATIC.joinpath(*src.split("/"))
            for src in re.findall(r'<script src="/static/([^"]+)"></script>', html)]


__all__ = ["CONTENT_SECURITY_POLICY", "STATIC", "TYPES", "asset", "page", "scripts"]
