/* One paper: opening it, the tab strip, the footer, and setting it aside.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ---------------------------------------------------------------- paper */
/* Four tabs, in the order an editor works: the title and authors against
   Indico (and the email if they differ), the reference list, the body of the
   paper, and the editor's own panel (tags, the letter, notes, files). */
const TABS = [
  ["names","Title & authors"],
  ["refs","References"],
  ["body","The paper"],
  ["panel","Editor's panel"],
];
/* A study desk adds what the editors made of the paper. */
const tabsHere = () => S.study ? TABS.concat([["editors","The editors' version"]]) : TABS;

async function openPaper(folder){
  try{
    const data = await api("/api/paper?folder="+encodeURIComponent(folder));
    const same = S.folder===folder;
    S.compare = null;                    // a study desk compares again (prepared since?)
    if(!same){ S.tab = "names"; S.cursor = 0; S.refFilter = "all";
               S.side = "review"; S.pdfName = ""; S.keepWorking = false;
               S.file = null; S.fileView = null; S.treeShut = new Set(); }
    S.folder = folder; S.paper = data;
    if(!data.screened){ renderUnprepared(); return; }
    renderPaper();
    if(same && S.file) loadFileView();
    window.scrollTo({top:0});
  }catch(err){ toast(err.message, true); }
}

function renderUnprepared(){
  const host = $("#viewPaper");
  $("#viewWorklist").hidden = true; host.hidden = false; $("#footbar").hidden = true;
  document.querySelector("main").classList.remove("wide");
  host.innerHTML = "";
  const back = el("button","crumb","← All papers"); back.onclick = backToList;
  host.appendChild(back);
  host.appendChild(el("h1",null,S.paper.paper_id));
  host.appendChild(claimNotice(S.paper.claim));
  const e = el("div","empty");
  e.appendChild(el("b",null,"Not prepared yet"));
  e.appendChild(el("div",null,S.paper.message||""));
  const b = el("button","primary big","Prepare this paper");
  b.style.marginTop="16px";
  b.onclick = () => prepare({folder:S.folder});
  e.appendChild(b);
  host.appendChild(e);
}

/* Which changes and findings belong to which tab (the server sorts them). */
const bodyDecisions  = () => S.paper.decisions.filter(d=>d.scope==="body");
const titleDecisions = () => S.paper.decisions.filter(d=>d.scope==="title");

function tabBadge(key){
  const p = S.paper, t = p.title_authors, R = p.references || {counts:{}};
  if(key==="names"){
    const n = titleDecisions().filter(d=>d.decision==="undecided").length;
    if(t && ["differs","due","changed"].includes(t.status)) return ["!", "attn"];
    return n ? [String(n), ""] : null;
  }
  if(key==="refs"){
    const c = R.counts || {};
    if(c.undecided) return [String(c.undecided), ""];
    return c.problem ? [String(c.problem), "attn"] : null;
  }
  if(key==="body"){
    const n = bodyDecisions().filter(d=>d.decision==="undecided").length;
    return n ? [String(n), ""] : null;
  }
  if(key==="panel"){
    const n = (p.tags && p.tags.chosen || []).length;
    return n ? [n+" tag"+(n===1?"":"s"), "soft"] : null;
  }
  if(key==="editors") return editorsBadge();
  return null;
}

function renderPaper(){
  const p = S.paper;
  const host = $("#viewPaper");
  $("#viewWorklist").hidden = true; host.hidden = false; $("#footbar").hidden = false;
  if(!tabsHere().some(([key])=>key===S.tab)) S.tab = "names";
  document.querySelector("main").classList.toggle("wide", S.tab==="body" || S.tab==="refs");
  host.innerHTML = "";

  const back = el("button","crumb","← All papers"); back.onclick = backToList;
  host.appendChild(back);

  const head = el("div","paper-head");
  const grow = el("div","grow");
  const h1 = el("h1"); h1.appendChild(el("span","pid",p.paper_id));
  grow.appendChild(h1);
  grow.appendChild(el("p","sub", p.title || p.name));
  head.appendChild(grow);
  const right = el("div","row");
  right.appendChild(el("span","pill "+p.status, p.status_word));
  if(p.title_authors) right.appendChild(verdictPill(p.title_authors, false));
  if(p.build) right.appendChild(el("span","pill count", p.build));
  head.appendChild(right);
  host.appendChild(head);
  host.appendChild(claimNotice(p.claim));
  const hold = holdBanner(p);
  if(hold) host.appendChild(hold);
  const again = repreparedNotice(p);
  if(again) host.appendChild(again);
  const names = p.title_authors;
  if(names && names.status==="due" && S.tab!=="names"){
    const box = el("div","held other");
    box.appendChild(el("b",null,"No reply about the title and authors."));
    box.appendChild(el("span",null,"The author had until "+names.deadline_text+"."));
    const go = el("button","plain","Review and apply");
    go.onclick = () => { S.tab="names"; renderPaper(); };
    box.appendChild(go);
    host.appendChild(box);
  }

  const tabs = el("div","tabs");
  tabsHere().forEach(([key,label], i)=>{
    const b = el("button",null,(i+1)+". "+label);
    const badge = tabBadge(key);
    if(badge) b.appendChild(el("span","n "+badge[1], badge[0]));
    b.setAttribute("aria-selected", S.tab===key?"true":"false");
    b.onclick = () => { S.tab=key; S.cursor=0; renderPaper(); window.scrollTo({top:0}); };
    tabs.appendChild(b);
  });
  host.appendChild(tabs);

  const body = el("div");
  host.appendChild(body);
  ({names:tabNames, refs:tabRefs, body:tabBody, panel:tabPanel, editors:tabEditors}[S.tab])(body);

  updateFoot();
  // Where you are, in the address: a reload comes back to this paper and tab.
  try{ history.replaceState(null, "", "#"+new URLSearchParams({paper:S.folder, tab:S.tab})); }
  catch(_){}
  rememberPlace();
}

/* The desk remembers the paper and tab, so a page opened again (after the
   browser or the desk was closed) comes back to them. */
function rememberPlace(){
  if(S.chief) return;
  const key = S.folder ? S.folder+"|"+S.tab : "";
  if(S.placeKey===key) return;
  S.placeKey = key;
  api("/api/place", S.folder ? {folder:S.folder, tab:S.tab} : {folder:""}).catch(()=>{});
}

function updateFoot(){
  const p = S.paper, c = p.counts;
  const parts = [];
  if(c.to_decide) parts.push(c.to_decide+" still to decide");
  else parts.push("all decisions made");
  if(c.must_fix) parts.push(c.must_fix+" for the author");
  $("#footStatus").textContent = parts.join(" · ");
  const i = S.papers.findIndex(x=>x.folder===S.folder);
  $("#btnPrev").disabled = i<=0;
  $("#btnNext").disabled = i<0 || i>=S.papers.length-1;
  $("#btnFinish").textContent = p.status==="done" ? "Finish again" : "Finish this paper";
  const qa = !!(S.pool && p.sync && p.sync.mode==="qa");
  $("#btnFinish").hidden = qa;
  $("#btnQaPass").hidden = $("#btnQaFail").hidden = !(qa && p.sync.held);
}

function backToList(){
  S.folder=null; S.paper=null;
  rememberPlace();
  try{ history.replaceState(null, "", location.pathname); }catch(_){}
  document.querySelector("main").classList.remove("wide");
  loadWorklist().then(renderWorklist);
}

/* Prepared again, some earlier decisions may have had no edit left to land on. */
function repreparedNotice(p){
  const r = p.reprepared;
  if(!r || !(r.dropped||[]).length || S.seenReprepared===p.folder+r.at) return null;
  const box = el("div","held other");
  box.appendChild(el("b",null,"Prepared again "+whenText(r.at)+"."));
  box.appendChild(el("span",null, r.dropped.length+" earlier decision"
    +(r.dropped.length===1?" no longer applies":"s no longer apply")
    +", because the suggestion changed or is gone"
    +(r.kept ? "; "+r.kept+" kept" : "")+". Look at the new suggestions where these were:"));
  const ul = el("ul","dropped");
  r.dropped.forEach(d=>{
    const li = el("li");
    li.appendChild(el("span","checkid",d.check_id||""));
    li.appendChild(document.createTextNode(" "+(d.decision ? d.decision+": " : "")
      +"“"+(d.before||"").slice(0,90)+"” → “"+(d.after||"").slice(0,90)+"”"
      +(d.note ? " — your note: "+d.note : "")));
    ul.appendChild(li);
  });
  box.appendChild(ul);
  const ok = el("button","plain","Got it");
  ok.onclick = () => { S.seenReprepared = p.folder+r.at; renderPaper(); };
  box.appendChild(ok);
  return box;
}

/* ------------------------------------------- setting a paper aside */
/* While the author has the email, the paper stays this editor's but leaves
   their list of papers to work on now. */
function holdBanner(p){
  const h = p.hold;
  if(!h) return null;
  const box = el("div","held "+(h.over?"other":"you"));
  box.appendChild(el("b",null, h.over ? "The wait is over." : "Set aside, waiting for the author."));
  box.appendChild(el("span",null,
    (h.until ? (h.over ? "The author had until " : "Until ")+whenText(h.until)+". " : "")
    + "Set aside "+whenText(h.since)+(h.reason ? " — "+h.reason : "")+"."));
  const b = el("button","plain","Take it up again");
  b.onclick = () => holdAction("clear");
  box.appendChild(b);
  return box;
}

async function holdAction(action, reason){
  try{
    S.paper = await api("/api/hold",{folder:S.folder, action, reason:reason||""});
    if(action==="set"){
      toast("Set aside until the author replies — it stays yours");
      backToList();
    } else { toast("Back in your work"); renderPaper(); }
  }catch(err){ toast(err.message, true); }
}

/* An email opened in the editor's own mail program: the desk sends nothing. */
function mailtoHref(text, subject){
  let body = text || "";
  const m = body.match(/^Subject:[ \t]*(.*)\r?\n(\r?\n)?/);
  if(m){ subject = m[1]; body = body.slice(m[0].length); }
  return "mailto:?subject="+encodeURIComponent(subject||"")+"&body="+encodeURIComponent(body);
}

function openMail(text, subject){
  const a = el("a"); a.href = mailtoHref(text, subject);
  a.rel = "noopener"; document.body.appendChild(a); a.click(); a.remove();
}
