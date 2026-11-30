/* The list of papers: filters, where each paper is in the work (shared with
   the managing page), and preparing papers again.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ------------------------------------------------------------- worklist */
const FILTERS = [
  ["all","All papers"], ["todo","Still to do"], ["new","Not started"],
  ["in_review","In progress"], ["aside","Set aside"], ["done","Finished"],
];

/* Who holds each paper in Indico; shown only for a conference pulled from it. */
const WHOSE = [
  ["any","Everyone's"], ["you","Yours"], ["nobody","Not taken"],
  ["other","Taken by others"],
];

function matchesStatus(p, f=S.filter){
  if(f==="all") return true;
  // A paper set aside for the author is not "to do" until the wait is over.
  if(f==="todo") return p.status!=="done" && !(p.hold && !p.hold.over);
  if(f==="aside") return !!p.hold;
  return p.status===f;
}

function matchesWhose(p, w=S.whose){
  return w==="any" || (p.indico && p.indico.holder===w);
}

function matchesFilter(p){ return matchesStatus(p) && matchesWhose(p); }

const theirs = (p) => !!(p && p.indico && p.indico.holder==="other");

function whenText(iso){
  if(!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"});
}

/* The author/title verdict as a pill: a tick when the check is done. */
function verdictPill(ta, short){
  const passed = ta.status==="match" || ta.status==="done";
  const text = ta.status==="waiting" && ta.deadline && short
    ? "Waiting until "+whenText(ta.deadline) : ta.status_word;
  return el("span","pill ta-"+ta.status, (passed ? "✓ " : "")+text);
}

function heldNotice(ind){
  // An editor working from the chief's desk never deals with Indico: the
  // chief's desk keeps it in step.
  if(!ind || S.pool) return null;
  const box = el("div","held "+ind.holder);
  box.appendChild(el("b",null,
    ind.holder==="you" ? "This paper is yours in Indico."
    : ind.holder==="other" ? ind.editor+" has this paper in Indico."
    : "No editor has taken this paper in Indico yet."));
  if(S.pool && ind.holder!=="you"){
    // Joined to the chief's desk: taking the paper there reserved it among
    // the editors, but nothing is written to Indico.
    if(ind.holder==="nobody") box.firstChild.textContent =
      "Indico does not show an editor for this paper yet.";
    box.appendChild(el("span",null, ind.holder==="nobody"
      ? "Taking it here reserves it among the editors on the chief editor's desk; "
        +"the desk does not write to Indico. Assign yourself in Indico too (Open in "
        +"Indico ↗), or ask the chief editor to."
      : "The chief editor's desk gave it to you here. Check with the chief editor "
        +"which of you answers the author."));
  } else if(ind.holder==="other"){
    box.appendChild(el("span",null,"Your work here is not sent to Indico. Check "
      +"with them before you spend time on it."));
    if(!S.papers.some(x=>x.indico && x.indico.holder==="you"))
      box.appendChild(el("span",null,"If that is you, type your name at the top "
        +"exactly as Indico shows it."));
  } else if(ind.holder==="nobody"){
    box.appendChild(el("span",null,"Take it in Indico before you start, so nobody "
      +"else works on it too."));
  }
  box.appendChild(el("span","tiny muted",
    (ind.source==="indico" ? "Checked with Indico " : "As recorded when the papers were pulled, ")
    + whenText(ind.as_of)));
  if(ind.url){
    const a = el("a",null,"Open in Indico ↗");
    a.href = ind.url; a.target = "_blank"; a.rel = "noopener noreferrer";
    box.appendChild(a);
  }
  return box;
}

async function checkIndico(btn){
  btn.disabled = true; btn.textContent = "Checking Indico…";
  try{
    const res = await api("/api/indico-refresh", {});
    await loadWorklist();
    const n = (h) => S.papers.filter(p=>p.indico && p.indico.holder===h).length;
    toast("Checked Indico: "+n("you")+" yours, "+n("nobody")+" not taken yet"
      + (res.authors ? "; authors read for "+res.authors+" papers" : ""));
    if(res.authors_error) toast(res.authors_error, true);
  }catch(err){ toast(err.message, true); }
  renderWorklist();
}

/* --------------------------------------------- where a paper is in the work */
/* Shared by the editors' list and the managing page. Each returns
   [word, kind, detail] for stageCell; kind picks the pill's colour. */
function stageCell(state){
  const [word, kind, detail] = state;
  const td = el("td");
  td.appendChild(el("span","pill st-"+(kind||"none"), word));
  if(detail){ const d = el("span","cell-sub",detail); d.title = detail; td.appendChild(d); }
  return td;
}

function editedState(p){
  const by = p.editor ? "by "+p.editor : "";
  const claim = p.claim;
  if(p.stage==="unprepared" || p.prepared===false || p.screened===false)
    return ["—","none",""];
  if(claim && claim.mode!=="qa")
    return ["Editing","info",(claim.mine||claim.state==="mine") ? "you" : claim.who];
  if(p.stage==="to_reedit") return ["Re-edit needed","bad",by];
  if(p.stage==="waiting_author") return ["Sent back to author","warn",by];
  if(p.stage==="to_qa" || p.stage==="qa_passed") return ["Edited","good",by];
  if(p.status==="in_review") return ["Started, not finished","info",by];
  return ["Not yet","none",""];
}

function qaState(p){
  const qa = p.qa || {};
  const claim = p.claim;
  const by = (qa.by ? qa.by : "")+(qa.at ? (qa.by ? ", " : "")+whenText(qa.at) : "");
  if(claim && claim.mode==="qa")
    return ["In QA","info",(claim.mine||claim.state==="mine") ? "you" : claim.who];
  if(p.stage==="qa_passed") return ["Passed","good",by];
  if(p.stage==="to_reedit" || qa.status==="failed")
    return ["Failed","bad",(qa.by ? qa.by+": " : "")+(qa.note||"")];
  if(p.stage==="to_qa") return ["Not yet","warn", qa.rounds ? "after a re-edit" : ""];
  return ["—","none",""];
}

function duration(seconds){
  seconds = Math.max(0, seconds|0);
  const m = Math.floor(seconds/60), s = seconds%60;
  return m ? m+" min "+String(s).padStart(2,"0")+" s" : s+" s";
}

/* What a running job is doing, how far it has got, and how long it has taken:
   a grey button alone told the editor nothing. */
function jobBox(job){
  const box = el("div","card pad job"); box.style.marginBottom="18px";
  const r = el("div","row");
  r.appendChild(el("span","spin"));
  const line = el("b",null,(job.step ? job.step+" · " : "")+job.label
    + (job.total ? " — "+job.done+" of "+job.total : ""));
  r.appendChild(line);
  box.appendChild(r);
  if(job.total){
    const bar = el("div","bar"); const fill = el("span");
    fill.style.width = Math.round(job.done/job.total*100)+"%";
    bar.appendChild(fill); bar.style.margin="10px 0 6px"; box.appendChild(bar);
  }
  const facts = [];
  if(job.current) facts.push("now: "+job.current
    + (job.current_elapsed!=null ? " ("+duration(job.current_elapsed)+")" : ""));
  if(job.elapsed!=null) facts.push("running for "+duration(job.elapsed));
  if(facts.length) box.appendChild(el("div","muted",facts.join(" · ")));
  if(/^Preparing/.test(job.label)){
    box.appendChild(el("p","sub","Preparing reads each paper once: it checks the "
      +"formatting and looks every reference up online (Crossref, DataCite, arXiv), "
      +"which takes most of the time — a paper with many references can take a few "
      +"minutes. You can open papers that are already prepared meanwhile."));
  }
  if(job.errors && job.errors.length){
    const d = el("details"); d.style.marginTop="8px";
    d.appendChild(el("summary","bad-text",job.errors.length+" problem"
      +(job.errors.length===1?"":"s")+" so far"));
    job.errors.slice(0,20).forEach(e=>d.appendChild(el("div","muted",e)));
    box.appendChild(d);
  }
  return box;
}

function renderWorklist(){
  const host = $("#viewWorklist");
  host.innerHTML = "";
  $("#viewPaper").hidden = true; host.hidden = false;
  $("#footbar").hidden = true;

  const done  = S.papers.filter(p=>S.chief ? p.stage==="qa_passed" : p.status==="done").length;
  const total = S.papers.length;
  const unprepared = S.papers.filter(p=>!p.screened).length;

  const head = el("div","wl-head");
  const left = el("div"); left.style.flex="1 1 300px";
  left.appendChild(el("h1", null, S.chief ? "Managing the conference" : "Papers to review"));
  left.appendChild(el("p","sub",
    S.chief ? (total ? "Download and prepare the papers, and follow the editors' work. "
                       +"Papers are not edited here: Edit papers opens your own "
                       +"editing desk, which takes papers like any editor's."
                     : "Nothing downloaded yet: the papers come from Indico, below.")
    : S.pool ? (total ? "The papers you have taken, copied to this computer. Your work "
                      +"is sent to the chief editor's desk as you go."
                    : "You have not taken a paper yet: take one from the chief "
                      +"editor's list below.")
    : total ? "Open a paper to work through it. Your place is kept as you go."
          : S.chief ? "Nothing downloaded yet: the papers come from Indico, below."
          : "No submissions found in this folder."));
  head.appendChild(left);

  if(total){
    const prog = el("div","wl-progress");
    const lab = el("div","lab");
    lab.appendChild(el("span",null,done+" of "+total
      +(S.chief ? " done (edited and QA passed)" : " finished")));
    lab.appendChild(el("span","muted", Math.round(done/total*100)+"%"));
    prog.appendChild(lab);
    const bar = el("div","bar"); const fill = el("span");
    fill.style.width = (total? done/total*100 : 0)+"%"; bar.appendChild(fill);
    prog.appendChild(bar);
    head.appendChild(prog);
  }
  if(S.chief) head.appendChild(editingButton());
  host.appendChild(head);
  if(S.job && !S.job.finished) host.appendChild(jobBox(S.job));
  if(S.sharing && (S.sharing.given_up||[]).length) host.appendChild(givenUpBox());
  if(S.chief) host.appendChild(chiefPanel());
  if(S.sharing) host.appendChild(sharingPanel());
  if(S.pool) host.appendChild(poolPanel());

  if(unprepared && !S.pool){
    const box = el("div","card pad"); box.style.marginBottom="18px";
    box.appendChild(el("h2",null, unprepared+" paper"+(unprepared===1?"":"s")+" not prepared yet"));
    box.appendChild(el("p","sub",
      "The agent needs to read each paper once before "
      +(S.chief ? "an editor can take it" : "you can review it")+". This "
      +"takes a few seconds per paper and only happens once."));
    const b = el("button","primary","Prepare "+(unprepared===1?"it":"them")+" now");
    b.onclick = () => prepare({all:true});
    box.appendChild(b);
    host.appendChild(box);
  }
  if(!S.pool && total-unprepared>0 && !(S.job && !S.job.finished)) host.appendChild(reprepareBox());

  if(S.chief){ renderManaging(host); return; }
  if(!total) return;

  const filters = el("div","filters");
  FILTERS.forEach(([key,label])=>{
    const n = S.papers.filter(p=>matchesWhose(p) && matchesStatus(p,key)).length;
    const b = el("button",null,label+(n?" ("+n+")":""));
    b.setAttribute("aria-pressed", S.filter===key ? "true":"false");
    b.onclick = () => { S.filter=key; renderWorklist(); };
    filters.appendChild(b);
  });
  host.appendChild(filters);

  if(S.indico && !S.pool){
    const whose = el("div","filters");
    WHOSE.forEach(([key,label])=>{
      const n = S.papers.filter(p=>matchesStatus(p) && matchesWhose(p,key)).length;
      const b = el("button",null,label+(n?" ("+n+")":""));
      b.setAttribute("aria-pressed", S.whose===key ? "true":"false");
      b.onclick = () => { S.whose=key; renderWorklist(); };
      whose.appendChild(b);
    });
    host.appendChild(whose);

    const info = el("div","wl-indico");
    info.appendChild(el("span",null,"Who has each paper in Indico: "
      + (S.indico.source==="indico" ? "checked "+whenText(S.indico.as_of)
         : "as recorded when the papers were pulled, "+whenText(S.indico.as_of))));
    const chk = el("button",null,S.pool ? "Update from the chief's desk" : "Check Indico now");
    chk.onclick = () => checkIndico(chk);
    info.appendChild(chk);
    if(!S.editor){
      info.appendChild(el("span","muted", S.pool
        ? "Connect your Indico account above to see which papers are yours."
        : "Type your name at the top, as Indico shows it, to see which papers are yours."));
    } else if(!S.papers.some(p=>p.indico && p.indico.holder==="you")){
      info.appendChild(el("span","muted","No paper here is held by “"+S.editor
        +"” in Indico. If you have taken some, type your name exactly as Indico shows it."));
    }
    host.appendChild(info);
  }

  const rows = S.papers.filter(matchesFilter);
  if(!rows.length){
    const e = el("div","empty");
    e.appendChild(el("b",null,"Nothing here"));
    e.appendChild(el("div",null,"No papers match this filter."));
    host.appendChild(e); return;
  }

  const table = el("table","wl");
  const thead = el("thead");
  const htr = el("tr");
  const numeric = ["To decide","Must fix","Your notes"];
  ["Paper","Title","Status"].concat(S.indico && !S.pool ? ["In Indico"] : [],
                                     S.indico ? ["Title & authors"] : [],
                                     numeric, [""])
    .forEach(h=>{ const th=el("th",null,h);
      if(numeric.includes(h)) th.style.textAlign="right"; htr.appendChild(th); });
  thead.appendChild(htr); table.appendChild(thead);

  const tbody = el("tbody");
  rows.forEach(p=>{
    const tr = el("tr", theirs(p) ? "theirs" : null);
    tr.onclick = () => openPaper(p.folder);
    tr.tabIndex = 0;
    tr.onkeydown = (e) => { if(e.key==="Enter"){ e.preventDefault(); openPaper(p.folder); } };

    const c1 = el("td"); c1.appendChild(el("div","pid",p.paper_id));
    if(p.kind==="word") c1.appendChild(el("div","tiny muted","Word"));
    tr.appendChild(c1);

    const c2 = el("td"); const t=el("div","ttl", p.title || p.name);
    t.title = p.title || p.name; c2.appendChild(t); tr.appendChild(c2);

    const c3 = el("td");
    c3.appendChild(el("span","pill "+(p.screened?p.status:"new"),
      p.screened? p.status_word : "Not prepared"));
    if(p.hold){
      const hp = el("span","pill "+(p.hold.over?"st-bad":"st-warn"),
        p.hold.over ? "Set aside: the wait is over"
          : "Set aside"+(p.hold.until ? " until "+whenText(p.hold.until) : ""));
      hp.title = p.hold.reason || "Waiting for the author";
      c3.appendChild(document.createTextNode(" ")); c3.appendChild(hp);
    }
    if(p.claim){
      const mine = p.claim.state==="mine";
      const cp = el("span","pill claim-"+(mine?"mine":"other"),
        mine ? "You're editing" : "Editing: "+p.claim.who);
      if(p.claim.since) cp.title = "Since "+whenText(p.claim.since)
        +(p.claim.machine ? " on "+p.claim.machine : "")
        +(p.received_at ? " · last sent here "+whenText(p.received_at) : "");
      if(!S.pool) c3.appendChild(cp);
    }
    if(p.sync){
      const s = p.sync;
      const sp = el("span","pill "+(!s.held ? "claim-other" : s.error ? "claim-other"
        : "claim-mine"),
        !s.held ? "Given back" : s.error ? "Not sent yet" : s.dirty ? "Sending…"
        : s.sent_at ? "Sent" : "Yours");
      sp.title = s.error || (s.sent_at ? "Sent to the chief editor's desk "+whenText(s.sent_at) : "");
      c3.appendChild(sp);
      if(s.mode==="qa" && s.held) c3.appendChild(el("span","pill st-info","QA"));
    }
    tr.appendChild(c3);

    if(S.indico && !S.pool){
      const c4 = el("td"); const ind = p.indico;
      if(ind){
        const pill = el("span","pill who-"+ind.holder,
          ind.holder==="you" ? "You" : ind.holder==="other" ? ind.editor : "Not taken");
        if(ind.state) pill.title = "Indico: "+ind.state.replace(/_/g," ");
        c4.appendChild(pill);
      }
      tr.appendChild(c4);
    }
    if(S.indico){
      const c5 = el("td"); const ta = p.title_authors;
      if(ta && p.screened) c5.appendChild(verdictPill(ta, true));
      tr.appendChild(c5);
    }

    const mk = (v, cls) => { const td=el("td","num "+(v?cls:"zero"),
      p.screened? String(v) : "—"); return td; };
    tr.appendChild(mk(p.to_decide,"todo"));
    tr.appendChild(mk(p.must_fix,"attn"));
    tr.appendChild(mk(p.my_notes,""));

    const c7 = el("td"); c7.style.textAlign="right";
    const b = el("button",null, p.screened ? (p.status==="done"?"Review again":"Open") : "Prepare");
    b.onclick = (e) => { e.stopPropagation();
      if(p.screened) openPaper(p.folder); else prepare({folder:p.folder}); };
    c7.appendChild(b); tr.appendChild(c7);

    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  host.appendChild(table);
}

/* -------------------------------------------------------------- prepare */
/* After the way papers are prepared has improved: read every downloaded paper
   again. The editors' decisions follow their edits; papers an editor is working
   on, and finished ones, are left alone. */
function reprepareBox(){
  const prepared = S.papers.filter(p=>p.screened);
  const old = prepared.filter(p=>p.outdated).length;
  const box = el("div","card pad reprepare");
  const text = el("div","grow");
  text.appendChild(el("b",null, old
    ? old+" of "+prepared.length+" prepared paper"+(prepared.length===1?"":"s")
      +" "+(old===1?"was":"were")+" prepared by an older version of the agent"
    : "Every paper was prepared by the current version of the agent"));
  text.appendChild(el("div","tiny muted",
    "Preparing again reads each paper with the agent as it is now. Decisions, notes and "
    +"hand edits are kept; papers an editor is working on, and finished papers, are left alone."));
  box.appendChild(text);
  const b = el("button", old ? "primary" : null, "Prepare all again…");
  b.onclick = () => reprepareAll(b);
  box.appendChild(b);
  return box;
}

async function reprepareAll(btn){
  btn.disabled = true;
  try{
    const plan = await api("/api/prepare", {all:true, force:true, dry_run:true});
    btn.disabled = false;
    if(!plan.would_prepare){
      toast("Nothing to prepare again: "+[plan.held ? plan.held+" being edited" : "",
        plan.finished ? plan.finished+" finished" : ""].filter(Boolean).join(", ")
        +" — those are left alone", true);
      return;
    }
    const lines = [
      "Prepare "+plan.would_prepare+" paper"+(plan.would_prepare===1?"":"s")+" again with the "
        +"current version of the agent?"
        +(plan.outdated ? " ("+plan.outdated+" of them were prepared by an older version.)" : ""),
      "",
      "• Decisions, notes and hand edits are kept. A decision whose suggestion has changed "
        +"or gone is dropped, and that paper says which.",
    ];
    if(plan.held) lines.push("• Left alone: "+plan.held+" paper"+(plan.held===1?"":"s")
      +" an editor is working on.");
    if(plan.finished) lines.push("• Left alone: "+plan.finished+" finished paper"
      +(plan.finished===1?"":"s")+" (their reviewed files and letters are written).");
    lines.push("", "This takes a few seconds per paper"
      +(plan.would_prepare>20 ? " — several minutes in all" : "")+". You can keep working meanwhile.");
    if(!confirm(lines.join("\n"))) return;
    await prepare({all:true, force:true});
  }catch(err){ btn.disabled = false; toast(err.message, true); }
}

async function prepare(opts){
  try{
    const res = await api("/api/prepare", opts);
    if(!res.job){ toast(res.message || "Nothing to prepare"); return; }
    S.job = res.job; renderWorklist(); pollJob();
  }catch(err){ toast(err.message, true); }
}

async function pollJob(){
  if(!S.job) return;
  try{
    const job = await api("/api/job?id="+encodeURIComponent(S.job.id));
    S.job = job;
    if(job.finished){
      S.job = null;
      if(job.errors && job.errors.length){
        toast(job.errors.length+" problem(s): "+job.errors[0], true);
      } else if(job.notes && job.notes.length){
        toast("Prepared. "+job.notes.length+" paper(s) to look at: "+job.notes[0]
          +(job.notes.length>1 ? " (and "+(job.notes.length-1)+" more)" : ""), true);
      } else { toast("Ready to review"); }
      await loadWorklist();
      if(S.chief) loadChiefPapers();
      if(S.folder) await openPaper(S.folder); else renderWorklist();
      return;
    }
    if(!S.folder) renderWorklist();
    setTimeout(pollJob, 900);
  }catch(err){ S.job=null; toast(err.message, true); }
}
