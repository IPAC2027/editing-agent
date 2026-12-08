/* Study mode (aiagent study): a finished conference, opened to improve the
   agent. The measurement over the conference on the list, and on each paper
   the editors' version beside the agent's suggestions (src/desk/study.py).

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* "Not made by the editors" is never "wrong": editors are strict about front
   matter and references, and differ from each other in running text. */
const VERDICTS = {
  confirmed:    ["st-good", "Made by the editors too"],
  contradicted: ["st-bad",  "The editors did something else"],
  unconfirmed:  ["st-none", "Not made by the editors"],
};

/* ------------------------------------------------- the conference, measured */
function studyPanel(){
  const box = el("div","card pad study");
  box.style.marginBottom = "18px";
  box.appendChild(el("h2",null,"Measured against the editors"));
  const sc = S.studyScore;
  if(sc===undefined){
    box.appendChild(el("p","sub","Reading the last measurement…"));
    loadStudyScore();
  } else if(!sc){
    box.appendChild(el("p","sub","Not measured yet. Prepare the papers, then measure: every "
      +"suggestion the agent makes is looked for in what the editors changed, paper by paper."));
  } else {
    const t = sc.totals || {};
    box.appendChild(el("p","sub",
      "Measured "+whenText(sc.measured_at)+": "+sc.prepared+" prepared of the "+sc.pairs
      +" papers that have both versions. "+(t["proposals"]||0)+" suggestions — "
      +(t["confirmed by the editors"]||0)+" made by the editors too, "
      +(t["contradicted by the editors"]||0)+" where they did something else with the same "
      +"text, the rest not made (not evidence of an error). The editors made "
      +(t["editorial corrections"]||0)+" corrections; the agent's suggestions explain "
      +(t["of those, explained"]||0)+"."));
    box.appendChild(scoreTable("By part of the paper — editors are not equally strict everywhere",
      ["Part","Strictness","Suggested","Made by editors","Something else","Their corrections","Explained"],
      (sc.zones||[]).map(z=>[z.zone, z.strictness, z.proposals,
        z.confirmed+" ("+Math.round(z.rate*100)+"%)", z.contradicted||"", z.corrections,
        z.explained+" ("+Math.round(z.recall*100)+"%)"]), true));
    box.appendChild(scoreTable("By check",
      ["Part","Check","Tier","Suggested","Made by editors","Something else","Papers","Reading"],
      (sc.checks||[]).map(c=>[c.zone, c.check_id, c.tier, c.proposals,
        c.confirmed+" ("+Math.round(c.rate*100)+"%)", c.contradicted||"", c.papers, c.verdict])));
    const examples = (sc.checks||[]).flatMap(c=>(c.examples||[]).map(e=>[c.check_id, e]));
    if(examples.length) box.appendChild(scoreTable(
      "Where the editors did something else with the same text (the strongest evidence against a rule)",
      ["Check","What happened"], examples));
    box.appendChild(scoreTable("The corrections the editors made most that nothing suggested",
      ["Times","Correction (digits as #)"], (sc.missed||[]).map(m=>[m.times, m.signature])));
    if((sc.failed||[]).length) box.appendChild(el("p","tiny muted",
      sc.failed.length+" paper(s) could not be measured: "+sc.failed.map(f=>f.paper).join(", ")));
  }
  const row = el("div","row"); row.style.marginTop = "10px";
  const running = S.measureJob && !S.measureJob.finished;
  const b = el("button", sc ? null : "primary",
    running ? "Measuring…" : sc ? "Measure again" : "Measure against the editors");
  b.disabled = !!running;
  b.title = "Uses the papers as they are prepared now: prepare them (again) first to "
    + "measure the current version of the agent.";
  b.onclick = startMeasure;
  row.appendChild(b);
  if(running) row.appendChild(el("span","tiny muted",
    (S.measureJob.current||"")+(S.measureJob.total ? " · "+S.measureJob.done+" of "
      +S.measureJob.total : "")));
  box.appendChild(row);
  return box;
}

function scoreTable(title, heads, rows, open){
  const d = el("details","autobox"); d.style.marginTop = "10px";
  if(open) d.open = true;
  d.appendChild(el("summary",null,title+" ("+rows.length+")"));
  const table = el("table","wl study-table");
  const tr = el("tr"); heads.forEach(h=>tr.appendChild(el("th",null,h)));
  const thead = el("thead"); thead.appendChild(tr); table.appendChild(thead);
  const tbody = el("tbody");
  rows.forEach(r=>{ const row = el("tr");
    r.forEach(v=>row.appendChild(el("td",null,v==null?"":String(v)))); tbody.appendChild(row); });
  table.appendChild(tbody);
  d.appendChild(table);
  return d;
}

async function loadStudyScore(){
  try{
    S.studyScore = (await api("/api/study/score")).score || null;
  }catch(err){ S.studyScore = null; toast(err.message, true); }
  if(!S.folder) renderWorklist();
}

async function startMeasure(){
  try{
    S.measureJob = (await api("/api/study/measure", {})).job;
    renderWorklist();
    watchMeasure(S.measureJob.id);
  }catch(err){ toast(err.message, true); }
}

async function watchMeasure(id){
  let job;
  try{ job = await api("/api/job?id="+encodeURIComponent(id)); }
  catch(err){ S.measureJob = null; toast(err.message, true); return; }
  S.measureJob = job;
  if(job.finished){
    S.measureJob = null;
    if(job.errors && job.errors.length) toast(job.errors[0], true);
    else toast("Measured");
    S.studyScore = undefined;
  }
  if(!S.folder) renderWorklist();
  if(!job.finished) setTimeout(()=>watchMeasure(id), 1500);
}

/* ------------------------------------------------- one paper, the editors' way */
function editorsBadge(){
  const C = S.compare && S.compare.folder===S.folder ? S.compare.data : null;
  if(!C || !C.available || !C.counts) return null;
  return C.counts.contradicted ? [String(C.counts.contradicted), "attn"] : null;
}

async function loadCompare(){
  const folder = S.folder;
  try{
    const data = await api("/api/study/compare?folder="+encodeURIComponent(folder));
    S.compare = {folder, data};
    if(S.folder===folder) renderPaper();
  }catch(err){ toast(err.message, true); }
}

function tabEditors(host){
  const C = S.compare && S.compare.folder===S.folder ? S.compare.data : null;
  if(!C){
    host.appendChild(el("div","empty","Comparing with the editors' version…"));
    loadCompare();
    return;
  }
  const card = el("div","card pad");
  const lead = el("p","sub");
  if(C.available && C.counts){
    const c = C.counts;
    lead.textContent = (c.confirmed+c.contradicted+c.unconfirmed)+" suggestions from the agent: "
      +c.confirmed+" made by the editors too, "+c.contradicted+" where they did something else "
      +"with the same text, "+c.unconfirmed+" not made. The editors made "+c.editors_changes
      +" corrections"+(C.editor ? " ("+C.editor+")" : "")+"; the agent's suggestions explain "
      +c.explained+".";
  } else {
    lead.textContent = C.note || "There is no editors' version to compare with.";
  }
  card.appendChild(lead);
  if(C.editors_pdf){
    const b = el("button",null,"Show the editors' PDF beside the source");
    b.onclick = () => { S.tab = "body"; S.side = "pdf"; S.pdfName = "@editors/"+C.editors_pdf;
                        renderPaper(); };
    card.appendChild(b);
  }
  card.appendChild(tagCompare(C.editors_tags||[], C.tool_tags||[]));
  host.appendChild(card);
  if(!C.available) return;

  const pick = S.compareShow || "all";
  const filters = el("div","filters");
  [["all","All suggestions"],["confirmed","Made by the editors too"],
   ["contradicted","Something else"],["unconfirmed","Not made"]].forEach(([key,label])=>{
    const n = key==="all" ? C.suggestions.length : C.suggestions.filter(s=>s.verdict===key).length;
    const b = el("button",null,label+" ("+n+")");
    b.setAttribute("aria-pressed", pick===key ? "true" : "false");
    b.onclick = () => { S.compareShow = key; renderPaper(); };
    filters.appendChild(b);
  });
  host.appendChild(filters);
  const list = el("div","card");
  C.suggestions.filter(s=>pick==="all" || s.verdict===pick).forEach(s=>{
    const item = el("div","item");
    const top = el("div","item-top");
    const v = VERDICTS[s.verdict] || VERDICTS.unconfirmed;
    top.appendChild(el("span","pill "+v[0], v[1]));
    top.appendChild(el("span","checkid",s.check_id));
    top.appendChild(el("span","where",s.zone));
    item.appendChild(top);
    item.appendChild(beforeAfter(s.before, s.after,
      s.verdict==="contradicted" ? "The editors put: "+(s.editors_did||"(removed)") : ""));
    list.appendChild(item);
  });
  if(!list.childNodes.length) list.appendChild(el("div","empty","None."));
  host.appendChild(list);

  host.appendChild(el("h2",null,"What the editors changed that nothing suggested ("
    + C.missed.length+")"));
  const missed = el("div","card");
  C.missed.forEach(m=>{
    const item = el("div","item");
    item.appendChild(el("span","where",m.zone));
    item.appendChild(beforeAfter(m.before, m.after, m.context ? "In: …"+m.context+"…" : ""));
    missed.appendChild(item);
  });
  if(!C.missed.length) missed.appendChild(el("div","empty","Nothing: every correction the "
    +"editors made was suggested."));
  host.appendChild(missed);
}

function beforeAfter(before, after, note){
  const ba = el("div","ba");
  const was = el("div","was"); was.appendChild(el("span","lab","Before"));
  was.appendChild(document.createTextNode(before || "(nothing)"));
  const now = el("div","now"); now.appendChild(el("span","lab","After"));
  now.appendChild(document.createTextNode(after || "(removed)"));
  ba.appendChild(was); ba.appendChild(now);
  if(!note) return ba;
  const wrap = el("div");
  wrap.appendChild(ba);
  wrap.appendChild(el("p","tiny muted",note));
  return wrap;
}

function tagCompare(editors, tool){
  const box = el("div","row"); box.style.marginTop = "10px"; box.style.flexWrap = "wrap";
  box.appendChild(el("span","tiny muted","Tags — "));
  const all = [...new Set(editors.concat(tool))].sort();
  if(!all.length){ box.appendChild(el("span","tiny muted","none on either side")); return box; }
  all.forEach(t=>{
    const both = editors.includes(t) && tool.includes(t);
    const pill = el("span","pill "+(both ? "st-good" : editors.includes(t) ? "st-warn" : "st-none"),
      t + (both ? " ✓" : editors.includes(t) ? " (editors only)" : " (agent only)"));
    pill.title = both ? "The editors gave this tag, and the agent would propose it"
      : editors.includes(t) ? "The editors gave this tag; nothing the agent found points to it"
      : "The agent would propose this tag; the editors did not give it";
    box.appendChild(pill);
  });
  return box;
}
