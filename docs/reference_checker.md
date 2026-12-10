# References in Appendix B's exact layout (`src/annexb`)

Every reference is rewritten in the exact layout of Appendix B of the JACoW style
guide (v2026-02-23): the same fields, in the same order, with the same words and
punctuation as Appendix B's own examples. This replaced the earlier engine (the
reference formatter's rewrite plus about fifty patching rules in `src/refcheck`),
which could correct punctuation but could not rebuild a reference into the layout.

## Two paths, one engine

| Source | What is changed | How |
|---|---|---|
| `\bibitem` (LaTeX) and Word | the reference's **text** | rewritten from Appendix B's template; LaTeX gets `\emph{Proc.\ IPAC'23}`, `\emph{journal}`, `vol.~114`, `\doi{…}`; Word gets a tracked change |
| `.bib` (biblatex) | the entry's **fields** | set so that `jacow.bbx` (`\documentclass[biblatex]{jacow}`) prints Appendix B's layout, checked by compiling with the class |

Both read a reference into the same fields, sort it into the same 16 kinds, and
normalise and complete it by the same steps. Every rewrite is the editor's decision
(suggest), with what changed and where each new value came from.

```
text or .bib entry
  └─ read into fields                 parse.py (text) / bib.py (BibTeX)
      └─ which of the 16 kinds        classify.py
          └─ JACoW's forms             engine.normalise: initials, sentence case, ISO 4 journal,
              │                          IPAC’23, Oct., Menlo Park, CA, USA
              └─ complete              complete.py: refs.jacow.org, JACoW conference list,
                  │                      Crossref, DataCite, abbrevIso, laboratories' places
                  └─ write              categories.py (text) / bib.target (fields for jacow.bbx)
```

## The 16 kinds (Appendix B's headings)

| # | Kind | Appendix B's example |
|---|---|---|
| 1 | Conference proceedings | A. Alpha and B. T. Beta, “An overview of modern control systems”, in Proc. ICALEPCS’23, Cape Town, South Africa, Oct. 2023, pp. 57-59. doi:10.18429/JACoW-ICALEPCS2023-PAPERID |
| 2 | Unpublished paper from a previous conference | A. Alpha, “An interesting talk but paper not submitted”, presented at IPAC’14, Dresden, Germany, Jun. 2014, paper MOP057, unpublished. |
| 3 | Paper at the current conference | …, presented at IPAC’25, Taipei, Taiwan, Jun. 2025, paper MOAB01, this conference. |
| 4 | Periodical | A. Alpha et al., “Low dose irradiation impact on modern silicon detectors”, Nucl. Instrum. Methods Phys. Res. A, vol. 773, pp. 1-7, 2015. doi:10.1016/j.nima.2014.11.022 |
| 5 | Accepted for publication | J. B. Good, “Title …”, Phys. Rev. Lett., to be published. |
| 6 | Submitted for publication | G. D. Read, “Title of paper”, submitted for publication. |
| 7 | arXiv preprint | A. Alpha, “Title of arXiv preprint”, Jan. 2025. doi:10.48550/arXiv.2501.10602 |
| 8 | Online source | EPICS, https://www.epics-controls.org |
| 9 | Book, or a chapter | A. Alpha, Title of Book. Cambridge, MA, USA: MIT Press, 1986. |
| 10 | Internal report | A. Alpha et al., “Title of report”, CERN, Geneva, Switzerland, Rep. CERN-2012-333, Oct. 2012. |
| 11 | Technical report | SLS-2 Conceptional Design Report, A. Streun, Ed., Paul Scherrer Institute, Villigen, Switzerland, Rep. 17-03, Dec. 2017. https://… |
| 12 | Thesis | A. Student, “Title of thesis”, Ph.D. thesis, Phys. Dept., Karlsruher Institut für Technologie, Karlsruhe, Germany, 2014. |
| 13 | Handbook | Motorola Semiconductor Handbook, Motorola Semiconductor Products Inc., Phoenix, AZ, USA, Nov. 2021, https://… |
| 14 | Reference, manual | IEEE Editorial Style Manual for Authors, IEEE Periodicals, Piscataway, NJ, USA, Mar. 2025. https://… |
| 15 | Patent | A. N. Inventor, “Title of patent”, U.S. Patent 9 123 456, Jan. 20, 2016. |
| 16 | Unpublished work, private communication | P. Neptune, “Title of paper”, unpublished. / P. Uranus, private communication, Jun. 2015. |

Kind 3 is chosen when the reference says "this conference", and also for any
conference reference to the paper's own conference, whatever it says ("in
Proc. IPAC’24, …, pp. …", "…, unpublished"): its proceedings are not out while
it is edited. The conference is known while a paper is prepared
(`src.annexb.conferences.conference_of`): `AIAGENT_CONFERENCE`, a `conference`
in the `index.json` of the folder holding the papers, or that folder's name
("IPAC24", "NAPAC2025.study"). The `.bib` path makes such an entry `@thisevent`.

Such a reference is written as Appendix B's example [7] shows: the label, the
conference's place and month from the JACoW conference list, and the paper ID.
The paper ID comes from the conference's own list of papers (the `index.json`
beside the papers, `conferences.papers_of`), matched by title (the same title,
or within a few letters of it with the first author among the paper's
authors; never a guess). It is added when missing and corrected when the one
written is another paper's: in IPAC'24, 54 IDs added as the editors had them
and 19 author IDs corrected that the editors had kept (the published DOIs
confirm the corrections). A student poster session code (SUPC009) gives way to
the paper's proceedings code (WEPR10). The authors' wordings are read:
"These proceedings", "Proc. of this conference", "Paper THPC45, this
conference", "MOPC78, this conference". The other way round, "this conference"
on a paper of another conference ("presented at IPAC’23, …, this conference",
copied from last year's paper, or with an HB’23 DOI) is removed: the paper is
in that conference's proceedings.

All 33 of Appendix B's examples are tests (`tests/data/annexb_examples.py`): each must be
read as its kind and come out exactly as printed. Three printed examples have typos the
layout itself rules out ("Aug.-Sep", "Aug", "May."); they are corrected there.

Each kind has the fields its layout cannot do without (`categories.CATEGORIES[...].required`).
One that no source could give is left out of the text and named on the card ("Pages
missing: Appendix B needs it and no source gave it"); nothing is invented. Words of the
reference that the layout has no room for (a proceedings volume, "IEEE Cat. No.", a
non-DOI web address after a DOI, "github") are left out and named too.

## Normalising

- **Authors** (Table 2): initials and family name ("Zampetakis, M." → "M. Zampetakis",
  "MJ Hogan" → "M. J. Hogan", "Andrey V. Mishin" → "A. V. Mishin"); one, two ("and"),
  three to six (", and"), more than six ("et al."); "et al." with six or fewer real
  authors is written out from the record.
- **Title**: in “…”, comma after the quote, sentence case with names and acronyms kept
  (the formatter's sentence case; possessives such as "Green's" keep their capital; with a
  local model, the words it is unsure of are decided word by word).
- **Journal**: ISO 4. Annex C first (full name, abbreviation, or the usual variants
  "PRAB", "Phys. Rev. ST Accel. Beams", "NIM A", "JINST"), then Annex C with a typo
  (small and unambiguous only), then abbrevIso (the ISO 4 tool Appendix B cites, [13]),
  then JabRef's lists, then the journal's short title in Crossref. Where Annex C as printed
  is not ISO 4 ("App. Phys. Lett." for "Appl. Phys. Lett.", "Phys. Plasma", "IEEE Trans.
  Magnetics", "J. Superconductivity", "Opt. Communic."), ISO 4 wins, since the guide makes
  ISO 4 mandatory (`journals.ANNEX_C_ERRATA`; delete a line to follow Annex C as printed).
  An abbreviation written without its periods or spaces ("Comput Phys Commun", "Med Phys",
  "Phys.Rev X") is written as the lists write it ("Comput. Phys. Commun.", "Phys. Rev. X"),
  when the lists' form adds only periods and spaces (never JabRef's "J. Vac. Sci. Technol.,
  A" for "J. Vac. Sci. Technol. A"); one no list has gets a period after each word the
  lists write shortened far more often than whole ("Nat Rev Phys" → "Nat. Rev. Phys.",
  "Radiat Detect Technol Methods" → "Radiat. Detect. Technol. Methods", "CA Cancer J Clin"
  → "CA Cancer J. Clin."; "Methods", "Data", "Electron", a series letter ("J Phys A") and
  an acronym ("CA", "EPJ") stay as written). A full title ("Progress In Electromagnetics
  Research") is never taken for one. A series letter at the end takes no period and no
  comma before it, whichever list wrote them ("Proc. R. Soc. London A", "J. Vac. Sci.
  Technol. A" for JabRef's "J. Vac. Sci. Technol., A"; but "Eur. Phys. J.").
- **Conference**: the label Appendix B uses ("IPAC 2021", "IPAC2021", "Linac’24", "PAC99",
  "6th International Particle Accelerator Conference" in 2015 → IPAC’15, "1991 IEEE
  Particle Accelerator Conf" → PAC’91, "Linac Conf. 1981", "EPAC (2000)", "1997 PAC",
  "2022 N. Amer. Part. Accel. Conf." → NAPAC’22, "International Particle Accelerators
  Conference", "13th Int. Particle Acc. Conf.", "Workshop on RF Superconductivity. 2001"
  → SRF’01; a JACoW DOI names it too, and then a name written out is replaced by the
  label unless it is another series'), in the short form "in Proc. IPAC’21". Once the
  label is known, the JACoW conference list gives the place and the month the style
  guide requires. A label whose written year and city are another edition's
  ("IPAC’15, Nashville, USA, May 2024") is corrected; a written city that is not the
  conference's is flagged, never mixed with the listed place.
- **Date, place, pages**: "Oct.", "Sep."; "Chicago, IL, USA" (a state written out becomes
  its code; "Sacramento, CA" gets "USA"); "pp. 57-59", "p. 050511"; a range written short
  in full ("1931-6" → "1931-1936").
- **DOI**: `doi:10.…`, last, in its registered capitals; checked, corrected, found (see the
  DOI section). An arXiv identifier gives the DOI, month and year. A JACoW DOI is written
  as JACoW registered that edition (its landing page): capitals as Appendix B writes
  "JACoW-CYCLOTRONS2022", except the editions registered in the series' own capitals
  (eeFACT2016/2018/2022, PCaPAC2016/2018/2022, RuPAC2016/2021, Cyclotrons2016/2019;
  `conferences._MIXED_CASE_DOIS`).
- Cyrillic letters typed for Latin ones ("РАС2003", "рр.") are read as Latin.
- **Proceedings published as a series** are a journal, as Annex C lists them and their DOIs'
  records say: "J. Phys.: Conf. Ser., vol. 298, p. 012015", "IOP Conf. Ser.: Mater. Sci.
  Eng.", "Int. J. Mod. Phys.: Conf. Ser.", "AIP Conf. Proc., vol. 1741, p. 020003", "EPJ Web
  Conf." — never "in Proc. 902". The series is written as Annex C writes it ("AIP Conf
  Proc" → "AIP Conf. Proc."), with a bare page after its volume ("1097, 161"); a JACoW DOI
  beside it makes it the paper in JACoW's proceedings ("in Proc. IPAC’18").
- **Author lists and titles without quotes**: "A, B, and C, and D. Title.", "A & B", "Family,
  Given and Family, Given. Title.", "Family, Given; Family, Given", IOP/Harvard "Rose J,
  Brennan J and Ratti A 2001 Title.", GB/T 7714 "Title[J]. Journal, 2018, 1(1): 267-278",
  affiliation marks pasted on names ("T. Fujita1"), and an unquoted title before a journal
  with bare numbers ("…, Improved control of …, Phys. Rev. ST Accel. Beams 17, 051004
  (2014)"). A name without initials after names with them starts the title ("J. Blanco
  Sancho, Machine Protection and …"). "Sci. Rep. 11" and "Phys. Rep. 52" are journals,
  not report numbers; a volume or year written into the journal's name ("European Physical
  Journal Special Topics 229", "Phys. Rev. E.1996") is taken out of it.
- **A journal named before its numbers** is the journal alone ("Annals of Physics 3, 1
  (1958)", "Computer Physics Communications, vol. 252") unless a comma or a full stop in it
  leaves a title before a journal's name: "…, high repetition rate C-band injector. Phys.
  Rev. Accel. Beams 26, 083402", BibTeX's "plain" layout "Title. Phys. Rev. D., 42:1819",
  "… of the electron. Physical Review D 101". After a bare space only a journal Annex C
  knows ends a title ("… free electron laser Phys. Rev. ST Accel. Beams 12"), and not when
  the words before it are capitalised too ("Review of Scientific Instruments" is one name,
  not a title and the journal "Instruments"). After a comma a journal's name in full
  ends a title ("…, Experimental Thermal and Fluid Science, 25:87", "…, Nature
  Computational Science, vol. 3"). A journal with a volume and year and no page ("Sci.
  Rep. 13 (2023)") and volume:issue (year) pages ("72:3 (2017) 523-529") are read too.
  A university or an institute is no journal ("…, Vienna University of Technology 30
  (2014)"), and a title of more than eight words with no punctuation is no journal's name
  alone. A place is no journal: "Richmond, U.S.A., 2015, pp. 1314"
  and "Berlin, Germany, 236 (2009)" are a place, then a year or a page.
- **The year after the authors** (Harvard, IOP): "S. Peggs et al, 2023. Title …" and "F.
  Metzger et al. 2024 J. Phys.: Conf. Ser. 2687 052023" give the year, then the title or
  the journal.
- **What ends a title** also: a report number alone ("…, SSC-175; CERN 88-04") and a
  laboratory's note ("…, EIC note EIC-ADD-TN-41"). Two single quote marks close a title
  (“Title’’), an opening quote that nothing closes is dropped, and a paper ID after a bare label ("Proc. IPAC10 paper MOPEC028") is not part
  of the conference's name.
- **What is not a name**: a journal ("S. G. Louie, Am. J. Phys. 56", "R. D. Ryne, J. Comp.
  Phys."); a title of capitalised words after names with initials ("… and J. Schmidhuber,
  Long Short-Term Memory."). A middle initial is no all-capitals word ("Tor O.
  Raubenheimer"); "J.H. Tan. et.al. Title" is a name, et al., then the title; a family name
  written before its initials has capitalised words ("Feasibility of a monochromator scheme
  in LEP" is a title, not "L. E. P. Feasibility …").
- **A report with authors** keeps them whether its title is quoted or not ("S. Zhang and
  M. Blaskiewicz, Recombination monitor, Report No. C-A/AP/582"); Appendix B's technical
  report (no authors) is for a report cited by its institution alone.
- A web page whose address comes first keeps the name written after it ("www.k-wave.org.
  (n.d.). k-Wave: A MATLAB toolbox …").

## Completing

- **JACoW papers**: refs.jacow.org (JACoW's own reference database) gives the full author
  list, pages, place, month, paper ID and DOI (an author list with broken characters in it,
  "Ducimeti?¿re", is never copied); failing that, the JACoW conference list
  (311 conferences) gives place and month, and every paper since 2015 (and IPAC2014) has
  the DOI 10.18429/JACoW-<CONF><YEAR>-<ID>, checked with DataCite.
- **Journal articles**: the DOI's Crossref record gives volume, pages, year, a missing
  title, the full author list and the journal's short title.
- **Issue and month** of a journal article come from its record too, when the reference
  gives none and the record is surely the paper's: "vol. 20, no. 5, p. 054402, May 2017".
  The month is the record's date of issue and only of the year the reference prints (an
  article online in Dec. 2017 and printed in 2018 gets no month). Appendix B prints both
  when known; `REFERENCE_ISSUE_MONTH=false` in `.env` leaves them out. (IPAC'24: the
  editors added a month to 619 journal references and an issue to 452; the record's month
  is theirs in 493 of 530 compared, its issue in 502 of 525.)
- **Pages from the record.** A first page alone is completed to the record's range
  ("p. 1881" → "pp. 1881-1891"). A record that counts the article's own pages ("1-5" for
  IEEE Trans. Appl. Supercond. article 4007905, SPIE's "1-12") gives no page of the volume:
  the article number written stays, and the record's own article number is used when it
  has one. With no page written and no article number in the record, the record's pages are
  all there is and are filled (the first article of a volume does begin on page 1).
- **A journal article with no title** ("J. Alpha et al., Phys. Rev. Accel. Beams 20, 054402
  (2017)") is found by its coordinates: Crossref is asked for the first author's papers in
  that journal (by the journal's full name, from Annex C or JabRef: a search by an
  abbreviation finds nothing), and the one record at that volume and first page, by that
  first author, in that journal, is the paper; its title, issue, month and DOI are filled.
  Of two records of one paper, the one whose authors are names is taken.
- **A JACoW paper with no title** is named by its paper ID ("A. Alpha et al., Proc. IPAC’22,
  Bangkok, Thailand, WEPOST016": the DOI made of conference and ID, DataCite's record of it
  by the same first author), else, of the first author's papers at that conference, by the
  one whose authors are all the reference's, or that begins on the page written. Title,
  pages and DOI then come from DataCite and refs.jacow.org. One paper of that author there
  and nothing more to confirm it stays a possible DOI for the editor. A paper ID is read
  without the word "paper" before it ("…, Daresbury, UK, TUT1AH2").
- **"Presented at" a conference whose proceedings have the paper**: written as Appendix B's
  published paper ("in Proc. IPAC’23, …, pp. 2205-2208. doi:…"), whether or not the author
  wrote "unpublished", when refs.jacow.org lists it with pages or a DOI. Never for the
  conference being edited.
- **The DOI's record decides.** When the record is surely the paper (the titles agree, or
  with no title the volume and first page, and the first authors), it decides what the
  paper is: a journal article read as a paper in proceedings ("in Proc. IPAC’23, p. 052006.
  doi:10.1088/1742-6596/2687/5/052006", IPAC’23's papers in J. Phys.: Conf. Ser.) is
  written as that article, its journal, volume, page and year from the record, never with
  the proceedings' pages beside the journal's DOI; and a journal the author named that is
  not the record's ("Phys. Rev. ST Accel. Beams" for a `PhysRevAccelBeams` DOI) is
  corrected. The same journal written another way is left as Annex C writes it, and so is
  the author's journal when the record only adds a section or subtitle to it ("Appl. Phys.
  B", not "Appl. Phys. B: Lasers Opt."; "Chaos"; "PoS"; "J. Vac. Sci. Technol. A" as the
  author wrote it, with no "check its abbreviation" note). The record's name is read as the
  publisher meant it ("&amp;" → "&", "Oncol.*Biol.*Phys." → "Oncol. Biol. Phys.", without a
  repeated acronym: "… research facilities JLSRF"; its first name only, not the title AIP
  adds for the volume: "AIP Conf. Proc."). Another journal of a family is no typo
  ("Eur. Phys. J. Plus" is not "Eur. Phys. J. D"); a leading article is no part of a name
  ("Il Nuovo Cimento D").
- **Reports and theses**: the laboratory's place (CERN → Geneva, Switzerland; Fermilab →
  Batavia, IL, USA; `places.INSTITUTIONS`).
- A registry value fills a gap; it replaces the author's own only when the record is
  certainly the same paper (the DOI matched, or the title alike and the conference or
  journal the same), and the card says so: "pages corrected from refs.jacow.org: 861-865 →
  878-882". The year goes with the volume and pages: when the record corrects those (or the
  DOI was another paper's), the printed volume's year replaces the author's; an article
  online in 2017 in the Jan. 2018 issue keeps its 2018.
- **What the record writes otherwise is a suggestion** (`src/annexb/record_diff.py`), once
  the record is surely this paper's (its DOI's Crossref or DataCite record, else
  refs.jacow.org's entry): a title cut short or another (a preprint's title) —
  "The DataCite record of this paper titles it “Modified Lattice of the Compact Storage Ring
  in the cSTART Project at Karlsruhe Institute of Technology”", shown as the record writes
  it; an author misspelt ("spells Papash, not Papsh"), in the wrong order ("writes Colwyn
  Gulliford, not G. Colwyn"), or not in the record ("does not list D. Xiao (it has Dao Xiang
  there)"); authors left out with no "et al.". Never a change: records have their own slips
  (Crossref's "Nordhiem" for Nordheim). Not said: a title that differs in case, spelling
  (optimisation/optimization), hyphens or by the record lacking the subtitle or carrying a
  series ("CERN Yellow Reports: Monographs, Vol. 10 (2020): …"); authors of a record with
  broken characters, in another script, or of more than 30 people; a chapter against its
  book's record.

## Other citation styles (`styles.py`)

A reference the parser cannot read as written is tried once more in IEEE's order when it
is, as a whole, in one of the layouts reference managers and Google Scholar's "Cite" box
write: APA ("Alpha, A., & Beta, B. (2003). Title. Journal Name, 21(4), 1436–1441."),
Harvard ("…, 2003. Title. Journal name, 21(4), pp.1436-1441."), MLA ("Alpha, Andrew, et
al. "Title." Journal Name 21.4 (2003): 1436-1441."), Chicago ("… 21, no. 4 (2003):
1436-1441."), Vancouver ("Alpha A, Beta B. Title. Journal Name. 2003;21(4):1436-41."),
GB/T 7714 ("Title[J]. Journal Name, 2003, 21(4): 1436-1441.") and AIP's ("A. Alpha, B.
Beta; Title. Journal Name 1 July 2003; 21 (4): 1436–1441."). `restyle` writes the same
words as "A. Alpha and B. Beta, “Title”, Journal Name, vol. 21, no. 4, pp. 1436-1441,
2003." and the parser reads that; nothing is added or looked up, the card says "read as a
reference in APA style", and what the editor sees as the original is the author's text. It
is also tried when the "title" the parser read begins with an author ("Wang Q. Simulation
of …", "Padmore, Siddharth Karkare; Theory of …"). A reference the parser reads is never
restyled.

The parser itself reads more journal layouts written without "vol." and "pp.": the volume
alone before the pages or the date ("Phys. Rev. Accel. Beams 19, p. 092803, 2016", "… 26,
(2023)"), a space between volume and article number ("Phys. Plasmas 22 103110"), the series
letter on the volume ("Nucl. Instrum. Methods A329, 29"), the year before the volume or the
journal ("Nucl. Sci. Tech. (2024) 35:16", "2017 JINST 12 T09005"), "Volume 54, Issue 5, …,
Pages 1535-1540", and a journal with pages and year but no volume. These looser layouts are
read only after a name that is surely a journal's (the lists know it, or it is an
abbreviation of capitalised words), and a year is never taken for a volume. In LaTeX,
`\say{Title}` is a quoted title, `$\boldsymbol{17}$` a volume, and a DOI link around the
journal (`\href{https://doi.org/10.1103/…}{Phys. Rev. … 27, 013401 (2024)}`) is the
reference's DOI. (IPAC'24: of 565 references whose kind the rules could not tell, 172 are
now read, 159 of them as the journal articles the editors wrote.)

## The local model reads; it never writes

When the rules cannot tell a reference's kind, cannot find its title or authors, or leave
words they cannot place, the local model (`LLM_ENABLED=true`, Ollama by default) is asked
one thing: which piece of the reference is which field, and which kind it is
(`reader.py`). Every value it gives must be copied exactly from the reference, checked
character by character; an answer that fails is sent back once with the reasons. The
fields then go through the same normalising, registries and template, so the text the
editor sees is always written by the template, never by the model. The model can point
at words; it cannot add one.

**Its reading is kept only when it loses nothing.** Both readings, the rules' and the
model's, are taken through the registries and the layout, and the model's replaces the
rules' only when it keeps everything the rules had (`engine.model_loses`): the DOI (the
same one), the pages, the volume, the year, the title, the paper ID, "this conference", a
published paper not turned "unpublished", and no more of the layout left missing. With
`qwen4:35b` on 80 IPAC'24 references the rules could not read, the model named the kind of
all 64 whose kind was unknown and found the editors' title in 55 of 63, and of 16 the rules
misread it fixed about 7 and made 4 worse (a DOI lost, a page lost, "These proceedings"
read as a proceedings' name, a published paper called unpublished): those four are what
the guard refuses. About 8 seconds a reference.

## BibTeX: what `jacow.bbx` needs

Checked by compiling one entry per kind with `\documentclass[biblatex]{jacow}`:

| Kind | Entry | Fields |
|---|---|---|
| conference | `@inproceedings` | booktitle = `Proc. IPAC'23`, **venue** = `City, Country`, **eventdate** = `2023-05`, pages, doi (else paper = ID). With `address`/`month` the date prints after the pages; `volume` prints after the proceedings |
| previous / current conference | `@atevent` / `@thisevent` | eventtitle = `IPAC'14`, venue, eventdate, paper |
| journal | `@article` | journal (or the entry's `journaltitle`) = ISO 4 (a differing `shortjournal` would print instead), volume, number, pages, date, doi |
| accepted / submitted | `@submittedto` / `@submitted` | journal / none |
| arXiv | `@article` with no journal | date = `2025-01`, doi = `10.48550/arXiv.<id>` |
| online | `@online` | title = `{{EPICS}}`, url, no date |
| book / chapter | `@book` / `@inbook` | edition as `titleaddon`; booktitle, editor |
| report | `@techreport` with a number, `@report` without (no lone "Rep.") | institution, address, number, date |
| thesis | `@phdthesis` / `@mastersthesis` | school = `{Dept., University}` |
| handbook / manual | `@manual` | title braced, organization, location, date |

**Only the entries the paper cites are checked** (`latex_parser.cited_keys`,
`bib.cited_entries`): they are the ones that print. Every citing command counts (`\cite`,
`\parencite`, `\textcite`, `\autocite`, `\footcite`, `\nocite`, the multi-cite
`\cites`, an author's own `\mycite`), in the `.tex` file and the files it `\input`s or
`\include`s, comments aside; a key matches whatever its case, as BibTeX allows, and an entry
a cited one takes fields from (`crossref`, `xdata`) prints too. `\nocite{*}`, or no
citation found at all, means every entry. The others are not looked up, edited, or listed
on the References tab; one info line (`BIB-UNCITED-01`) names them.

**The entry type is the author's word, not a fact** (`bib.kind_by_fields`,
`complete.kind_by_search`). What the fields hold, and then what the records say, decide the
kind; the type only when nothing contradicts it. Each change says why.

- An `@article` whose journal names a conference is a conference paper: a JACoW label
  (`journal = {JACoW SRF}, volume = {2021}`, Google Scholar's export of a JACoW paper;
  the volume is the year, not a volume), a JACoW series ("Proc. LINAC"), an event word
  ("… Conference", "Workshop on …", "JACoW") or dated proceedings ("Proc. IEEE
  INFOCOM'99"). Journals and series called Proceedings are not ("Proceedings of the IEEE",
  "AIP Conf. Proc.", "J. Phys.: Conf. Ser.", "Proc. SPIE").
- An `@inproceedings` whose booktitle is a journal Annex C knows, with a volume ("Journal
  of Physics: Conference Series", 2420), or with a journal and no booktitle, is an article;
  "ICML", "Proc. Of FEL" and "Proc. SPIE" are not journals. A report or a thesis with a
  journal, a volume and pages is an article; a book in a series ("Springer Tracts in
  Modern Physics", 270) stays a book.
- An `@article` with no journal, or with a place or an institution for one ("CERN,
  Geneva", "LHC Project Note 371, CERN"), is doubtful; a journal that names an institution
  ("Proceedings of the Institution of Electrical Engineers", one JabRef lists) is not. refs.jacow.org is asked for its
  title: a JACoW paper with that title (0.93) and one of its authors, in the year written
  (±1), makes it that conference paper, with its label, pages, paper ID and DOI. The DOI
  search then takes a record of any kind. Failing that, the entry stays as written (its
  "journal" not abbreviated) with a warning (`BIB-TYPE`), naming the nearest JACoW paper
  by the same authors when there is one: an author may cite a paper by another title
  ("Nb Coatings for superconducting RF applications by HiPIMS" for the SRF’13 paper
  TUP078 "Nb Coating Developments with HIPIMS for SRF Applications").
- A title's leading "JACoW:" (another export's mark) is dropped.

IPAC'24's .bib files (all entries, cited or not): 760 `@article` entries name a conference,
22 `@inproceedings` a journal, 701 `@article` entries are doubtful.

`jacow.bbx` writes every title in sentence case, so the words that keep their capitals are
braced (`{Oak Ridge National Laboratory}`, `{SwissFEL}`); a title it already sentence-cases
correctly is left alone. It mis-prints run-together initials ("Holmes, J.A." → "J.
Holmes", "Kutsaev, SV" → "SV. Kutsaev"), Vancouver order and braced whole names, so such an
author list is rewritten "Holmes, J. A.". Three names and "and others" would print all
three before "et al.", so the entry keeps the first author and "others". Each changed entry
is one edit, kept as written apart from the fields that change. Known limits of
`jacow.bbx`: a technical report's title is quoted, a patent's day is not printed, an
article number such as P10008 gets no "p.". TeX Live's biber fails to unpack itself on
some Macs (`lipo`); `bib.render_with_jacow` then unpacks its arm64 binary into the cache,
and the desk's PDF builds (`latex_build`) use the same binary.

## On the desk

Preparing a paper writes `references.json`: one record per reference (a `\bibitem`, a
Word reference or a `.bib` entry) with the text as written, the Appendix B result, the
kind, what is missing, the problems, where values came from, and the ids of the edits
inside it. The desk's References tab shows each record as written beside its result, green
(rewritten, nothing missing), red (something only the editor or author can supply) or grey
(already right). The editor accepts, keeps, or writes the reference themselves
(`ReviewState.ref_texts`, which replaces the whole reference). `.bib` edits are decided
there too (ids `B…`); finishing writes `<name>_final.bib` and builds the PDF with it.

A `\bibitem` rewrite is one decision: narrower fixes inside the same reference (a DOI's
form, a page dash) are left out of the edit set, because the rewrite already contains them
and letting them win the overlap used to throw the rewrite away.

## Why references could not be fixed before, and where the limits are now

The earlier engine patched the author's text: about fifty rules each fixed one local
thing, and each fix went through a damage check (`check_rewrite`) that refused anything it
could not account for. That kept references safe, but:

1. **It could not rebuild a reference.** Moving the date before the pages, writing "in
   Proc. IPAC’21" for "Proceedings of IPAC 2021", turning "Phys. Rev. ST Accel. Beams 2,
   114202 (1999)" into "…, vol. 2, p. 114202, 1999": each needs the reference rewritten
   from its fields, which patches cannot do and the damage check often refused.
2. **It had no idea of the 16 kinds**, so it could not say what was missing (a
   conference's place and month, a report's institution).
3. **It did not complete a reference**: refs.jacow.org, the conference list and the DOI
   records were used to check, not to fill the layout.
4. **The model was asked to rewrite whole references**, and an answer such as
   "J. Qiang, …, 2018, (submitted…), 2025" could pass every check.

Measured on NAPAC'25 (2265 references as the authors wrote them, real registries, no
model): 152 (7%) were already exactly in Appendix B's layout. The new engine writes 1760
(78%) complete, with every field Appendix B requires:

| Kind | References | Complete |
|---|---|---|
| journal | 1061 | 94% |
| conference | 563 | 82% |
| online | 135 | 96% |
| arXiv | 66 | 88% |
| report | 123 | 33% |
| conference talk (past, current) | 64 | 52% |
| book / chapter | 66 | 11% |
| thesis | 17 | 18% |
| kind not read by the rules | 124 | — |

What is still missing, and why:

- **Facts no registry has.** A report's number, a book's publisher city (it changes with
  the edition, and most books have no DOI), a laboratory not in the list, a non-JACoW
  conference's place and month when it has no DOI. These are named for the editor;
  filling them would be inventing.
- **References the rules cannot read** (5%): no quotes, a title running into the journal,
  a missing quote mark, two references in one. The local model reads these, and the
  template writes them.
- **Mistakes in the reference itself**: a title that is not the paper's, a wrong year, an
  author list that disagrees with the record. The registry's value is shown; the editor
  decides.

BibTeX, NAPAC'25's 52 biblatex papers (1149 entries), offline: after the fields are set,
874 entries print exactly Appendix B's text when compiled with the JACoW class (80% of the
1093 that compile; one paper's `.bib` does not compile even as submitted).

## Where it is

| Module | Does |
|---|---|
| `src/annexb/categories.py` | the 16 kinds, their required fields, their templates (plain text and LaTeX) |
| `src/annexb/parse.py` | text → fields (masked reading: identifiers, title, authors, kind words, conference, numbers, place, date) |
| `src/annexb/names.py` | author lists in any form → initials and family names |
| `src/annexb/classify.py` | the kind; leftover words to the field the kind has room for |
| `src/annexb/journals.py` | ISO 4 journal names (Annex C, abbrevIso, JabRef, Crossref) |
| `src/annexb/conferences.py` | conference labels, the JACoW conference list, refs.jacow.org |
| `src/annexb/places.py` | countries, states, laboratories' places |
| `src/annexb/complete.py` | the registries (refs.jacow.org, Crossref, DataCite, DOI checks) |
| `src/annexb/styles.py` | APA, Harvard, MLA, Chicago, Vancouver, GB/T 7714, AIP → IEEE's order, for the parser |
| `src/annexb/reader.py` | the local model's reading, checked |
| `src/annexb/engine.py` | the path for one reference; what changed, what is missing |
| `src/annexb/bib.py` | BibTeX entries: read, fields for `jacow.bbx`, the edits, compiling to check |

`src/references.py` (`screen_reference`) is the adapter the Word path, the `\bibitem` path
and the desk's "Check a reference list" page call. `src/refcheck/doi.py` is kept and used
(below); the rest of `src/refcheck` (the patching rules) is no longer on any path.

## DOIs: found, checked, corrected

`src/refcheck/doi.py` runs on every reference; lookups are always on (only the test
suite turns them off).
- **Spelling.** What clings to a DOI is removed first, with no lookup.
- **The author's DOI.** It is looked up in Crossref, then DataCite (JACoW and arXiv), then
  doi.org. A DOI that does not exist is wrong. One that exists is the author's word, and its
  record decides by evidence, not by a loose likeness of titles (two papers of the same
  authors in the same journal share words: "… of an electron bunch moving in an arc of a
  circle" and "… of electrons in a bunch moving in an undulator", whose DOIs an author
  swapped):
  - a year more than one apart, another volume or another first page: wrong;
  - the record's title (85% alike): right, unless the first author is none of the record's
    people and the title is short or only nearly the record's ("Strong consistency of
    least-squares estimates in regression models" by Robbins and Lai is not Le Breton and
    Musiela's paper);
  - a title much like it (70%, or the shorter title within the longer: a title cut short):
    right with the first author among the record's people, wrong without;
  - a title less alike: right only when the first page (and volume) agree as well as the
    first author (a preprint's title); with the author agreeing alone it is doubtful: a
    better DOI found by searching replaces it, and without one it stands, with the record's
    title shown beside the reference;
  - the record naming the book or volume the reference names (a chapter cited with the
    book's DOI) is right.

  The first author is among the record's people however written: "Döbert" and "Doebert",
  "Tomás García" and "Tomás", a letter slipped, the given name written as the family name
  (JACoW's DataCite records name people "Xu,Derong", with no type). A group ("CERN Yellow
  Reports: Monographs", "ATLAS Collaboration"), a record without people, or a piece misread
  as a name ("S. Jeon t al") is not compared. A JACoW DOI's year is not compared: it names
  its edition, and DataCite's year is when the proceedings came out (HB’21's in 2024). A DOI found to be another paper's is taken out with an error
  naming it, also when a looser search offers a possible replacement (the replacement is in
  the message); a DOI found afterwards for the paper (refs.jacow.org, a JACoW DOI) answers
  the error: "DOI corrected: the cited DOI … is another paper's; … from refs.jacow.org".
- **The right DOI.** A wrong or missing DOI is looked for by what the reference says:
  - a JACoW DOI built from the reference's conference and paper ID, taken only when
    DataCite's record of it is this paper (its title, its first author): a paper ID is the
    author's word, mistyped or taken from a wrong link ("…/srf2023/papers/mopmb009.pdf" for
    another paper), and then the editor is told whose paper the ID is and no DOI is added.
    With no title (or an author list read as one, "A. Blednykh et.al"), the reference's first
    author among the record's people, or the record's first author named in the reference,
    is enough;
  - Crossref's bibliographic search;
  - DataCite's search of JACoW's prefix (10.18429), every word of the title (a possessive
    as a prefix: "Fermilab's" → `fermilab*`);
  - when neither finds it: Crossref's search by the title alone around the reference's
    year (a bibliographic query buries a paper with 156 authors), and DataCite's search by
    any word of the title with the first author;
  - with no title: the one paper whose first author is the reference's at its JACoW
    conference (or in its journal's volume and year), or the one whose paper ID is a slip
    from the ID written — offered as a possible DOI, never taken;
  - for a DOI that does not exist (or is another paper's), its **near spellings**, what a
    web search would turn up: a dot left out (`PhysRevSTAB.2114202` →
    `PhysRevSTAB.2.114202`), a digit wrong, dropped or swapped against the reference's own
    volume, page and year, a mistyped prefix (`10.1130/PhysRev…` → `10.1103/…`), a doubled
    dot, a letter O for a zero. At most 24 are asked of doi.org, in parallel, and one is
    taken only if it exists and its record agrees with the reference (the title, or the
    volume and page, or the first author, year and volume or page) and no other near
    spelling fits as well. With nothing in the reference to check against (a bare DOI) the
    only near spelling that exists is offered as a possible DOI, never taken.
  - The volume and page are read after the journal's name with or without a title
    (`Phys. Rev. ST Accel. Beams 2, 114202 (1999)`), so a title-less journal reference can
    be checked too.
- **Taking a DOI.** It is taken only when the record agrees on the title (85%, 95% for short
  titles), the first author (one slip allowed when the title is the record's: "Nagatisev"
  for Nagaitsev), the year (±1), and the volume and first page when both give them (an
  article number is a first page; IEEE records give an article-numbered paper's pages as
  "1-9"). Titles are compared without their markup (MathML, escaped `&lt;formula&gt;`). A
  journal article is never given a conference paper's DOI, nor the reverse (proceedings
  published as a series, AIP Conf. Proc. or J. Phys.: Conf. Ser., are either). A JACoW DOI
  is taken only for the conference and paper ID the reference writes: the same title at
  IPAC’23 and IPAC’24 are two papers, and "IPAC’11, WEPC035" is not IPAC2010-THPE030 (a
  slip in the paper ID is allowed: a letter O for a zero, "MOPLO12"; one character dropped
  or mistyped, "WET3AH25" for WET3AH2; and any paper ID the reference writes counts). A
  conference JACoW never held (IPAC’07, PAC2018, ICALEPCS’16) rejects no record, nor does
  another edition's label when the first page is the record's ("SRF’22, pp. 746–750" for
  the SRF2021 paper on pages 746–750). A JACoW DOI the tool found, or refs.jacow.org gives
  for the title, then corrects the label beside it ("IPAC’07, Busan, Korea" → IPAC’16), and
  the month and a place that was the other edition's give way to the DOI's. When
  refs.jacow.org has the paper, a DOI found for it elsewhere is kept only if its record is
  in the same proceedings (IEEE's PAC’99 volume is; "AIP Conference Proceedings" is not
  LINAC’02). A
  record whose title lacks a name the reference's title gives is another work ("EuPRAXIA
  Conceptual Design Report" for "EuPRAXIA@SPARC_LAB Conceptual Design Report"). Of two records
  that fit, a withdrawal or an erratum is never the paper; the one that agrees with more of
  the reference wins (the article over its preprint report or its reprint as a book
  chapter; JACoW's own DOI for a JACoW conference's paper over a laboratory's copy);
  otherwise, two that fit equally (two editions of a book, or one article registered under
  two DOIs) give no DOI. A preprint (Research Square's) never wins over the published paper,
  unless the reference cites the preprint. A bracket left after a DOI ("…09.013]") is no part
  of it.
- **No answer.** A failed lookup changes nothing.
- **The editor's view.** The card says why the cited DOI was wrong ("does not exist, a typo",
  "another paper's") and where the right one came from. A DOI the formatter's own lookup
  added must pass the same check, or the formatter's rewrite is not used.

Measured on NAPAC'25 with the real registries:

| Case | Result |
|---|---|
| 260 references the editor gave a DOI | 146 the same DOI (56%), 107 none, 7 a different one. Most of those 7 are the editor's slips: a stray `\_`, an unrelated paper, the wrong edition |
| 15 DOIs the editor corrected | 6 corrected to the editor's DOI, 7 flagged as wrong or nonexistent for the editor, 2 missed |
| 150 DOIs author and editor agree on | 147 confirmed; 3 corrected, all real errors both missed (`JACoW-IPAC25-…` does not exist, `JACoW-IPAC2025-…` does) |
| 150 references with no DOI on either side | 43 DOIs added, all in the sample checked correct |

With the looser search added (a possible DOI is always the editor's decision):

| Case | Result |
|---|---|
| 260 references the editor gave a DOI | 146 found + 16 possible = 162 the editor's DOI (62%); 7 possible and 7 found differ; 84 none |
| 15 DOIs the editor corrected | 6 corrected + 3 possible = 9 the editor's DOI; 4 flagged for the editor; 2 missed |
| 150 DOIs author and editor agree on | unchanged: 147 confirmed, 3 real errors corrected |
| 150 references with no DOI on either side | 44 found, 1 possible |

With near spellings, the volume and page read without a title, and Crossref paced (at most
5 requests a second, a "429 Too Many Requests" waited out and asked again):

| Case | Result |
|---|---|
| 260 references the editor gave a DOI | 150 found + 17 possible = 167 the editor's DOI (64%); 5 possible and 7 found differ; 81 none |
| 15 DOIs the editor corrected | unchanged: 9 the editor's DOI |
| 150 DOIs author and editor agree on | unchanged: 147 confirmed, 3 real errors corrected (`PhysRevSTAB.2114202` among them: the editor kept it) |
| 150 references with no DOI on either side | 45 found, 1 possible |

Before pacing, a fast run lost a dozen DOIs to Crossref's 429 answers without saying so.
