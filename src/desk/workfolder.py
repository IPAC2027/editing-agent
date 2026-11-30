"""The paper's editing version: the working folder, beside the author's.

What the author sent (``Source_Files/`` and the other folders of the
submission) stays exactly as it came. ``Editing_Files/`` is the editing
version, and the folder the work happens in: one LaTeX project holding the
author's files with every correction that stands applied, the reviewed .bib,
and the lines changed by hand in any of its text files. The preview PDF is
compiled from it, and Finish leaves it as the final version.

It is written by the desk from the author's files and the review state, each
time the paper is shown, so it is always the paper as it stands. That is also
why it never travels between desks: an editor's desk sends back only its
review files (the chief's door takes nothing else), and the chief's desk
writes its own editing version from them.

Like the build folder, it is one project: the contents of ``Source_Files/``,
``Supporting_files_for_papers/`` and ``BibTeX_file_only_for_LaTeX_papers/``
side by side, as LaTeX will read them.
"""

from __future__ import annotations

import os
from pathlib import Path

from src.desk import files

EDITING_DIR = "Editing_Files"
OUT_DIR = "aiagent_prescreen"

#: The submission's folders that make up the LaTeX project, in the order the
#: build copies them (a later one wins a name both have).
PROJECT_DIRS = ("Source_Files", "Supporting_files_for_papers",
                "BibTeX_file_only_for_LaTeX_papers")

TEXT_SUFFIXES = frozenset({
    ".tex", ".bib", ".sty", ".cls", ".bbx", ".cbx", ".bst", ".bbl", ".cfg", ".def",
    ".clo", ".ltx", ".txt", ".md", ".csv", ".dat", ".tikz", ".pgf", ".latexmkrc",
})
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp"})
#: What the source pane colours as LaTeX.
LATEX_SUFFIXES = frozenset({".tex", ".bib", ".sty", ".cls", ".bbx", ".cbx", ".bbl",
                            ".ltx", ".tikz", ".pgf", ".clo", ".def", ".cfg"})

#: More than any conference paper has; a folder past this is listed in part.
MAX_FILES = 2000
#: A text file larger than this is not shown in the source pane.
MAX_TEXT = 3 * 1024 * 1024


class WorkfolderError(ValueError):
    """A file that is not part of this paper, or not one that can be edited."""


def kind_of(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix in TEXT_SUFFIXES:
        return "text"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix == ".pdf":
        return "pdf"
    return "other"


def _listed(path: Path) -> bool:
    name = path.name
    return not (name.startswith(".") or name.endswith(".part") or path.is_symlink())


def _walk(root: Path):
    """Files under *root* (no links followed), sorted, at most MAX_FILES."""
    count = 0
    if not root.is_dir() or root.is_symlink():
        return
    for here, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if _listed(Path(here) / d))
        for name in sorted(names):
            path = Path(here) / name
            if path.is_file() and _listed(path):
                yield path
                count += 1
                if count >= MAX_FILES:
                    return


# ---------------------------------------------------------------------------
# The project: which author file each file of the editing version comes from
# ---------------------------------------------------------------------------

def project(folder: Path) -> dict[str, Path]:
    """``{name in the editing version: the author's file}``."""
    out: dict[str, Path] = {}
    for sub in PROJECT_DIRS:
        root = Path(folder) / sub
        for path in _walk(root):
            out[path.relative_to(root).as_posix()] = path
    return out


def project_name(folder: Path, path: Path | None) -> str:
    """*path* (one of the author's files) as named in the editing version."""
    if path is None:
        return ""
    for sub in PROJECT_DIRS:
        root = Path(folder) / sub
        try:
            return Path(path).relative_to(root).as_posix()
        except ValueError:
            continue
    return Path(path).name


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _hand_edits(paper, name: str) -> list:
    """The lines changed by hand in file *name* (the main .tex's are applied by compose)."""
    return [edit for edit in paper.state.manual_edits if edit.file == name]


def edited_texts(paper) -> dict[str, str]:
    """The text of every file the desk writes rather than copies.

    The main .tex (compose: corrections, decisions, references, hand edits),
    the reviewed .bib, and any other text file with lines changed by hand.
    Raises ``DeskError`` when the author's file no longer matches the
    corrections (the paper needs preparing again).
    """
    from src.desk import paper as paper_module

    folder = paper.folder
    out: dict[str, str] = {}
    main = project_name(folder, paper.source_path)
    if main and paper.source:
        out[main] = paper_module.compose(paper)
    if paper.bib_path is not None:
        bib = paper_module.compose_bib(paper)
        if bib:
            out[project_name(folder, paper.bib_path)] = bib
    names = project(folder)
    for edit in paper.state.manual_edits:
        name = edit.file
        if not name or name == main or name not in names:
            continue
        if name not in out:
            out[name] = _read(names[name])
        out[name] = paper_module._apply_manual(out[name], edit)
    return out


def sync(paper) -> dict:
    """Bring ``Editing_Files/`` up to date; say what is edited and any trouble.

    Unchanged files are copied when missing or when the author's differs; the
    edited ones are written when their text changed; files the project no
    longer has are removed. Each file is replaced whole, never half-written.
    """
    from src.desk.paper import DeskError

    folder = Path(paper.folder)
    target = folder / EDITING_DIR
    result = {"path": str(target), "error": "", "edited": []}
    if paper.kind != "latex" or not paper.source:
        return result
    names = project(folder)
    try:
        texts = edited_texts(paper)
    except DeskError as exc:
        # The corrections no longer fit the author's file: the last good
        # editing version stays as it is (only missing files are filled in).
        texts, result["error"] = {}, str(exc)

    for name, source in names.items():
        dest = target.joinpath(*name.split("/"))
        if name in texts:
            data = texts[name].encode("utf-8")
            if _read(source).encode("utf-8") != data:
                result["edited"].append(name)
            if not dest.is_file() or dest.read_bytes() != data:
                files.write_bytes(dest, data)
            continue
        if result["error"] and dest.is_file():
            continue
        try:
            theirs, ours = source.stat(), dest.stat() if dest.is_file() else None
        except OSError:
            continue
        if ours is None or ours.st_size != theirs.st_size:
            stale = True
        elif kind_of(name) == "text":
            # A text file may have been one the desk wrote (a line since put
            # back can leave it the same size): compared by what it says.
            stale = dest.read_bytes() != source.read_bytes()
        else:
            stale = int(ours.st_mtime) != int(theirs.st_mtime)
        if stale:
            files.write_bytes(dest, source.read_bytes())
            os.utime(dest, (theirs.st_atime, theirs.st_mtime))

    if target.is_dir() and not result["error"]:
        for path in sorted(target.rglob("*"), reverse=True):
            rel = path.relative_to(target).as_posix()
            if path.is_symlink() or (path.is_file() and rel not in names):
                path.unlink()
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    return result


# ---------------------------------------------------------------------------
# What the paper tab shows
# ---------------------------------------------------------------------------

def _entry(path: Path, name: str, **extra) -> dict:
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    return {"path": name, "kind": kind_of(name), "size": size, **extra}


def tree(paper, synced: dict | None = None) -> dict:
    """The two folders of the file tree: the editing version and the submission."""
    folder = Path(paper.folder)
    synced = synced or {}
    edited = set(synced.get("edited", []))
    main = project_name(folder, paper.source_path)
    names = project(folder)
    written = folder / EDITING_DIR
    editing = []
    for name, path in sorted(names.items()):
        ours = written.joinpath(*name.split("/"))
        editing.append(_entry(ours if ours.is_file() else path, name,
                              edited=name in edited, main=name == main))

    submitted = []
    main_path = paper.source_path.resolve() if paper.source_path else None
    for child in sorted(folder.iterdir()) if folder.is_dir() else []:
        if child.name in (OUT_DIR, EDITING_DIR) or not _listed(child):
            continue
        for path in ([child] if child.is_file() else _walk(child)):
            rel = path.relative_to(folder).as_posix()
            submitted.append(_entry(path, rel, main=main_path is not None
                                    and path.resolve() == main_path))
            if len(submitted) >= MAX_FILES:
                break
    return {
        "editing": {"root": EDITING_DIR, "path": synced.get("path", str(folder / EDITING_DIR)),
                    "error": synced.get("error", ""), "files": editing, "main": main},
        "submitted": {"root": folder.name, "path": str(folder), "files": submitted},
    }


def resolve(folder: Path, side: str, name: str) -> Path:
    """The file *name* on *side* (``editing`` or ``submitted``), or WorkfolderError."""
    folder = Path(folder)
    if not name or "\\" in name or name.startswith("/"):
        raise WorkfolderError("no file was named")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise WorkfolderError("that file is not part of this paper")
    if side == "editing":
        root = folder / EDITING_DIR
    elif side == "submitted":
        root = folder
        if parts[0] in (OUT_DIR, EDITING_DIR):
            raise WorkfolderError("that file is not part of the submission")
    else:
        raise WorkfolderError("no such folder")
    target = root.joinpath(*parts)
    try:
        inside = target.resolve().relative_to(root.resolve())
    except (ValueError, OSError) as exc:
        raise WorkfolderError("that file is not part of this paper") from exc
    if not inside.parts or target.is_symlink() or not target.is_file():
        raise WorkfolderError("that file does not exist")
    return target


def text_of(paper, name: str) -> str:
    """File *name* of the editing version, as it stands (whether or not written yet)."""
    names = project(paper.folder)
    if name not in names:
        raise WorkfolderError("that file is not part of the editing version")
    texts = edited_texts(paper)
    return texts[name] if name in texts else _read(names[name])


def editable(paper, name: str) -> bool:
    """A text file of the editing version that is changed line by line here.

    The main .tex is edited in the paper's own view, with its suggestions.
    """
    return (name in project(paper.folder) and kind_of(name) == "text"
            and name != project_name(paper.folder, paper.source_path))


def file_view(paper, side: str, name: str) -> dict:
    """One file of the tree, for the source pane."""
    path = resolve(paper.folder, side, name)
    kind = kind_of(name)
    view = {"side": side, "path": name, "kind": kind, "size": path.stat().st_size,
            "latex": Path(name).suffix.lower() in LATEX_SUFFIXES,
            "editable": side == "editing" and editable(paper, name)}
    if kind != "text":
        return view
    if view["size"] > MAX_TEXT:
        view.update(kind="other", note="This file is too large to show here.")
        return view
    if side == "submitted":
        text = _read(path)
        view["lines"] = [{"n": n, "text": t} for n, t in enumerate(text.splitlines(), start=1)]
        return view

    from src.desk import paper as paper_module

    try:
        text = text_of(paper, name)
    except paper_module.DeskError:
        text = _read(path)
    # Mark the lines changed by hand, located as compose locates them.
    base = text
    marks: dict[int, dict] = {}
    if view["editable"]:
        base = _read(project(paper.folder)[name])
        if paper.bib_path is not None and name == project_name(paper.folder, paper.bib_path):
            base = paper_module.compose_bib(paper) or base
        lines = base.splitlines()
        for edit in _hand_edits(paper, name):
            index = edit.line - 1
            if not (0 <= index < len(lines) and lines[index] == edit.before):
                index = next((i for i, t in enumerate(lines) if t == edit.before), -1)
            if index < 0:
                continue
            lines[index] = edit.after
            marks[index] = {"mine": edit.id, "was": edit.before}
        text = "\n".join(lines)
    view["lines"] = [{"n": n, "text": t, **marks.get(n - 1, {})}
                     for n, t in enumerate(text.splitlines(), start=1)]
    return view
