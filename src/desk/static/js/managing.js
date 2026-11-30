/* The chief editor's managing page.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* -------------------------------------------- the chief's managing page */
/* The chief's desk manages: Indico, the download, preparing papers, the
   editors' door. Papers are edited on an editor's desk; the chief's own is
   started from here and takes papers through the door like anyone's. */
function editingButton(){
  const wrap = el("div","row"); wrap.style.alignSelf="flex-start";
  const b = el("button","primary big","Edit papers");
  b.title = "Open your own editing desk: an editor's desk joined to this one";
  b.onclick = () => openEditingDesk(b);
  wrap.appendChild(b);
  if(S.editing && S.editing.url){
    const a = el("a",null,"Your editing desk ↗"); a.href = S.editing.url;
    a.target = "_blank"; a.rel = "noopener"; wrap.appendChild(a);
  }
  return wrap;
}

async function openEditingDesk(btn){
  // Open the tab now, while the click still counts, and send it on later:
  // a tab opened after waiting for the desk would be blocked as a pop-up.
  const tab = window.open("", "_blank");
  btn.disabled = true; btn.textContent = "Opening your editing desk…";
  try{
    const res = await api("/api/chief/editing-desk", {});
    S.editing = {open:true, url:res.url};
    if(tab){ tab.opener = null; tab.location = res.url; }
    else toast("Your editing desk is open at "+res.url);
  }catch(err){
    if(tab) tab.close();
    toast(err.message, true);
  }
  renderWorklist();
}

/* Every paper: those Indico has (from the conference box) and those in the
   folder, side by side. */
function managedRows(){
  const local = new Map(S.papers.map(p=>[p.name, p]));
  const indico = (S.chiefPapers && S.chiefPapers.papers) || [];
  const rows = indico.filter(ip=>ip.submitted || local.has(ip.name))
    .map(ip=>({name:ip.name, code:ip.code, ip, lp:local.get(ip.name) || null}));
  const seen = new Set(rows.map(r=>r.name));
  S.papers.forEach(lp=>{ if(!seen.has(lp.name))
    rows.push({name:lp.name, code:lp.paper_id, ip:null, lp}); });
  return rows;
}

const MANAGE_SHOW = [
  ["all","All"], ["to_edit","Free to edit"], ["working","Taken"],
  ["to_qa","To QA"], ["qa_failed","QA failed"], ["qa_passed","Done"],
  ["indico_newer","Newer in Indico"], ["not_here","Not downloaded"],
];
const MANAGE_KEEP = {
  all: r=>true,
  to_edit: r=>r.lp && !r.lp.claim && !(r.lp.holder && r.lp.holder.taken)
    && ["to_edit","waiting_author","to_reedit"].includes(r.lp.stage),
  working: r=>r.lp && (r.lp.claim || (r.lp.holder && r.lp.holder.taken)),
  to_qa: r=>r.lp && !r.lp.claim && r.lp.stage==="to_qa",
  qa_failed: r=>r.lp && r.lp.stage==="to_reedit",
  qa_passed: r=>r.lp && r.lp.stage==="qa_passed",
  indico_newer: r=>r.ip && (r.ip.newer==="indico" || r.ip.newer==="both"),
  not_here: r=>!r.lp,
};

function localState(r){
  if(!r.lp) return ["Not downloaded","none",""];
  const rev = r.ip && r.ip.local_revisions ? "revision "+r.ip.local_revisions : "";
  if(!r.lp.screened) return ["Not prepared","warn",rev];
  if(r.lp.outdated) return ["Downloaded","good",(rev ? rev+" · " : "")+"prepared by an older version"];
  return ["Downloaded","good",rev];
}

function newerState(r){
  const ip = r.ip;
  if(!r.lp) return ["—","none",""];
  if(!ip) return ["—","none", S.chiefPapers ? "not in Indico's list" : "Indico not read yet"];
  const counts = "revisions: "+ip.revisions+" in Indico, "+ip.local_revisions+" here";
  return {
    same: ["Same","good",""],
    local: ["Local","info","edited here; not in Indico"],
    indico: ["Indico","bad",counts],
    both: ["Both changed","bad",counts+"; edited here too"],
  }[ip.newer] || ["—","none",""];
}

function titleAuthorState(r){
  const ta = r.lp && r.lp.title_authors;
  if(!r.lp || !r.lp.screened || !ta) return ["—","none",""];
  const until = ta.deadline ? "until "+whenText(ta.deadline) : "";
  return {
    match: ["OK","good",""],
    differs: ["Email to send","warn","the paper and Indico differ"],
    waiting: ["Email sent","info",until],
    due: ["Email sent","warn","no reply: ready to apply"],
    replied: ["Email sent","info","the author replied"],
    changed: ["Email sent","warn","changed since the email"],
    applied: ["Fixed","info","Indico still to update"],
    done: ["Fixed","good",""],
    unknown: ["Not checked","none",""],
  }[ta.status] || [ta.status_word || "—","none",""];
}

/* Who holds a paper, for the chief: taken on this desk, taken in Indico, or
   both. Either way nobody else can take it to edit it until it is freed. */
function takenState(r){
  const h = r.lp && r.lp.holder;
  const state = (r.ip && r.ip.state) || (r.lp && r.lp.indico && r.lp.indico.state) || "";
  const st = state ? state.replace(/_/g," ") : "";
  const sep = (a, b) => [a, b].filter(Boolean).join(" · ");
  if(!h){
    const editor = (r.ip && r.ip.editor) || (r.lp && r.lp.indico && r.lp.indico.editor) || "";
    return editor ? [editor,"warn",sep("in Indico", st)] : ["Free","none",st];
  }
  const sync = S.indicoSync && S.indicoSync.enabled;
  const qa = h.here && h.here.mode==="qa";
  if(h.here && h.here.connected===false){
    // Held by a desk that has stopped answering: closed, asleep or off the network.
    const a = h.here.aside;
    return [h.here.who+(qa ? " (QA)" : ""), "bad", sep(
      "desk disconnected"+(h.here.last_seen ? ", last heard "+whenText(h.here.last_seen) : ""),
      a && !a.over ? "set aside for the author"+(a.until ? " until "+whenText(a.until) : "") : "",
      h.taken==="conflict" ? "Indico gives it to "+h.indico : "")];
  }
  if(h.taken==="here") return [h.here.who+(qa ? " (QA)" : ""), "info",
    qa ? "QA, on this desk" : sep("on this desk", sync ? "assigning in Indico…"
      : indicoConnected() ? "not in Indico: the sync is off"
        : "not in Indico: no Indico account connected")];
  if(h.taken==="both") return [h.here.who, "info", sep("on this desk and in Indico", st)];
  if(h.taken==="indico") return [h.indico, "warn", sep("took it in Indico, not on this desk", st)];
  if(h.taken==="conflict") return [h.here.who, "bad", "on this desk; Indico gives it to "+h.indico];
  if(h.freed) return ["Free", "warn", "freed here; Indico still shows "+h.freed+": unassign them there"];
  return ["Free", "none", st];
}

function renderManaging(host){
  const rows = managedRows();
  if(!rows.length) return;
  const gone = rows.filter(r=>r.lp && r.lp.holder && r.lp.holder.here
    && r.lp.holder.here.connected===false);
  if(gone.length) host.appendChild(el("p","bad-text", gone.length+" paper"
    +(gone.length===1 ? " is" : "s are")+" held by an editor whose desk is disconnected ("
    +gone.map(r=>r.lp.paper_id+": "+r.lp.holder.here.who).join(", ")+"). Their work so far is "
    +"here; anything not sent is still on their computer, and their desk sends it when it "
    +"is started again. Free a paper only if they are not coming back to it."));
  const inIndico = rows.filter(r=>r.lp && r.lp.holder && r.lp.holder.taken==="indico");
  const freed = rows.filter(r=>r.lp && r.lp.holder && r.lp.holder.freed);
  if(inIndico.length) host.appendChild(el("p","tiny muted", inIndico.length+" paper"
    +(inIndico.length===1 ? " was" : "s were")+" taken in Indico by an editor who is not "
    +"working on it here: nobody else can take "+(inIndico.length===1 ? "it" : "them")
    +" on the desk until you free "+(inIndico.length===1 ? "it" : "them")+"."));
  if(freed.length) host.appendChild(el("p","bad-text", freed.length+" paper"
    +(freed.length===1 ? " you freed is" : "s you freed are")+" still assigned in Indico ("
    +freed.map(r=>(r.lp.paper_id)+": "+r.lp.holder.freed).join(", ")+"). The desk lets other "
    +"editors take "+(freed.length===1 ? "it" : "them")+"; unassign "+(freed.length===1 ? "the editor" : "them")
    +" in Indico too."));
  const filters = el("div","filters");
  MANAGE_SHOW.forEach(([key,label])=>{
    const n = rows.filter(MANAGE_KEEP[key]).length;
    if(!n && key!=="all" && key!==S.manageShow) return;
    const b = el("button",null,label+" ("+n+")");
    b.setAttribute("aria-pressed", S.manageShow===key ? "true":"false");
    b.onclick = () => { S.manageShow=key; renderWorklist(); };
    filters.appendChild(b);
  });
  host.appendChild(filters);
  // Being edited here, and Indico shows nobody on it.
  const untold = rows.filter(r=>r.lp && r.lp.claim && r.lp.claim.mode!=="qa"
    && !((r.ip && r.ip.editor) || (r.lp.indico && r.lp.indico.editor)));
  if(untold.length && S.indicoSync && !S.indicoSync.enabled){
    host.appendChild(el("p","bad-text", untold.length+" paper"
      +(untold.length===1 ? " is" : "s are")+" being edited here, but Indico is not "
      +"told: "+syncHint("assign "+(untold.length===1 ? "its editor" : "their editors")
      +" in Indico")+"."));
  }
  if(S.indico){
    const info = el("div","wl-indico");
    info.appendChild(el("span",null,"Who has each paper in Indico: "
      + (S.indico.source==="indico" ? "checked "+whenText(S.indico.as_of)
         : "as recorded when the papers were pulled, "+whenText(S.indico.as_of))));
    const chk = el("button",null,"Check Indico now");
    chk.onclick = () => checkIndico(chk);
    info.appendChild(chk);
    host.appendChild(info);
  }
  const shown = rows.filter(MANAGE_KEEP[S.manageShow] || MANAGE_KEEP.all);
  if(!shown.length){
    const e = el("div","empty");
    e.appendChild(el("b",null,"Nothing here"));
    e.appendChild(el("div",null,"No papers match this filter."));
    host.appendChild(e); return;
  }
  const table = el("table","wl manage");
  const htr = el("tr");
  ["Paper","Title","Local copy","Newer","Author/title","Edited","QA","Taken by",""]
    .forEach(h=>htr.appendChild(el("th",null,h)));
  const thead = el("thead"); thead.appendChild(htr); table.appendChild(thead);
  const tbody = el("tbody");
  shown.forEach(r=>{
    const lp = r.lp;
    const tr = el("tr");
    const c1 = el("td"); c1.appendChild(el("div","pid", (lp && lp.paper_id) || r.code));
    if(lp && lp.kind==="word") c1.appendChild(el("div","tiny muted","Word"));
    tr.appendChild(c1);
    const title = (lp && lp.title) || (r.ip && r.ip.title) || r.name;
    const c2 = el("td"); const t = el("div","ttl", title); t.title = title;
    c2.appendChild(t); tr.appendChild(c2);
    tr.appendChild(stageCell(localState(r)));
    tr.appendChild(stageCell(newerState(r)));
    tr.appendChild(stageCell(titleAuthorState(r)));
    tr.appendChild(stageCell(lp ? editedState(lp) : ["—","none",""]));
    tr.appendChild(stageCell(lp ? qaState(lp) : ["—","none",""]));
    tr.appendChild(stageCell(takenState(r)));
    const act = el("td"); act.style.textAlign="right"; act.style.whiteSpace="nowrap";
    if(lp && !lp.screened){
      const b = el("button",null,"Prepare"); b.onclick = () => prepare({folder:lp.folder});
      act.appendChild(b);
    }
    if(lp && (lp.holder ? lp.holder.can_free : lp.claim)){
      const b = el("button",null,"Free");
      b.title = "Free this paper so any editor can take it: whoever has it, here or in Indico";
      b.onclick = () => freePaper(lp, b);
      act.appendChild(b);
    }
    tr.appendChild(act);
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  const wrap = el("div","manage-wrap"); wrap.appendChild(table);
  host.appendChild(wrap);
  const newer = rows.filter(MANAGE_KEEP.indico_newer).length;
  if(newer) host.appendChild(el("p","tiny bad-text", newer+" paper"+(newer===1?" has":"s have")
    +" a newer revision in Indico than the copy here. The desk does not download new "
    +"revisions of papers it already has yet: their copies here are the older ones."));
  host.appendChild(el("p","tiny muted", !indicoConnected()
    ? "Connect your Indico account above (a token with the full:everything scope) to "
      +"see the papers not downloaded yet and which copy is newer, and to keep Indico's "
      +"editor assignments in step."
    : S.indicoSync && S.indicoSync.enabled
      ? "Editors are assigned in Indico as they take papers to edit them."
      : "Indico is only read: "+syncHint("assign editors there automatically")+"."));
}

/* The switch is on the page only once the managing desk has an Indico account,
   so a hint pointing at it says how to get there. */
const indicoConnected = () => !!(S.chief && S.chief.token);
function syncHint(purpose){
  return indicoConnected()
    ? "switch on “Keep Indico's editor assignments in step” above to "+purpose
    : "connect your Indico account above (a token with the full:everything scope), "
      +"then switch on “Keep Indico's editor assignments in step”, which appears there, "
      +"to "+purpose;
}

async function freePaper(p, btn){
  const h = p.holder || {taken: p.claim ? "here" : "", here: p.claim, indico: ""};
  const sync = S.indicoSync && S.indicoSync.enabled;
  const finished = p.status==="done" || p.status==="needs_author";
  const lines = [];
  if(h.taken==="indico"){
    lines.push("Free "+p.paper_id+" from "+h.indico+", who took it in Indico?", "");
    lines.push(sync && !finished ? "They are unassigned in Indico, and any editor can then take it here."
      : "Any editor can then take it here. Indico still shows "+h.indico
        +(sync ? " (a finished paper stays assigned)" : " (the desk does not write to Indico while "
          +"the sync is off)")+": unassign them there too if they should not have it.");
  } else {
    const who = h.here && h.here.who ? h.here.who : "its editor";
    lines.push("Free "+p.paper_id+" from "+who+"?", "",
      "Any editor can then take it. Work their desk has not sent yet stays on their "
      +"computer, and their desk tells them the paper is no longer theirs.");
    if(h.indico) lines.push("", (h.taken==="conflict" ? "Indico gives it to "+h.indico+"; " : "")
      +(sync && !finished ? "they are unassigned in Indico too."
        : "Indico still shows "+h.indico+": unassign them there too."));
    else if(sync && !finished) lines.push("They are unassigned in Indico too.");
  }
  if(!confirm(lines.join("\n"))) return;
  btn.disabled = true;
  try{
    const res = await api("/api/chief/free", {folder:p.folder});
    const f = res.freed || {};
    toast(p.paper_id+" is free for any editor to take"
      +(f.indico==="still assigned" ? ": unassign "+f.indico_editor+" in Indico too"
        : f.indico==="unassigning" ? "; unassigning "+f.indico_editor+" in Indico" : ""),
      f.indico==="still assigned");
    await loadWorklist();
  }catch(err){ toast(err.message, true); }
  renderWorklist();
}
