/* Starting the page: the editor's name, keeping the list up to date, boot.
   Loaded last.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* -------------------------------------------------------------- boot */
async function refresh(){
  if(!S.folder) return;
  S.paper = await api("/api/paper?folder="+encodeURIComponent(S.folder));
  renderPaper();
}

async function loadWorklist(){
  const data = await api("/api/worklist");
  S.papers = data.papers;
  S.indico = data.indico || null;
  if(data.sharing){ S.sharing = data.sharing; noteGivenUp(); }
  if(data.indico_sync) S.indicoSync = data.indico_sync;
  const names = [...new Set(S.papers.map(p=>p.indico && p.indico.editor)
    .filter(Boolean))].sort();
  const list = $("#indicoEditors"); list.innerHTML = "";
  names.forEach(n=>{ const o=document.createElement("option"); o.value=n; list.appendChild(o); });
}

/* The chief's page shows who is taking which paper, and an editor's shows
   what is still free, so both look again every few seconds while the list is
   open (not while a paper is open or someone is typing). */
async function keepUpToDate(){
  if(document.hidden) return;
  if(S.folder){
    // Reading a paper: the chief still hears at once when one is given up.
    if(S.sharing){
      try{ S.sharing.given_up = (await api("/api/chief/given-up",{})).given_up;
           noteGivenUp(); }catch(_){}
    }
    return;
  }
  const a = document.activeElement;
  if(a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return;
  try{ await loadWorklist(); }catch(_){ return; }
  if(S.pool){ await loadPoolPapers(); return; }
  if(!S.folder) renderWorklist();
}

const nameInput = $("#editorName");
let nameTimer = null;
nameInput.addEventListener("input", ()=>{
  clearTimeout(nameTimer);
  nameTimer = setTimeout(async ()=>{
    S.editor = nameInput.value.trim();
    try{ await api("/api/editor",{editor:S.editor}); }catch(_){}
    if(!S.indico) return;
    try{ await loadWorklist(); }catch(_){ return; }
    if(!S.folder){ renderWorklist(); return; }
    const row = S.papers.find(x=>x.folder===S.folder);
    if(row && S.paper){ S.paper.indico = row.indico;
      if(S.paper.screened) renderPaper(); else renderUnprepared(); }
  }, 500);
});

/* Who is at this desk. Joined to the chief's desk, an editor is known by
   their Indico account, so there is no name to type. */
function showWho(){
  const joined = !!S.pool, managing = !!S.chief;
  $("#whoName").hidden = joined || managing;
  const who = $("#whoIndico"); who.hidden = !(joined || managing);
  if(managing){ who.textContent = "Chief editor · managing page"; return; }
  if(!joined) return;
  const a = S.account || {};
  who.textContent = a.connected ? "Indico: "+(a.name || "connected")
    : "Not connected to Indico";
}

/* After the Indico account changes, start again from the server's view. */
async function reboot(){
  try{
    const setup = await api("/api/setup");
    S.chief = setup.chief || null; S.account = setup.account || null;
    S.indicoSync = setup.indico_sync || null; S.pool = setup.pool || null;
    S.editor = setup.editor || (S.pool ? "" : S.editor); nameInput.value = S.editor;
    showWho();
    await loadWorklist();
    if(S.chief){ S.chiefPapers = null; loadChiefPapers(); }
    if(S.pool) loadPoolPapers();
    if(!S.folder) renderWorklist();
  }catch(err){ toast(err.message, true); }
}

(async function boot(){
  try{
    const setup = await api("/api/setup");
    S.root = setup.root; S.editor = setup.editor || "";
    $("#rootName").textContent = setup.root;
    const llm = setup.llm || {};
    if(llm.enabled){
      const badge = $("#llmBadge");
      badge.textContent = "model: " + llm.model;
      badge.title = "A local model at " + llm.base_url + " judges the words the spelling "
        + "lists do not know, checks a paper's grammar when you ask on its paper tab, and "
        + "hides findings it judges to be false positives. What it proposes is always a "
        + "suggestion you decide, and it is never allowed to supply a fact such as a DOI, "
        + "year, volume or page range.";
      badge.hidden = false;
    }
    nameInput.value = S.editor;
    S.chief = setup.chief || null;
    S.sharing = setup.sharing || null;
    S.account = setup.account || null;
    S.indicoSync = setup.indico_sync || null;
    S.pool = setup.pool || null;
    S.editing = setup.editing || null;
    if(S.pool) $("#rootName").textContent = "copies of papers from "+S.pool.url;
    showWho();
    if((setup.jobs||[]).length){ S.job = setup.jobs[0]; pollJob(); }
    await loadWorklist();
    renderWorklist();
    if(S.chief) loadChiefPapers();
    if(S.pool) loadPoolPapers();
    if(!S.editor && !S.pool && !S.chief) nameInput.focus();
    if(S.chief || S.pool) setInterval(keepUpToDate, 10000);
    if(!S.chief){ pollConn(); setInterval(pollConn, 8000); }
    const wanted = new URLSearchParams(location.hash.slice(1));
    // Back where the editor was: the address says so, or else the desk remembers.
    let place = wanted.get("paper") ? {folder:wanted.get("paper"), tab:wanted.get("tab")} : null;
    if(!place && setup.place && setup.place.folder
       && S.papers.some(x=>x.folder===setup.place.folder)) place = setup.place;
    if(place && !S.chief){
      await openPaper(place.folder);
      if(wanted.get("side")==="pdf") S.side = "pdf";
      if(S.paper && S.paper.screened && TABS.some(([key])=>key===place.tab)){
        S.tab = place.tab; renderPaper(); }
    }
  }catch(err){
    document.body.innerHTML = '<main><div class="empty"><b>Could not start</b>'
      + '<div>'+err.message+'</div></div></main>';
  }
})();
