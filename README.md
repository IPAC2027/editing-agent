# JACoW conference paper pre-screening agent

A pre-screening tool for JACoW/IPAC submissions. It applies the corrections that
are provably safe, offers the rest as individual accept/reject decisions, and
reports what it could not verify instead of guessing.

Designed around one measurable goal: **cost an editor less time than it saves
them.** Every design decision in [`docs/editor_workflow.md`](docs/editor_workflow.md)
follows from that, and the two rules worth stating up front are:

- **An edit that changes nothing cannot be created.** The `Edit` model rejects
  `before == after`, so the report, the patch, the git history and the file on
  disk can never disagree about what happened.
- **A model may classify, segment or verify. It may never author a
  bibliographic fact.** DOIs, years, volumes, page ranges and venues come from
  Crossref, DataCite or refs.jacow.org, and are verified before they are shown.

---

## For editors: the review desk

Editors do not use a terminal. **Double-click `Start Review Desk`** — the
`.command` file on macOS, the `.bat` file on Windows — and a browser opens on
your papers.

The command line has three modes:

```
# 1. Production — the chief editor's computer is the server, editors are clients
aiagent serve [papers-folder] [--event N]   # chief editor: the managing page
                                            # (Indico, download, preparing, the door)
aiagent join ADDRESS --code CODE            # editor: work from the chief's desk
aiagent                                     # the desk this computer joined

# 2. Study — a finished conference, local only, to improve the tool
aiagent study CONFERENCE

# 3. Download — a conference from Indico, for study and training material
aiagent download CONFERENCE --event N
```

The launcher opens the chief's desk this computer joined; the first time, it
asks for the address and join code the chief's page shows. An editor working
without a chief runs both `serve` and `join` on one computer, as the chief
does. On the managing page the list starts with **The conference in Indico**: every paper Indico has, its state and editor, and whether it is
already in the folder, with **Download and prepare new papers**, which fetches
what is missing, reads who holds each paper, and prepares the new ones (never
one an editor has claimed), with progress on the page. The event can be given
with `--event` or typed on the page; once papers are downloaded the folder
remembers it (`index.json`) and refuses another. The Indico token is pasted
into the page once (no environment variable needed) and never shown again. The maintainers'
commands below are under `aiagent tools …` (their old names still work).

The desk serves a page on your own computer. Nothing is uploaded, nothing is
installed, and the files the author sent are never modified. It answers only
requests addressed to `127.0.0.1` and only accepts changes made from its own
page, so another website open in the same browser cannot drive it.

| Screen | What you do there |
|---|---|
| **The list** | Every submission with its status, how many changes await you, and how many problems the author must fix. Click one to open it. For a conference pulled from Indico, also who has each paper there — you, a colleague, or nobody — as of the pull, or of **Check Indico now** (one read-only request). |
| **1. Title & authors** | For a conference pulled from Indico: the paper's title and author list against Indico's. Where they differ, the paper's title is taken as right and the author list becomes the combined list — after an email the desk drafts gives the author 48 hours to object. Edit the email, open it in your own mail program (the desk sends nothing), press **I've sent it**, and **set the paper aside** until the author replies: it stays yours but leaves your list of papers to do. Applying adds the missing authors to the reviewed files and lists the Indico changes for the editor to make. Also the title's and names' own formatting in the paper. |
| **2. References** | Each reference as written (left) beside Appendix B's layout (right), changed words marked. Green: rewritten, nothing missing. Red: something the desk cannot fix by itself (a missing part, an unknown kind, a wrong DOI). Grey: already right. Accept, keep as submitted, or edit it yourself; "accept all green". For `\bibitem` papers the right side is LaTeX; for Word, text (a tracked change); for `.bib` papers, the entry's fields for `jacow.bbx` plus how it prints, written to `…_final.bib`. Keyboard: `a` `r` `e` `j` `k`. |
| **3. The paper** | Like an online LaTeX editor: a file tree on the left with the **editing version** (`Editing_Files/`, the working folder: the paper as it stands, compiled for the PDF and left as the final version) and the files **as submitted** (read only); the source in the middle with every suggestion in place (red struck / green inserted, word by word); the review list or the PDF on the right. Other text files of the editing version are edited line by line too. Click a suggestion to decide it (accept, keep, or **Modify…** in your own words); click any other text to edit its line. **Recompile** builds the PDF of the paper as it stands. Problems, sorted by who has to act, and the automatic corrections (each with **Put back as submitted**) are in the review list. Keyboard: `a` `r` `j` `k` `n`. |
| **4. Editor's panel** | The JACoW tags (TC06, TC12, TC14, FC03, …) proposed from what was corrected, to tick, untick and copy into Indico; the letter to the author, drafted from your decisions and notes; things you found yourself; the files. |
| **Check a reference list** | Linked from the header. Paste any bibliography; each reference comes back formatted, looked up and checked by the same engine as the papers. Replaces the formatter's separate Streamlit app. |

**Prepare all again…** reads every downloaded paper again after the agent has
improved; the list says how many were prepared by an older version. Decisions
follow the suggestions they were about (matched by what the edit says, not its
number), and papers an editor is working on, and finished ones, are left alone.

**Finish this paper** writes the reviewed source, the letter and a summary of
every decision, then offers the next unfinished paper. A finished paper can be
reopened. Everything is saved as you go — there is no save button to forget.

**Several editors.** The chief editor's desk (`aiagent serve`) holds the papers.
It also opens a door for editors on the network: port 8770, with a join code
shown on the chief's page (`--no-share` keeps it to this computer). Each editor runs
`aiagent join ADDRESS --code CODE` (no folder) on their own computer once;
after that plain `aiagent`, or the launcher, opens the same desk. Their desk
never opens the chief's folder:
- **Take:** the editor takes a paper, and the claim (`aiagent_prescreen/claim.json`,
  `O_EXCL`) is made on the chief's computer.
- **Copy:** the editor's desk downloads a copy into a working folder it keeps
  itself, one per chief's desk (`~/.aiagent/working/<address>/`). Editors
  never choose a folder. Copies given back are cleared the next time the desk
  starts; a copy with changes the chief never received is kept.
- **Send back:** a few seconds after each change, the paper's
  `aiagent_prescreen/` is sent back. Only the desk holding the claim may send.
  The claim file is never overwritten, and the last five versions are kept in
  `.pool_backups/`.
- **Give back or give up:** finishing a paper sends it one last time and
  releases the claim. **Give up this paper** does the same for an unfinished
  one, with an optional reason: the chief's page shows a notice until
  dismissed, and the paper is free for the next editor (unassigned in Indico
  when the sync is on).
- **One desk per person:** while the door is open, `.pool_door.json` in the
  folder says so and any other desk started on that folder refuses. An
  editor's desk started on the chief's computer keeps its own settings in
  `~/.aiagent/editor/`, so it never has the chief's desk id.

**Edit, then QA.** A paper is edited, then QA'd by an editor
(`state.stage_of`: to edit → to QA → QA passed; a failed QA sends it back to
edit, with a note). A claim records what the paper was taken for (`edit` or
`qa`), and the chief's door refuses a take that does not fit the paper's
stage. Only taking to edit makes someone the paper's editor and assigns them
in Indico; a QA never changes Indico. Nobody QAs a paper they edited: the
chief's desk records everyone whose send changed the paper's editing
(`edited_by`, by Indico user id) and refuses them its QA. Verdicts are kept in the review state
(`qa`, with a history).

**The chief's page manages; it does not edit.** It reads Indico, downloads and
prepares papers, keeps Indico's assignments in step and lists every paper,
in Indico or in the folder, with: whether it is downloaded (and prepared),
which is newer (Indico has revisions the copy lacks, or the copy has editing
Indico has not seen), the author/title check (OK, email to send, email sent,
fixed), whether it is edited and by whom, and its QA (not yet, in QA, passed,
failed with the note), next to Indico's editor (refreshed every 10 seconds).
New revisions of papers already downloaded are flagged, not downloaded yet.
Each editor's desk sends a heartbeat every 15 seconds, so a paper held by a
desk that was closed or lost the network shows as *desk disconnected, last heard
…* on the managing page. The editor's desk works offline (changes are saved on
the editor's computer and sent when the chief's desk answers again), and started
again it picks up its copies, sends what is waiting, learns which papers are
still its own, and reopens the paper and tab the editor was on.

A paper is held by whoever took it on the desk *or* in Indico (an editor
who assigned it to themselves there): either way nobody else can take it to
edit it, whatever the Indico switch says, and Indico is read again just before
a paper is handed out. The **Taken by** column shows which. **Free** releases a
paper from whoever holds it: their desk is told on its next send, their unsent
work stays on their computer, and an unfinished paper is unassigned in Indico
when the sync is on; when it is off, the desk stops holding the paper for
Indico's editor and reminds the chief to unassign them there. Every
editing request to the managing page is refused (`MANAGING_ROUTES` in
`src/desk/server.py`). To edit, the chief clicks **Edit papers**: it starts an
editor's desk joined to the chief's own door, with its own settings
(`~/.aiagent/editor/`) and Indico account, and opens it in a new tab
(`src/desk/editing.py`). That desk closes when the managing desk does, even
if it is killed; a desk already open with those settings is reused.

**Indico.** Each desk takes its Indico token in its own page, not from an
environment variable. The token is checked with `GET /api/user/` and kept in
`~/.aiagent/indico_token` (mode 600), and is never sent back to the page.
`INDICO_TOKEN` still works as a fallback, except on an editor's desk.
- **Editors:** their token is who they are, in place of a typed name. Their
  desk sends the chief their Indico user id and name, never the token, and
  the chief's desk refuses a take from a desk without them.
- **Indico's editors only:** the chief's desk lets an account take a paper
  (to edit or to QA) only if it is one of the event's paper editors or
  editing managers in Indico (`IndicoSync.may_edit`). It works whether the
  assignment switch is on or off.
  - *Paper editors:* the chief's token reads `GET …/editing/api/paper/editors`
    (the `paper_editing` permission, given directly or through a group). The
    list is kept 10 minutes. Someone not in it is looked up again at once (at
    most every 30 s), so a newly added editor gets in without a restart.
  - *Editing managers:* Indico has no endpoint listing them. Each editor's
    desk asks about its own account with its own token: that same endpoint
    answers 200 to an editing manager (or event manager) and 403 to anyone
    else (`IndicoClient.can_manage_editing`, `account.manages_editing`). It
    re-asks every 10 minutes, and at most every 30 s before a take, and sends
    the answer as `X-Indico-Editing-Manager`. The token is only sent to the
    Indico it was connected to.
  - *If Indico can't be read:* nobody new is let in. Someone confirmed in the
    last hour still is.
  - *Shown on the pages:* the editor's page and the chief's door panel show
    who is neither.
  - *Papers already taken* are not taken back; the chief can **Free** them.
  - *Trust:* the editing-manager answer, like the editor's Indico id, is
    reported by the editor's desk; the chief's desk cannot verify it.
- **The chief's desk:** when switched on for an event (the box on the chief's
  page), it assigns an editor in Indico when they take a paper, and unassigns
  them when they give it back unfinished. It reads Indico's assignments back
  every 2 minutes. Nothing is sent while it is off. Switching it on assigns
  the papers already being edited (`Pool.assign_held`, using the Indico id
  each claim records). Until then the managing page marks those papers *not
  told: the Indico sync is off*.
- **The one write:** this is the only thing the agent writes to Indico:
  `src/indico_client/assign.py` sends `POST …/editables/assign|unassign`
  with Indico's own conflict check, so a paper reassigned in Indico meanwhile
  is left alone. Indico sends no email for either request.
  `tests/test_indico_read_only.py` keeps every other path read-only.
- **Signed identities:** Indico names a person in these requests only by the
  signed identity it hands out, `User:<id>:<signature>`. The signature is made
  with the server's secret key; a bare `User:<id>` gets a 422 "User id
  signature missing". The chief's desk takes these identities from the paper
  editors list and from each paper's editor in the paper list
  (`IndicoSync.identifier`), and keeps them out of the files sent to editors'
  desks. So Indico can assign only people it lists: an editing manager who
  is not in the paper editing team can take papers here, but is not assigned
  in Indico. The chief's page reports that, and tries again at every read of
  Indico, so adding them to the team is enough.

Each editor's name and desk id live in
`~/.aiagent/desk.json` (`AIAGENT_HOME`); an editor's desk started on the chief's
own computer keeps its own in `~/.aiagent/editor/`. Code:
`src/desk/pool.py` (chief), `src/desk/remote.py` (editor), `src/desk/bundle.py`
(the zips, read strictly).

Word submissions work the same way, except the text is edited in Word: finishing
produces a `.docx` carrying **only the corrections you accepted**, as tracked
changes, so *Review → Accept / Reject* works per change and rejecting restores
the author's words exactly.

Full walkthrough: [`docs/editor_guide.md`](docs/editor_guide.md) — written for
someone who has never opened a terminal.

---

## Study mode: improving the tool on finished conferences

```bash
uv run python main.py download ~/HIAT2025 --event 82 --dry-run   # reads Indico only
uv run python main.py download ~/HIAT2025 --event 82
uv run python main.py study ~/HIAT2025
```

A downloaded conference holds each paper twice: what the author sent
(`<CODE>/original`) and what the editors made of it (`<CODE>/current`), with
the editors' tags in `<CODE>/manifest.json`. The study desk never writes to
it. Its work goes in **`HIAT2025.study/`** beside it, which has the same
layout: the files are cloned (copy-on-write on APFS and on Linux file systems
with reflinks, so it takes almost no space; a plain copy elsewhere), and the
tool writes `aiagent_prescreen/` and `Editing_Files/` there. Work an earlier
version left inside the download (`aiagent_prescreen/`, `_diffs/`,
`.aiagent_desk.json`) is moved into the workspace, decisions included
(`src/corpus/workspace.py`).

The desk is the usual one, without Indico, claims or a name box, and with:
- **Edited by** and **Editors' tags** in the list;
- **Measured against the editors**: every prepared paper's suggestions looked
  for in what the editors changed, per part of the paper and per check, with
  the corrections they made that nothing suggested (`study_score.json`);
- **5. The editors' version** on each paper: each suggestion marked *made by
  the editors too*, *the editors did something else*, or *not made*; what they
  changed that nothing suggested; their tags beside the tags the tool would
  propose; and the editors' final PDF in the PDF list.

"Not made by the editors" is never "wrong": see *Reading the numbers* below.

## For maintainers: the command line

```bash
uv sync

# One submission (writes aiagent_prescreen/ in it)
uv run python main.py tools prescreen paper_examples/MOP030-revision-27360_author

# A whole folder of submissions
uv run python main.py tools prescreen-all paper_examples/ --workers 4
```

A run prints what it did:

```
MOP070 — decisions waiting
┏━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┓
┃ Applied automatically ┃ Awaiting decision ┃ Needs a human ┃ Style points ┃
┡━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━┩
│                    11 │                 1 │             0 │            0 │
└───────────────────────┴───────────────────┴───────────────┴──────────────┘
```

## Measuring against real editorial work

The agent is calibrated against conferences that real editors have already
finished. Their corrections are the ground truth, and the tag codes they
applied are the labels.

```bash
# What is in a conference, using your own Indico account (reads only)
uv run python main.py tools indico --event 82
uv run python main.py tools indico --event 82 --tags     # the tag vocabulary

# Download it for study. Reads only: the client refuses any non-GET request.
uv run python main.py download ~/HIAT2025 --event 82

# What can be learned from it, and what cannot
uv run python main.py tools corpus      ~/HIAT2025
# What the editors actually changed, and which corrections recur (into HIAT2025.study/_diffs)
uv run python main.py tools corpus-diff ~/HIAT2025
# How the agent's proposals compare, per check, per zone, per editor: prepares
# every paper again in HIAT2025.study (the study desk measures without preparing)
uv run python main.py tools corpus-score ~/HIAT2025
```

An Indico personal token with `read:everything` is needed
(`<indico>/user/tokens/`). Paste it into the desk's Indico box once: it is kept
in `~/.aiagent/indico_token`, readable only by you, and these commands use it
too. `INDICO_TOKEN` or the OS keyring still work as fallbacks. It is never
printed. Indico has no narrower scope for the
editing module, so treat it as your whole account and revoke it when done.

**Reading the numbers.** Three columns, and only one of them is evidence of a
defect:

| | |
|---|---|
| **confirmed** | the editors made this change too |
| **contradicted** | they changed this very text into something else — the strongest evidence against a rule |
| **unconfirmed** | they did not make it. **Not** evidence that it is wrong |

And every rate is read against the part of the paper it comes from, because
editors are strict about front matter and references, variable about figures
and tables, and inconsistent with each other in running text. Measured over
253 papers the agent confirms at 52% in the strict zones and 14% in running
text. `src/corpus/zones.py` holds that logic; a low rate in running text is a
statement about editorial appetite, not about the check.

Two conferences, two house styles: NAPAC's editors normalise measurements to
`\qty{}` (270 conversions to 27), HIAT's to `~` (43 to 6). So a check
"confirmed" on one conference can be contradicted on the next, and a
per-conference style setting is the obvious next piece of work.

## What lands on disk

Everything the agent and the desk write goes into an `aiagent_prescreen/`
folder beside the author's files, and the editing version into `Editing_Files/`
beside them too. The author's files are never touched.

`Editing_Files/` is the paper as it stands, as one LaTeX project: the author's
files with every correction that stands, the reviewed `.bib` and the lines the
editor changed in any file. The desk writes it from the author's files and the
review state each time the paper is shown (so it is never edited by hand and
never travels between desks: the chief's desk writes its own from the review
files an editor sends back). The preview PDF is compiled from it.

| File | What it is |
|---|---|
| `<ID>_edited.tex` | The source with **only** the automatic tier applied. Adoptable wholesale, sight unseen. |
| `<ID>_edited.pdf` | Proof that the edited source still compiles. |
| `<name>_tracked.docx` | **Word submissions:** the author's document with each correction as a Word revision. Review → Accept / Reject works per change. |
| `edits/E0NN.patch` | Every edit as a standalone diff — `git apply` or `patch` one at a time. |
| `history/` | A git repository: one commit per edit. `git log -p`, `git revert <sha>`. |
| `report.md` | Findings, grouped by who has to act, plus which checks did not run and why. |
| `edits.json` | The machine-readable edit set the desk reads; decisions are made there. |
| `review_state.json` | The editor's decisions, notes and hand edits, and the title and author check's email, deadline and outcome. Survives re-screening. |
| `front_matter.json` | The paper's title and authors, read from the source for a paper prepared before reports carried them. |
| `author_letter.txt` | The letter, once the paper is finished. |
| `review_summary.md` | Every decision and note, for the record. |

Decisions are made on the desk. Outside it, `history/` holds one git commit
per edit, so `git revert <sha>` in `<folder>/aiagent_prescreen/history` undoes
one edit and keeps the rest.

## The three tiers

| Tier | Meaning | Examples |
|---|---|---|
| **auto** | Mechanically reversible, zero judgement, no external fact. Applied without asking — and individually reversible afterwards, from the desk or with `apply --reject <id>`. | `10 MeV` → `10~MeV`, `DOI: 10.x` → `doi:10.x`, `\url{doi:…}` → `\doi{…}`, `[1][2]` → `[1, 2]`, `et. al` → `et al.`, BibTeX `pages`/`doi` presentation |
| **suggest** | One accept/reject decision, with a before/after and the rule behind it. | author initials, unit case (`Gev` → `GeV`), title punctuation, reference sentence case, whole-reference reformat, reference-list reordering |
| **flag** | Reported, never fixed — the fix needs a fact the agent cannot verify. | missing DOI, missing figure, unresolved `\cite`, a `.bib` file that does not exist |

On the 34 LaTeX example submissions, per paper: **8.1 automatic changes, 1.0
decisions, 0.2 problems needing a human.**

## References: Appendix B's exact layout

Every reference is written in the exact layout of Appendix B of the JACoW style guide
(`src/annexb`): read into fields, sorted into one of Appendix B's 16 kinds (conference
proceedings, a talk at a past conference, this conference, journal, accepted, submitted,
arXiv, online, book or chapter, internal report, technical report, thesis, handbook,
manual, patent, unpublished or private communication), normalised (initials, sentence
case, the journal's ISO 4 abbreviation with Annex C first, "in Proc. IPAC’23", "Oct.",
"Menlo Park, CA, USA"), completed from refs.jacow.org, the JACoW conference list,
Crossref, DataCite and abbrevIso, and written from that kind's template:

- a `\bibitem` or a Word reference is **rewritten** (LaTeX: `\emph{Proc.\ IPAC'23}`,
  `\doi{…}`; Word: a tracked change);
- a `.bib` entry gets the **fields** that make `jacow.bbx` print the same layout
  (`venue` and `eventdate` for proceedings, `@atevent`/`@thisevent` for talks, braces
  for the capitals sentence case must keep), written to `edits_bib.json`,
  `<name>_edited.bib` and `changes_bib.patch`.

Every rewrite is a suggestion, with what changed and where each value came from; a field
the layout needs that no source could give is named, never invented. The local model,
when switched on, only reads references the rules cannot read (every value it points at
must be a piece of the reference); the template writes the text. Details, the 16 layouts,
the BibTeX conventions and NAPAC'25 measurements: `docs/reference_checker.md`.

`src/refcheck/doi.py` checks every DOI and looks for missing ones (lookups are always on).
A DOI that does not exist or is another paper's is corrected when Crossref or DataCite
gives the right one for the reference, or when one of its near spellings (a dot left
out, a digit wrong or swapped, a mistyped prefix) exists and its record agrees with the
reference. A missing DOI is added when exactly one record agrees on the title, first
author, year, and journal or proceedings. When nothing fits that strictly, a looser
search offers its closest record as a *possible* DOI for the editor to check. A failed
lookup changes nothing. References follow one standard (Appendix B) in every conference.

### House style

Choices the Style Guide leaves open are a per-conference profile
(`src/house_style.py`), chosen with `HOUSE_STYLE` in `.env`:

| Profile | Units in LaTeX | Page ranges | Label | Applied Physics |
|---|---|---|---|---|
| `jacow` (default) | `\qty` when siunitx is loaded | `pp. 57-59` | `IPAC’23` | `App.` (Annex C) |
| `napac` | `\qty` | as `jacow` | as `jacow` | as `jacow` |
| `hiat` | `~` | as `jacow` | as `jacow` | as `jacow` |
| `iso4` | as `jacow` | `pp. 57–59` | `IPAC'23` | `Appl.` (ISO 4) |

Any single setting can be overridden: `HOUSE_STYLE_UNITS`,
`HOUSE_STYLE_PAGE_DASH`, `HOUSE_STYLE_APOSTROPHE`, `HOUSE_STYLE_APPLIED`.

## What it checks

**References** — citation order and first-appearance numbering; `\cite` ↔ entry
linkage; Annex B layout per reference type; author-list conventions; DOI
presence, prefix form and single-token constraint; arXiv → DOI; URLs where a DOI
belongs. BibLaTeX submissions are first-class: `.bib` fields are edited
directly, which is safer than rewriting LaTeX prose.

**Formatting** — title punctuation and `\NoCaseChange` handling; author names as
`Initials Surname`; non-breaking space and case for SI units; figure and table
files resolving (including inside `.zip` archives); the JACoW class version.

**Main text of Word papers, as tracked changes** — non-breaking spaces before
units, "[8][9]" → "[8, 9]", "Tab. 1" → "Table 1" and "Fig." → "Figure" at the
start of a sentence are applied automatically; "equation 1" → "Eq. (1)", unit
symbols, title capitals, author lists, numbered headings, subsection Title
Case and caption form ("Figure 1:", final full stop) are suggestions. Each is
decided on the desk; the reviewed Word file carries only what was accepted.
Body text in a heading style and acronyms not expanded at first use are
reported. Paragraphs with hyperlinks, fields or equations are reported, never
rewritten.

**Paragraph and heading layout of Word papers, as tracked formatting
changes** — first-line indents restored to 0.33 cm, widow/orphan control on
and headings kept with their text are applied automatically; body text in
"Normal" or a heading style moved to the body-text style, and direct fonts
on headings and body text removed, are suggestions. Third-level headings on
a line of their own are reported. The team's `jacow-paper-formatting` skill
(kept in `src/knowledge/jacow-paper-formatting-skill/`) supplies the document
audit: page size, margins, columns, fonts, hyperlinks, reference spacing.

**Front matter** (Word) — the title in capitals with units and names in their
own case (GeV, SwissFEL), no closing punctuation; authors as `Initials Surname`
separated by commas, without "and"; values joined to units by a non-breaking
space, with the standard unit symbol. LaTeX papers get the same rules from the
existing title, author and unit checks.

**Body text** (Word and LaTeX) — citations in the abstract; `Tab. 1` (never
abbreviated); `Fig. 1` at the start of a sentence; `equation 1` / `Eq. 1`
instead of `Eq. (1)`; unpublished papers cited `in Proc.`; submitted papers that
name the journal.

**The author's PDF** (Word and LaTeX) — the JACoW page size (595 × 792 pt) and
margins; page numbers; fonts that are not embedded, including inside figures;
Type 3 bitmap fonts; hyperlinks on URLs that are not DOIs; DOIs split across
two lines. An unreadable PDF is
reported as NOT CHECKED, never as clean.

**Build** — the edited source is compiled, so every automatic change is known
not to break the build. Page-limit checks run on the resulting PDF; the limit is a conference setting
(`JACOW_BODY_PAGES` in `.env`, default 3). The build
treats the submission as untrusted: `latexmk` runs with `-norc` and shell escape
off, and any `latexmkrc` that arrived with the paper is deleted first.

## Reliability guarantees

- **No phantom fixes.** An `Edit` with `before == after` cannot be constructed.
- **Verified before applied.** Every edit's `before` is re-checked against the
  source at apply time.
- **Never invents a fact.** A constructed DOI is not shown unless it resolves.
- **Never claims to have checked.** A check whose authority was unreachable says
  `NOT CHECKED`, at INFO severity, and `report.md` lists per-service
  availability.
- **Never damages a reference.** A whole-reference rewrite must preserve every
  digit, DOI, word and capital in the original, or it is discarded and the
  original kept.
- **Abstains rather than guesses.** Sentence-casing lowercases only words
  positively known to be ordinary; anything else is left as written and
  reported.

The desk itself:

- **One change to a paper at a time.** The desk answers each request on its own
  thread; a request that names a paper holds that paper's lock while it reads
  the review state, changes it and writes it back, so two changes at the same
  moment are both kept (`src/desk/locks.py`). Between desks, a paper is kept to
  one editor by its claim.
- **Whole files only.** Review state, settings and the editing version are
  written to a temporary file and renamed into place (`src/desk/files.py`).
- **A failure it survives is still recorded.** The desk does not stop over one
  unreadable file or one failed lookup, and prints nothing while it runs, so
  what it swallowed goes to `~/.aiagent/desk.log` (three files of 1 MB at most;
  `AIAGENT_DEBUG=1` also records the expected failures, such as no model
  running). The launcher window names the file. Nothing in it leaves the
  computer and it holds no tokens (`src/desk/desklog.py`).

## Optional local model

**Fine-tuned reference model.** `docs/finetune.md` describes training Qwen3-14B
on your editors' reference corrections (`finetune-data`, `scripts/finetune/`,
`finetune-eval`) and switching it on with `REFERENCE_MODEL=jacow-refs`. Its
answers pass the same damage check as any rewrite and are always decisions.

The team's chosen model is **Qwen3 14B** (Apache 2.0): `ollama pull qwen3:14b`,
about 9 GB on disk, comfortable on a 16–24 GB GPU or an Apple-silicon Mac with
24 GB or more. One shared machine can serve every editor: point `LLM_BASE_URL`
at it. Qwen3's "thinking" mode is switched off automatically for the agent's
short classification calls (the `/no_think` tag), which keeps them fast.


Off by default. One model, configured once in `.env`, serves both the agent
and the reference formatter. Every use is mechanically checkable and none can
author a fact — DOIs, years, volumes, pages, authors and titles come only from
Crossref, DataCite, refs.jacow.org or the author's own text:

| Where | What the model does | Kept in check by |
|---|---|---|
| Agent: titles of every reference (`.bib`, `\bibitem`, Word) | Labels the words sentence case left as written: proper noun or ordinary word | One label per word, unanimous samples, text rebuilt in code, damage check rerun; always a suggestion |
| Agent: references the rules could not fix (`src/refcheck/skill.py`) | Fixes the problems the rules described for it (a title with no quotes, an author list mixed with a year), given the JACoW layout, Annex B's example and the verified facts | `check_rewrite` (only what the problems allow may change, only verified facts added), then the rules again (none of those problems left, no new one, no name lowercased); one retry with the reasons; always a suggestion. `REFERENCE_FIX=off` switches it off |
| Agent: LaTeX findings | Hides a finding it judges a false positive | May only hide, never add; the report counts what was hidden |
| Agent: `llm_suggestions.md` | Advisory review notes | A separate file; never an edit or a finding |
| Formatter: run-on citations | Points at where authors end and the title begins | Every span must be an exact substring of the citation, in order |
| Formatter: titles | Decides whether a hyphen is a line-break leftover | Labels only |

The formatter's `llm_enrichment` tasks (guessing a conference city, or a
journal abbreviation) are never switched on by the agent.

Every classification is sampled three times and must be **unanimous**; JSON mode
is requested so a malformed answer is a parse failure; `UNSURE` propagates to
the report as a flag for a human.

```bash
# Ollama — the default backend; nothing to configure but the model name
ollama pull qwen3:14b
uv run python main.py prescreen <folder> --llm --model qwen3:14b

# LM Studio exposes the same OpenAI-compatible interface
uv run python main.py prescreen <folder> --llm \
    --model local-model --base-url http://localhost:1234/v1

# The desk takes the same three options
uv run python main.py desk <folder> --llm --model qwen3:14b
```

On the 48 example submissions the deterministic pass abstains on about **two
reference titles per paper**, so the model is asked roughly six questions per
paper — seconds, not minutes.

**The model is checked once, at start-up, not discovered halfway through a
batch.** `desk --llm` asks the server which models it has before it prints its
address, and says which of three things is true:

```
  Model:    qwen3:14b at http://localhost:11434/v1
  Model:    NOT USED — could not reach a model server at http://localhost:11434/v1
            (APIConnectionError). Is Ollama running? Papers are screened
            without it; every check that does not need a model still runs.
  Model:    NOT USED — http://localhost:11434/v1 answered, but has no model
            called 'qwen3.8:27b-mlx'. It offers: qwen3:14b, qwen2.5:14b.
```

A model that is not there degrades the run to the deterministic path; it never
silently substitutes a different model, and the page does not advertise a model
it is not using. When one *is* in use the desk's header carries a `model:` chip,
so an editor can always tell which kind of run they are looking at.

## Configuration

`cp .env.example .env` and edit. Everything is optional: with no `.env` the
agent runs fully deterministically. One file configures both tools: the
reference formatter takes its Crossref address, lookup cache
(`AIAGENT_CACHE_DIR`), model server and house style from these settings.
References are always looked up (Crossref, DataCite, refs.jacow.org, doi.org);
only the test suite turns lookups off (`AIAGENT_OFFLINE=1`).

```
LLM_ENABLED=false
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=qwen3:14b
LLM_API_KEY=ollama
LLM_SAMPLES=3                    # samples that must agree before a label is used
LLM_TEMPERATURE=                 # default 0.3; see below
LLM_TIMEOUT=60
REFERENCE_FIX=on                 # the model fixes what the reference rules describe
REFERENCE_FIX_MODEL=             # a different model for that (default: LLM_MODEL)
REFERENCE_FIX_TIMEOUT=120
CROSSREF_EMAIL=you@example.com   # for polite Crossref lookups
```

`LLM_TEMPERATURE` defaults to **0.3** rather than 0, and that is deliberate:
unanimity across three samples is only evidence of confidence if the samples
can differ. Drawn greedily, a local model returns the same tokens three times
and the check degenerates into "did the server answer three times". With
`LLM_SAMPLES=1` there is nothing to compare, so that case is drawn at 0.

## Rule pack

The agent reads a versioned, sourced JACoW rule pack from
`src/knowledge/rulesets/jacow/`. Each rule carries source IDs, applicability, an
automation policy and an editor-escalation condition.

```bash
uv run python main.py rules --format latex
uv run python main.py rules --query "proceedings DOI" --category references
uv run python main.py rules --json
```

## Project layout

```
src/
├── desk/                     the editor's browser workspace
│   ├── server.py             a local-only web server (standard library only): routing, start-up
│   ├── handler.py            what every route shares: who may ask, the paper named, its lock
│   ├── routes_paper.py       the routes that change or show one paper
│   ├── routes_team.py        the chief editor, Indico, and editors joined to the chief's desk
│   ├── routes_files.py       the page's own files, a paper's files, the file tree
│   ├── routes_study.py       study mode: the editors' version, the measurement
│   ├── study.py              a finished conference beside the tool's work (aiagent study)
│   ├── jobs.py               preparing and compiling papers in the background
│   ├── ui.py                 where the page lives, and the rules its copy follows
│   ├── static/               the page: index.html, desk.css, js/ (plain scripts, in order)
│   ├── paper.py              one paper: what the agent prepared, and the text as it stands
│   ├── paper_view.py         everything the page shows about a paper (the four tabs)
│   ├── letter.py             the letter back to the author
│   ├── finish.py             compiling the paper, and finishing it
│   ├── workfolder.py         Editing_Files/, the editing version
│   ├── locks.py              one change to a paper at a time
│   ├── desklog.py            desk.log: what went wrong that the page did not show
│   ├── state.py              decisions, notes, hand edits, the worklist
│   └── plain.py              plain English for every check, and the letter phrasing
├── edits.py                  Edit, EditSet, Tier — the unit of everything proposed
├── lookup_status.py          which external authorities actually answered
├── models.py                 Finding, Reference, Paper
├── parser/                   .tex → Paper, .bib → References, .docx → ParsedWord
│   ├── latex_body.py         where floats, captions, tables and prose are in a .tex body
│   └── docx_text.py          a Word paragraph's text, and where each character lives
├── checks/                   deterministic checks, producing findings
│   ├── float_checks.py       figures and tables nobody cites, figure file names, \hline tables
│   └── spelling.py           word lists find candidates, the local model judges them
├── assets/words/             the spelling word lists (English, and accelerator terms)
├── autofix/
│   ├── latex_edits.py        span-anchored edit generators for LaTeX source
│   ├── latex_body_edits.py   the body: Fig./Eq. callouts, headings, captions, tables, typos
│   ├── grammar.py            the local model's grammar fixes, on demand, and their guard
│   ├── word_body_fixes.py    a Word paper's text: units, callouts, captions, typos, spelling
│   ├── word_grammar.py       grammar on demand for a Word paper (same guard)
│   ├── reference_edits.py    .bib fields and \bibitem bodies
│   └── structural.py         reference-list reordering (applied after span edits)
├── corpus/                   a downloaded conference: what the editors changed, scores,
│                             and its study workspace (workspace.py)
├── references.py             the only door to jacow_formatter: tiers, settings, LaTeX round trip
├── refcheck/                 the JACoW reference rules: fix, describe, have the model fix, check
│   ├── rules.py              one function per rule: find the error, fix it if it can
│   ├── fixer.py              apply the fixes in rounds, each checked by check_rewrite
│   ├── difficulty.py         what is left, why, and who can fix it (model or editor)
│   └── skill.py              the local model's fix, accepted only if the rules pass it
├── house_style.py            per-conference presentation choices
├── llm/
│   ├── classify.py           the only sanctioned uses of a model
│   └── prompts.py            advisory review prompts
├── output/
│   ├── review.py             per-edit patches, git history
│   ├── docx_tracked.py       Word tracked changes, written in place (only the changed words)
│   └── report.py             report.md / .json, from the EditSet
└── workflow/
    ├── prescreen.py          LaTeX end to end, plus `apply`
    └── word_prescreen.py     Word end to end
```

## Continuous integration

`.github/workflows/ci.yml` runs the suite on Linux and Windows against the
pinned formatter release, and runs the formatter's test bibliography through
the agent (`tests/test_shared_bibliography.py`), comparing every decision with
`tests/data/shared_bibliography_decisions.json`. The formatter's own
`agent-contract.yml` runs this suite against each formatter commit, so a change
there that alters what editors are offered fails before it is released.

Before the tests it runs a type check, `uv run --extra dev pyright` (settings
under `[tool.pyright]` in `pyproject.toml`): a name that does not exist, a
variable that may not be set, or syntax Python 3.11 does not have fails the
build. A value that may be `None` used without a check is a warning for now.

The measurement against real editors runs by hand on a self-hosted runner
labelled `jacow-corpus`, with the repository variable `JACOW_CORPUS` set to a
conference downloaded with `aiagent download`: `corpus-score --json` (which
prepares the papers in the conference's `.study` workspace) then
`scripts/confirmation_gate.py`, which fails if a zone's confirmation rate falls
by more than three points or its contradictions rise. The first run records
`scripts/confirmation_baseline.json`; commit it.

Upgrading the formatter: tag a release there, change the tag in
`pyproject.toml`, `uv lock`, and run the suite; accept intended decision
changes with `UPDATE_SNAPSHOT=1`.

## Tests

```bash
uv run --extra dev pytest -q   # 359 tests; the reference engine's 870 are in the formatter
```

`tests/test_desk.py` walks the whole editor journey — open, decide, note, hand
edit, finish — and asserts that the file on disk matches what the editor chose.
`tests/test_edits.py` pins the edit-model invariants;
`tests/test_editor_workflow.py` runs the whole pipeline on a synthetic
submission and asserts the report matches the file on disk, that accept/reject
applies only what was accepted, and that Word tracked changes reject back to the
author's exact text. Several tests are named after the specific regression they
prevent.

## Roadmap

| Scope | Status |
|---|---|
| Span-anchored edits, three tiers, per-edit patches, git history | done |
| Word tracked changes | done |
| `.bib` field editing for BibLaTeX submissions | done |
| Evidence tracking and NOT CHECKED reporting | done |
| Rewrite damage verification, sentence-case abstention | done |
| Constrained local-model classification with abstention | done |
| Browser review desk for non-technical editors | done |
| Corpus pulled from Indico; per-check scoring against real editorial diffs | done |
| Editor's own credential against the Indico editing API (reads) | done |
| Writing results back to Indico from the desk | next |
| One reference engine (jacow-reference-formatter) for Word and LaTeX | done |
| Per-conference house style (units, page-range dash, label apostrophe, App./Appl.) | done |
| House style for `\emph{et al.}` and `\midrule` | next |
| Tier derived from measured confirmation, per zone | next |
| TC07/TC08: figure, table and equation numbering, and "never referenced" | next |

See [`docs/editor_workflow.md`](docs/editor_workflow.md) for the reasoning
behind all of it, and [`IMPLEMENTATION_PLAN.md`](IMPLEMENTATION_PLAN.md) for the
original design.
