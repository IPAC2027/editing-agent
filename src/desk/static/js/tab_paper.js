/* Tab 3: the paper. The three columns, the source pane's navigation, editing a
   line, the review list and the PDF.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ---------------------------------------------------- tab 3: the paper */
/* Laid out like an online LaTeX editor: the file tree on the left (the
   editing version, which is the working folder, and the paper as the author
   submitted it), the source in the middle with every suggestion where it is,
   and on the right the list of changes to review or the PDF. Click a line to
   edit it; click a suggestion to decide it. */
function tabBody(host){
  const B = S.paper.body;
  if(!B || !B.editable){ wordBody(host); return; }
  const T = S.paper.tree;
  const withTree = !!T && S.showTree;

  const ol = el("div","ol"+(withTree ? " with-tree" : ""));
  if(withTree) ol.appendChild(treePane(T));
  const left = el("div","ol-src");
  if(S.file) fileSource(left); else mainSource(left, B);
  ol.appendChild(left);

  const side = el("div","ol-side");
  const st = el("div","side-tabs");
  const und = bodyDecisions().filter(d=>d.decision==="undecided").length;
  [["review","Review"+(und?" ("+und+")":"")],["pdf","PDF"]].forEach(([key,label])=>{
    const b = el("button",null,label);
    b.setAttribute("aria-selected", (S.side||"review")===key ? "true" : "false");
    b.onclick = () => { S.side = key; renderPaper(); };
    st.appendChild(b);
  });
  side.appendChild(st);
  const sb = el("div","side-body"+((S.side||"review")==="pdf" ? " pdf" : ""));
  side.appendChild(sb);
  ol.appendChild(side);
  host.appendChild(ol);
  if((S.side||"review")==="pdf") pdfPane(sb); else reviewPane(sb);
  requestAnimationFrame(fitPanes);
}

/* The button that shows or hides the file tree. */
function treeToggle(){
  const b = el("button",null,"Files");
  b.setAttribute("aria-pressed", S.showTree ? "true" : "false");
  b.title = S.showTree ? "Hide the file tree" : "Show the file tree: the editing version and the "
    + "paper as submitted";
  b.onclick = () => { S.showTree = !S.showTree;
    try{ localStorage.setItem("desk.showTree", S.showTree ? "1" : "0"); }catch(_){}
    renderPaper(); };
  return b;
}

/* The paper's main .tex, in the editing version, with its suggestions. */
function mainSource(left, B){
  const tools = el("div","srctools");
  if(S.paper.tree) tools.appendChild(treeToggle());
  // The title, the authors… and every section, in one menu: the source
  // column is narrower beside the file tree.
  if((B.jumps||[]).length || (B.sections||[]).length){
    const sel = el("select","secsel");
    const first = el("option",null,"Go to…"); first.value=""; sel.appendChild(first);
    [["Parts", B.jumps||[]], ["Sections", B.sections||[]]].forEach(([label, items])=>{
      if(!items.length) return;
      const g = el("optgroup"); g.label = label;
      items.forEach(j=>{ const o = el("option",null,j.label); o.value = j.line; g.appendChild(o); });
      sel.appendChild(g);
    });
    sel.onchange = () => { if(sel.value) scrollToLine(+sel.value, true); sel.value=""; };
    tools.appendChild(sel);
  }
  const onlyChanged = el("button",null,"Only changed lines");
  onlyChanged.setAttribute("aria-pressed", S.onlyChanged ? "true" : "false");
  onlyChanged.onclick = () => { S.onlyChanged = !S.onlyChanged; renderPaper(); };
  tools.appendChild(onlyChanged);
  const find = el("input"); find.type="text"; find.placeholder = "Find in the source…";
  find.value = S.find || "";
  find.oninput = () => { S.find = find.value; markFind(true); };
  tools.appendChild(find);
  left.appendChild(tools);

  const box = el("div","src ol-box"); box.id = "srcbox";
  const hl = {math:false};
  const pieces = suggestionPieces(B.lines);
  B.lines.forEach(line=>{
    const node = srcLine(line, hl, pieces);
    if(S.onlyChanged && !node.classList.contains("changed") && !node.classList.contains("mine")
       && !node.classList.contains("pending")) node.hidden = true;
    box.appendChild(node);
  });
  box.onscroll = () => { S.srcScroll = box.scrollTop; };
  left.appendChild(box);
  const legend = el("p","tiny muted legend");
  legend.innerHTML = '<span class="lgx und"><del>red</del><ins>green</ins></span> a suggestion '
    + 'to decide · <span class="lgx ok">green</span> corrected · <span class="lgx own">orange</span> '
    + 'yours · click a suggestion to decide it, any other text to edit its line';
  left.appendChild(legend);

  requestAnimationFrame(()=>{
    if(S.find) markFind(false);
    if(S.srcScroll!=null && S.srcFolder===S.folder){ box.scrollTop = S.srcScroll; }
    else {
      S.srcFolder = S.folder;
      const first = B.lines.find(l=>l.segs.some(s=>s.state==="undecided" && s.scope==="body"))
        || B.lines.find(l=>l.segs.some(s=>s.id));
      if(first) scrollToLine(first.n, false);
    }
  });
}

/* Scroll the source pane so line *n* sits a third of the way down it. Measured
   inside the pane (offsetTop would count from the page, and overshoot by
   everything above the pane). */
function scrollToLine(n, flash){
  const box = $("#srcbox"); if(!box) return;
  const node = box.querySelector('.srcline[data-n="'+n+'"]');
  if(!node) return;
  if(node.hidden){ S.onlyChanged = false; renderPaper(); return scrollToLine(n, flash); }
  const inside = node.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
  const top = Math.max(0, inside - box.clientHeight/3);
  box.scrollTo({top, behavior: flash ? "smooth" : "auto"});
  S.srcScroll = top;
  if(flash){
    box.querySelectorAll(".srcline.flash").forEach(x=>x.classList.remove("flash"));
    void node.offsetWidth; node.classList.add("flash");
  }
}

/* Mark one edit in the source (and only that one). */
function markEdit(id){
  document.querySelectorAll(".sg.focus").forEach(x=>x.classList.remove("focus"));
  if(id) document.querySelectorAll('.sg[data-id="'+id+'"]').forEach(x=>x.classList.add("focus"));
}

function lineOfEdit(id){
  const B = S.paper.body; if(!B || !B.lines) return null;
  const line = B.lines.find(l=>l.segs.some(s=>s.id===id));
  return line ? line.n : null;
}

function jumpToOrigLine(orig){
  const B = S.paper.body; if(!B || !B.lines) return;
  if(S.file){ backToMain(); }
  const line = B.lines.find(l=>l.orig>=orig) || B.lines[B.lines.length-1];
  if(line) scrollToLine(line.n, true);
}

/* Go to an edit in the source: the line that shows it now, or, when your own
   change to that line replaced it, the line where it was. */
function goToEdit(id, origLine){
  if(S.tab!=="body" || S.file){ S.tab = "body"; S.file = null; S.fileView = null; renderPaper(); }
  requestAnimationFrame(()=>{
    const n = lineOfEdit(id);
    if(n){ scrollToLine(n, true); markEdit(id); }
    else if(origLine) jumpToOrigLine(origLine);
  });
}

function showInSource(id, origLine){
  const b = el("button","plain","show in source");
  b.onclick = () => goToEdit(id, origLine);
  return b;
}

/* "line N" on a card: the line as the source pane numbers it, clickable. */
const inSource = (card) => (card.scope==="body" || card.scope==="title")
  && S.paper.body && S.paper.body.editable;

function whereLabel(card){
  const n = inSource(card) ? lineOfEdit(card.id) : null;
  const label = n ? "line "+n : (card.line_label || "");
  if(!label) return null;
  const node = el("span","where",label);
  if(inSource(card)){
    node.classList.add("link"); node.title = "Show it in the source";
    node.onclick = () => goToEdit(card.id, card.line);
  }
  return node;
}

function focusSuggestion(id){
  const list = bodyDecisions();
  const i = list.findIndex(d=>d.id===id);
  if(i>=0){ S.cursor = i; S.side = "review"; S.showDecided = S.showDecided || list[i].decision!=="undecided"; }
  else { S.side = "review"; S.showApplied = true; }
  renderPaper();
  requestAnimationFrame(()=>{
    const node = document.querySelector('.side-body .item[data-id="'+id+'"]');
    scrollWithin(node, true);
    markEdit(id);
  });
}

function markFind(scroll){
  const box = $("#srcbox"); if(!box) return;
  const q = (S.find||"").trim().toLowerCase();
  let first = null;
  box.querySelectorAll(".srcline").forEach(node=>{
    const hit = q && node.querySelector(".tx").textContent.toLowerCase().includes(q);
    node.classList.toggle("hit", !!hit);
    if(hit && !first) first = node;
  });
  if(first && scroll) scrollToLine(first.dataset.n, false);
}

function openLineEditor(row, line, file){
  if(row.nextSibling && row.nextSibling.classList
     && row.nextSibling.classList.contains("srcedit")) return;
  const box = el("div","srcedit");
  const ta = el("textarea"); ta.value = line.text;
  ta.spellcheck = false;
  box.appendChild(ta);
  if(line.segs.some(s=>s.state==="undecided")){
    box.appendChild(el("p","tiny muted","This line has a suggestion still to decide. You are "
      +"editing it as the author wrote it; decide the suggestion first if you want to build on it."));
  }
  const nt = el("input"); nt.type="text";
  nt.placeholder = "Why (optional) — goes into your review record";
  nt.style.marginTop="8px";
  box.appendChild(nt);
  const acts = el("div","row"); acts.style.marginTop="9px";
  const save = el("button","primary","Save this line");
  save.onclick = async () => {
    if(ta.value === line.text){ toast("That line is unchanged", true); return; }
    try{
      const res = await api("/api/my-edit",{folder:S.folder,line:line.n,
        before:line.text, after:ta.value, note:nt.value, file:file||""});
      S.paper = res.paper; toast("Line saved");
      if(file) await loadFileView(); else renderPaper();
    }catch(err){ toast(err.message,true); }
  };
  const cancel = el("button",null,"Cancel");
  cancel.onclick = () => box.remove();
  acts.appendChild(save); acts.appendChild(cancel);
  if(line.mine){
    const undo = el("button","plain","Undo my change to this line");
    undo.onclick = async () => {
      try{ S.paper = await api("/api/my-edit/delete",{folder:S.folder,id:line.mine});
           toast("Undone"); if(file) await loadFileView(); else renderPaper(); }
      catch(err){ toast(err.message,true); }
    };
    acts.appendChild(undo);
  }
  box.appendChild(acts);
  ta.addEventListener("keydown", (e)=>{
    if(e.key==="Enter" && !e.shiftKey){ e.preventDefault(); save.click(); }
    if(e.key==="Escape"){ e.preventDefault(); box.remove(); }
  });
  row.after(box);
  ta.focus();
}

/* The review panel: suggestions to decide, then what is decided, what was
   corrected automatically, the problems, and your own changes. */
/* The grammar check. The local model reads the paper paragraph by paragraph,
   about half a minute each, so it is asked for per paper rather than run while
   papers are prepared; its fixes join the suggestions below, for the editor
   to decide like any other. */
function grammarBox(host){
  const G = S.paper.grammar;
  // A LaTeX paper's source on the desk, or a Word paper (corrected in place).
  if(!G || !S.paper.body || !(S.paper.body.editable || S.paper.kind==="word")) return;
  const box = el("div","bulk grammar");
  const say = el("span","lab");
  box.appendChild(say);
  if(G.job && !G.job.finished){
    say.textContent = grammarProgress(G.job);
    watchGrammar(G.job.id, say);
  } else if(!G.available){
    say.textContent = "Grammar check: it needs the local model. Start the desk with --llm "
      + "while Ollama is running.";
  } else {
    const n = G.shown != null ? G.shown : (G.kept || 0);
    if(G.stale) say.textContent = "Grammar was checked on an earlier version of the source, "
      + "so its suggestions are not shown. Check it again.";
    else if(G.checked_at) say.textContent = "Grammar checked by the local model on "
      + whenText(G.checked_at) + ": " + n + " suggestion" + (n===1 ? "" : "s")
      + (G.errors ? " (" + G.errors + " paragraph" + (G.errors===1 ? "" : "s")
         + " not answered)" : "") + ".";
    else say.textContent = "Grammar: the local model can read this paper for slips, about "
      + "half a minute a paragraph. What it finds becomes suggestions you decide.";
    const b = el("button", null, G.checked_at && !G.stale ? "Check again" : "Check grammar");
    b.onclick = startGrammar;
    box.appendChild(b);
  }
  host.appendChild(box);
}

function grammarProgress(job){
  const mins = Math.floor((job.elapsed || 0) / 60);
  return "Checking grammar with the local model: " + (job.current || "starting")
    + (mins ? ", " + mins + " min so far" : "") + ". You can go on working meanwhile.";
}

async function startGrammar(){
  try{
    const res = await api("/api/grammar", {folder:S.folder});
    S.paper.grammar = Object.assign({}, S.paper.grammar, {job: res.job});
    renderPaper();
  }catch(err){ toast(err.message, true); }
}

/* Follows a grammar check without redrawing the page, since the editor may be
   in the middle of a line, and reloads the paper once it is done. */
function watchGrammar(id, say){
  S.grammarSay = say;
  if(S.grammarWatch === id) return;
  S.grammarWatch = id;
  const folder = S.folder;
  const tick = async () => {
    let job;
    try{ job = await api("/api/job?id="+encodeURIComponent(id)); }
    catch(_){ S.grammarWatch = null; return; }
    if(S.folder !== folder){ S.grammarWatch = null; return; }
    if(!job.finished && !job.missing){
      if(S.grammarSay && S.grammarSay.isConnected) S.grammarSay.textContent = grammarProgress(job);
      setTimeout(tick, 3000); return;
    }
    S.grammarWatch = null;
    try{
      const fresh = await api("/api/paper?folder="+encodeURIComponent(folder));
      if(S.folder !== folder) return;
      S.paper = fresh;
      const n = (fresh.grammar || {}).shown || 0;
      if((job.errors || []).length) toast(job.errors[0], true);
      else toast("Grammar checked: " + n + " suggestion" + (n===1 ? "" : "s"));
      renderPaper();
    }catch(err){ toast(err.message, true); }
  };
  setTimeout(tick, 3000);
}

function reviewPane(host){
  const p = S.paper;
  const list = bodyDecisions();
  const undecided = list.filter(d=>d.decision==="undecided");
  grammarBox(host);

  if(list.length){
    const hint = el("div","keyhint");
    hint.innerHTML = '<kbd>a</kbd> accept · <kbd>r</kbd> keep as submitted '
      + '· <kbd>j</kbd>/<kbd>k</kbd> move · <kbd>n</kbd> note';
    host.appendChild(hint);
  }
  const kinds = new Map();
  undecided.forEach(d=>{
    if(!kinds.has(d.check_id)) kinds.set(d.check_id, {heading:d.heading, ids:[]});
    kinds.get(d.check_id).ids.push(d.id);
  });
  const repeated = [...kinds.values()].filter(k=>k.ids.length>1);
  if(repeated.length){
    const bulk = el("div","bulk");
    bulk.appendChild(el("span","lab","Same kind of change, more than once:"));
    repeated.forEach(k=>{
      const yes = el("button","yes","Accept all "+k.ids.length+" · "+k.heading.toLowerCase());
      yes.onclick = () => decideMany(k.ids,"accepted");
      const no = el("button","no","Keep all as submitted");
      no.onclick = () => decideMany(k.ids,"rejected");
      bulk.appendChild(yes); bulk.appendChild(no);
    });
    host.appendChild(bulk);
  }

  const g = el("div","group");
  g.appendChild(el("h2",null, undecided.length ? "To decide ("+undecided.length+")" : "Nothing left to decide"));
  if(!undecided.length) g.appendChild(el("p",null, list.length
    ? "Every suggestion in the body is decided. You can change any of them below."
    : "The agent has no suggestion for the body of this paper. Corrections it made on its "
      +"own are below, and you can edit any line of the source."));
  list.forEach((d,i)=>{ if(d.decision==="undecided") g.appendChild(decisionCard(d,i)); });
  host.appendChild(g);

  const decided = list.filter(d=>d.decision!=="undecided");
  if(decided.length){
    const det = el("details","autobox");
    det.open = !!S.showDecided;
    det.ontoggle = () => { S.showDecided = det.open; };
    const sum = el("summary"); sum.appendChild(el("b",null,"Decided ("+decided.length+")"));
    det.appendChild(sum);
    const inner = el("div","inner");
    list.forEach((d,i)=>{ if(d.decision!=="undecided") inner.appendChild(decisionCard(d,i)); });
    det.appendChild(inner);
    host.appendChild(det);
  }

  const applied = p.applied.filter(a=>a.scope==="body");
  if(applied.length){
    const back = applied.filter(a=>a.decision==="reverted").length;
    const det = el("details","autobox");
    det.open = !!S.showApplied || back>0;
    det.ontoggle = () => { S.showApplied = det.open; };
    const sum = el("summary");
    sum.appendChild(el("b",null,(applied.length-back)+" corrected automatically"));
    sum.appendChild(el("span","sub2", back ? back+" put back" : "open to check or undo"));
    det.appendChild(sum);
    const inner = el("div","inner");
    applied.forEach(a=>inner.appendChild(appliedCard(a)));
    det.appendChild(inner);
    host.appendChild(det);
  }

  const problems = p.findings.filter(f=>f.scope==="body");
  if(problems.length) findingGroups(host, problems);

  if(p.my_edits.length){
    const g3 = el("div","group");
    g3.appendChild(el("h2",null,"Lines you changed ("+p.my_edits.length+")"));
    p.my_edits.forEach(m=>{
      const item = el("div","item");
      const top = el("div","item-top");
      top.appendChild(el("h3",null,"Line "+m.line+(m.file ? " of "+m.file : "")));
      item.appendChild(top);
      const ba = el("div","ba");
      const was = el("div","was"); was.appendChild(el("span","lab","Was"));
      was.appendChild(document.createTextNode(m.before));
      const now = el("div","now"); now.appendChild(el("span","lab","You wrote"));
      now.appendChild(document.createTextNode(m.after));
      ba.appendChild(was); ba.appendChild(now); item.appendChild(ba);
      const acts = el("div","acts");
      const del = el("button","plain","undo this change");
      del.onclick = async () => {
        try{ S.paper = await api("/api/my-edit/delete",{folder:S.folder,id:m.id});
          toast("Undone"); if(S.file) await loadFileView(); else renderPaper(); }
        catch(err){ toast(err.message,true); }
      };
      acts.appendChild(del);
      const show = el("button","plain","show in source");
      show.onclick = () => {
        if(m.file){ S.fileMine = m.id; openTreeFile("editing", {path:m.file}); return; }
        if(S.file){ S.file = null; S.fileView = null; renderPaper(); }
        const L = (S.paper.body.lines||[]).find(l=>l.mine===m.id);
        scrollToLine(L ? L.n : m.line, true);
      };
      acts.appendChild(show);
      item.appendChild(acts);
      g3.appendChild(item);
    });
    host.appendChild(g3);
  }
}

/* The PDF beside the source, and a button to compile the paper as it stands. */
function pdfPane(host){
  const P = S.paper.pdf || {choices:[]};
  const bar = el("div","pdfbar");
  if(P.choices.length){
    const sel = el("select");
    P.choices.forEach(c=>{
      const o = el("option",null,c.label+(c.at ? " · "+whenText(c.at) : ""));
      o.value = c.name; sel.appendChild(o);
    });
    if(!P.choices.some(c=>c.name===S.pdfName)) S.pdfName = P.choices[0].name;
    sel.value = S.pdfName;
    sel.onchange = () => { S.pdfName = sel.value; renderPaper(); };
    bar.appendChild(sel);
  }
  if(P.can_compile){
    const b = el("button","primary", S.compiling ? "Compiling…" : "Recompile");
    b.disabled = !!S.compiling;
    b.title = "Compile the editing version (Editing_Files) as it stands now: your decisions, "
      + "your wording, your lines.";
    b.onclick = recompile;
    bar.appendChild(b);
    if(S.compiling) bar.appendChild(el("span","spin"));
  }
  host.appendChild(bar);
  if(S.compileError){
    const e = el("div","held other"); e.style.margin="8px";
    e.appendChild(el("b",null,"Not compiled."));
    e.appendChild(el("span",null,S.compileError));
    host.appendChild(e);
  }
  const choice = P.choices.find(c=>c.name===S.pdfName);
  if(!choice){
    const e = el("div","empty"); e.style.margin="12px";
    e.appendChild(el("b",null,"No PDF yet"));
    e.appendChild(el("div",null, P.can_compile ? "Press Recompile to see the paper as it stands."
      : "There is no PDF for this paper."));
    host.appendChild(e);
    return;
  }
  const frame = el("iframe","pdfframe");
  frame.title = choice.label;
  frame.src = "/file?folder="+encodeURIComponent(S.folder)+"&name="+encodeURIComponent(choice.name)
    + "&t="+encodeURIComponent(choice.at||"");
  host.appendChild(frame);
}

async function recompile(){
  try{
    S.compiling = true; S.compileError = ""; renderPaper();
    const res = await api("/api/compile",{folder:S.folder});
    const id = res.job.id, folder = S.folder;
    const wait = async () => {
      let job;
      try{ job = await api("/api/job?id="+encodeURIComponent(id)); }
      catch(err){ S.compiling = false; toast(err.message,true); return; }
      if(!job.finished){ setTimeout(wait, 1500); return; }
      if(S.folder!==folder){ S.compiling = false; return; }
      S.compiling = false;
      S.compileError = (job.errors||[])[0] || "";
      S.paper = await api("/api/paper?folder="+encodeURIComponent(folder));
      if(!S.compileError){ S.pdfName = (S.paper.pdf.choices[0]||{}).name || ""; toast("Compiled"); }
      renderPaper();
    };
    setTimeout(wait, 1500);
  }catch(err){ S.compiling = false; toast(err.message, true); renderPaper(); }
}

/* A Word paper's text is edited in Word: the changes are listed beside the
   author's PDF. */
function wordBody(host){
  const note = el("p","sub"); note.textContent = (S.paper.source||{}).note || "";
  host.appendChild(note);
  const ol = el("div","ol");
  const left = el("div","ol-side solo"); const lb = el("div","side-body"); left.appendChild(lb);
  reviewPane(lb);
  const right = el("div","ol-side"); const rb = el("div","side-body pdf"); right.appendChild(rb);
  pdfPane(rb);
  ol.appendChild(left); ol.appendChild(right);
  host.appendChild(ol);
  requestAnimationFrame(fitPanes);
}
