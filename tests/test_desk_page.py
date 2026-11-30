"""The desk's page and its files (``src/desk/static``, see ``src.desk.ui``).

The page is plain HTML, one stylesheet and plain scripts that share one scope
and load in order. What is served is only those files, as what they are; the
page runs only its own scripts; and the rule that keeps the load order safe —
only ``core.js`` and ``boot.js`` do anything as they load, the files between
them only declare things or hang a handler on an element — is checked here.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
from functools import partial
from pathlib import Path

import pytest

from src.desk import locks, ui
from src.desk.server import DeskHandler, JobRunner

from tests.test_workfolder import _raw


@pytest.fixture()
def desk(tmp_path: Path):
    root = tmp_path / "papers"
    root.mkdir()
    handler = partial(DeskHandler, root=root, jobs=JobRunner(llm=False), home=tmp_path / "home")
    httpd = locks.DeskServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def test_every_file_the_page_names_exists_and_nothing_else_is_named():
    html = ui.page().decode("utf-8")
    named = re.findall(r'(?:src|href)="/static/([^"]+)"', html)
    assert "desk.css" in named and named.count("js/core.js") == 1
    for name in named:
        assert ui.asset(name) is not None, name
    scripts = [path.name for path in ui.scripts()]
    assert scripts[0] == "core.js" and scripts[-1] == "boot.js"
    on_disk = {path.name for path in (ui.STATIC / "js").glob("*.js")}
    assert set(scripts) == on_disk                  # none left out, none loaded twice
    assert "<script>" not in html and "<style>" not in html


def test_the_page_and_its_files_are_served_as_what_they_are(desk: int):
    status, headers = _raw(desk, "/")
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    status, headers = _raw(desk, "/static/js/core.js")
    assert status == 200 and headers["Content-Type"].startswith("text/javascript")
    status, headers = _raw(desk, "/static/desk.css")
    assert status == 200 and headers["Content-Type"].startswith("text/css")


@pytest.mark.parametrize("path", [
    "/static/../ui.py", "/static/js/../../server.py", "/static/%2e%2e/ui.py",
    "/static/", "/static/js/", "/static/missing.js", "/static/.hidden.js",
])
def test_nothing_else_is_served_from_the_page_folder(desk: int, path: str):
    assert _raw(desk, path)[0] == 404


def test_a_link_in_the_page_folder_is_not_followed(tmp_path: Path, monkeypatch):
    static = tmp_path / "static"
    (static / "js").mkdir(parents=True)
    secret = tmp_path / "secret.js"
    secret.write_text("secret", encoding="utf-8")
    (static / "js" / "link.js").symlink_to(secret)
    monkeypatch.setattr(ui, "STATIC", static)
    assert ui.asset("js/link.js") is None


#: What a file between core.js and boot.js may do as it loads: declare a
#: function or a constant, or hang a handler on an element or the window.
_DECLARATION = re.compile(r"^(?:async function |function |const |let |\"use strict\";)")
_HANDLER = re.compile(r"^(?:\$\(\"#[\w-]+\"\)\.(?:onclick =|addEventListener\()"
                      r"|window\.addEventListener\(|document\.addEventListener\()")


def test_only_the_first_and_last_scripts_do_anything_as_they_load():
    for path in ui.scripts()[1:-1]:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line or line[0] in " \t}])/*" or line.startswith("//"):
                continue                            # inside a block, or a comment
            assert _DECLARATION.match(line) or _HANDLER.match(line), (
                f"{path.name}:{number} runs as the file loads: {line[:80]}")


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_each_script_is_valid_on_its_own():
    for path in ui.scripts():
        run = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True,
                             timeout=30)
        assert run.returncode == 0, f"{path.name}: {run.stderr[:300]}"
