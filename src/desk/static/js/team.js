/* Working with others: the chief editor's Indico event, the editor's Indico
   account, the chief's desk seen from an editor's, and the chief's door.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ------------------------------------------------- the chief editor */
/* Only on the chief's desk (aiagent serve): the conference as Indico lists it,
   what is already in the folder, and a button to download and prepare the
   rest. Indico is only read; the token never reaches this page. */
async function loadChiefPapers(){
  if(!S.chief || !S.chief.event || !S.chief.token) return;
  S.chiefLoading = true; S.chiefError = "";
  if(!S.folder) renderWorklist();
  try{ S.chiefPapers = await api("/api/chief/papers", {}); }
  catch(err){ S.chiefError = err.message; }
  S.chiefLoading = false;
  if(!S.folder) renderWorklist();
}

async function chooseEvent(value){
  try{
    S.chief = await api("/api/chief/event", {event:value});
    S.chiefPapers = null;
    await loadChiefPapers();
  }catch(err){ toast(err.message, true); }
}

async function downloadPapers(){
  try{
    const res = await api("/api/chief/download", {});
    S.job = res.job; renderWorklist(); pollJob();
  }catch(err){ toast(err.message, true); }
}

function chiefPanel(){
  const c = S.chief;
  const box = el("div","card pad"); box.style.marginBottom="18px";
  box.appendChild(el("h2",null,"The conference in Indico"));
  if(!c.event){
    box.appendChild(el("p","sub","Which Indico event is this conference? It is the "
      +"number in the event's address, e.g. 194 in "+c.url+"/event/194/."));
    const r = el("div","row");
    const input = el("input"); input.type="number"; input.min="1";
    input.placeholder="event number"; input.style.width="10em";
    const b = el("button","primary","Use this event");
    b.onclick = () => chooseEvent(input.value);
    input.addEventListener("keydown", e=>{ if(e.key==="Enter") chooseEvent(input.value); });
    r.appendChild(input); r.appendChild(b); box.appendChild(r);
    return box;
  }
  const where = el("p","sub");
  where.appendChild(document.createTextNode("Event "+c.event+" at "));
  const a = el("a",null,c.event_url); a.href=c.event_url; a.target="_blank"; a.rel="noopener";
  where.appendChild(a);
  where.appendChild(document.createTextNode("."));
  box.appendChild(where);
  box.appendChild(accountBox("The chief editor's desk reads the conference with your "
    +"Indico account and keeps Indico's editor assignments in step. Use a token with "
    +"the 'full:everything' scope (Indico → My profile → API tokens); "
    +"'read:everything' is enough to read only."));
  if(!c.token) return box;
  if(S.indicoSync) box.appendChild(syncBox());
  if(S.chiefLoading && !S.chiefPapers){
    const r = el("div","row"); r.appendChild(el("span","spin"));
    r.appendChild(el("span",null,"Reading the event's papers from Indico…"));
    box.appendChild(r); return box;
  }
  if(S.chiefError){
    box.appendChild(el("p","bad-text",S.chiefError));
    const retry = el("button",null,"Try again"); retry.onclick = loadChiefPapers;
    box.appendChild(retry); return box;
  }
  const info = S.chiefPapers;
  if(!info) return box;
  const sent = info.papers.filter(p=>p.submitted);
  const missing = sent.filter(p=>!p.here).length;
  box.appendChild(el("p",null, sent.length+" paper"+(sent.length===1?"":"s")
    +" submitted in Indico; "+info.here+" in this folder"
    +(missing ? ", "+missing+" not downloaded yet." : ".")
    +" Checked "+whenText(info.checked_at)+"."));
  const r = el("div","row");
  const busy = !!(S.job && !S.job.finished);
  const dl = el("button","primary", busy ? "Working — progress is shown above"
    : missing ? "Download and prepare "+missing+" new paper"+(missing===1?"":"s")
    : "Check Indico for new papers and prepare");
  dl.disabled = busy || !sent.length; dl.onclick = downloadPapers;
  const again = el("button",null,"Check Indico again");
  again.disabled = S.chiefLoading; again.onclick = loadChiefPapers;
  r.appendChild(dl); r.appendChild(again); box.appendChild(r);

  return box;
}

/* ---------------------------------------------- the Indico account */
/* Pasted once into the page; the desk checks it with Indico and keeps it on
   this computer. The page is only ever told whose account it is. */
function accountBox(why){
  const a = S.account || {};
  const box = el("div","held "+(a.connected ? "you" : "")); box.id = "accountBox";
  if(a.connected){
    box.appendChild(el("b",null,"Indico account: "+(a.name || "from the terminal")));
    box.appendChild(el("span","muted", a.source==="environment"
      ? "Using INDICO_TOKEN from the window that started the desk. Paste a token "
        +"here to keep it with the desk instead."
      : "Kept on this computer only."));
    if(a.source==="page"){
      const off = el("button","plain","Disconnect");
      off.onclick = async () => {
        if(!confirm("Disconnect the Indico account from this desk? The token is deleted "
          +"from this computer.")) return;
        try{ S.account = await api("/api/indico-account",{disconnect:true}); reboot(); }
        catch(err){ toast(err.message, true); }
      };
      box.appendChild(off);
    }
    if(a.source!=="environment") return box;
  } else {
    box.appendChild(el("b",null,"Connect your Indico account"));
  }
  box.appendChild(el("span",null,why));
  const r = el("div","row"); r.style.width="100%";
  const input = el("input"); input.type="password"; input.autocomplete="off";
  input.placeholder="paste your Indico API token"; input.style.flex="1 1 280px";
  const go = el("button","primary","Connect");
  const connect = async () => {
    go.disabled = true; go.textContent = "Checking with Indico…";
    try{
      S.account = await api("/api/indico-account",{token:input.value});
      input.value = "";
      toast("Connected as "+(S.account.name||"your Indico account"));
      reboot();
    }catch(err){ toast(err.message, true); go.disabled = false; go.textContent = "Connect"; }
  };
  go.onclick = connect;
  input.addEventListener("keydown", e=>{ if(e.key==="Enter") connect(); });
  r.appendChild(input); r.appendChild(go); box.appendChild(r);
  return box;
}

/* The chief's desk assigning editors in Indico as they take papers. */
function syncBox(){
  const y = S.indicoSync;
  const box = el("div","held "+(y.enabled ? "you" : "")); box.style.display="block";
  const lab = el("label"); lab.style.fontWeight="600";
  const cb = el("input"); cb.type="checkbox"; cb.checked = y.enabled;
  cb.onchange = async () => {
    if(cb.checked && !confirm("Let this desk assign and unassign editors in Indico for "
      +"event "+S.chief.event+"?\n\nWhen an editor takes a paper here they are "
      +"assigned to it in Indico; giving it back unfinished unassigns them. Papers "
      +"Indico gives to someone else are never changed. Papers already being edited "
      +"here are assigned now too. Indico sends no email for this; each change is "
      +"written to the event's log.")){ cb.checked = false; return; }
    try{ S.indicoSync = await api("/api/chief/indico-sync",{enabled:cb.checked}); }
    catch(err){ toast(err.message, true); }
    renderWorklist();
  };
  lab.appendChild(cb);
  lab.appendChild(document.createTextNode(" Keep Indico's editor assignments in step "
    +"with who is working on each paper"));
  box.appendChild(lab);
  const facts = [];
  facts.push(y.enabled ? "On: editors are assigned in Indico when they take a paper."
    : "Off: Indico is only read.");
  facts.push(y.last_read ? "Indico read "+whenText(y.last_read)+" (every 2 minutes)"
    : "Indico is read every 2 minutes");
  if(y.waiting.length) facts.push("waiting to send: "+y.waiting.join(", "));
  box.appendChild(el("div","muted",facts.join(" · ")));
  if(y.read_error) box.appendChild(el("div","bad-text","Could not read Indico: "+y.read_error));
  y.problems.forEach(pr=>box.appendChild(el("div","bad-text",pr.paper+": "+pr.message)));
  return box;
}

/* --------------------------------- the chief's desk, seen from an editor's */
/* The desk's heartbeat says whether the chief editor's desk answers. Work goes
   on either way: changes are saved on this computer and sent when it is back. */
async function pollConn(){
  let st;
  try{ st = await api("/api/pool/status"); }
  catch(err){
    // A failed fetch (not an answer) means the desk itself is not running any
    // more: its window was closed, or the computer slept.
    if(err instanceof TypeError){ S.deskDown = true; showConn(); }
    return;
  }
  const back = S.deskDown || (S.conn && S.conn.connected===false && st.connected);
  S.deskDown = false;
  S.conn = st;
  showConn();
  if(back && S.pool && st.connected){
    toast("Connected to the chief editor's desk again"
      +((st.unsent||[]).length ? ": sending your changes" : ""));
    if(!S.folder){ try{ await loadWorklist(); }catch(_){} renderWorklist(); loadPoolPapers(); }
    else { try{ await refresh(); }catch(_){} }
  }
}

function showConn(){
  const bar = $("#connBar");
  bar.innerHTML = ""; bar.hidden = true;
  if(S.deskDown){
    bar.className = "connbar bad"; bar.hidden = false;
    bar.appendChild(el("b",null,"This desk has stopped."));
    bar.appendChild(el("span",null," Start it again (double-click the launcher, or run the "
      +"same command): it finds your papers on this computer and picks up where you were. "
      +"This page reconnects by itself once it is running."));
    return;
  }
  const st = S.conn;
  if(!S.pool || !st) return;
  if(st.connected===false){
    bar.className = "connbar warn"; bar.hidden = false;
    bar.appendChild(el("b",null,"The chief editor's desk is not answering"
      +(st.down_since ? " (since "+whenText(st.down_since)+")" : "")+"."));
    bar.appendChild(el("span",null," Keep working: your changes are saved on this computer "
      +"and sent as soon as it answers"+((st.unsent||[]).length ? ". Waiting to send: "
      +st.unsent.join(", ") : "")+"."));
    bar.title = st.reason || "";
  }
  const freed = (st.freed||[]).filter(x=>!S.freedSeen.has(x));
  if(freed.length){
    const box = el("div","connbar bad");
    box.appendChild(el("b",null, freed.join(", ")+(freed.length===1 ? " is" : " are")
      +" no longer yours on the chief editor's desk."));
    box.appendChild(el("span",null," The chief editor freed "+(freed.length===1 ? "it" : "them")
      +", perhaps while your desk was closed or out of reach. Your copy and any changes "
      +"not sent are kept on this computer; ask the chief editor how to go on."));
    const ok = el("button","plain","Got it");
    ok.onclick = () => { freed.forEach(x=>S.freedSeen.add(x)); showConn(); };
    box.appendChild(ok);
    if(bar.hidden){ bar.className = ""; bar.hidden = false; }
    bar.appendChild(box);
  }
}

/* ------------------------------------- the chief's door for editors */
/* On the chief's desk: where editors' desks connect, who has connected, and
   who is editing which paper next to who has it in Indico. */
/* On the chief's page: papers editors gave up, until the chief dismisses them. */
function givenUpBox(){
  const list = (S.sharing && S.sharing.given_up) || [];
  const box = el("div","card pad"); box.style.marginBottom="18px";
  box.style.borderLeft = "3px solid var(--warn)";
  box.appendChild(el("h2",null, list.length===1 ? "An editor gave up a paper"
    : list.length+" papers given up by editors"));
  box.appendChild(el("p","sub","Each is free again: any editor can take it from "
    +"their desk. Their work so far is in it."));
  const ul = el("ul","people");
  list.forEach(n=>{
    const li = el("li");
    const row = S.papers.find(p=>p.paper_id===n.paper);
    li.appendChild(el("b",null,n.paper));
    li.appendChild(document.createTextNode(
      (row && row.title ? " — "+row.title : "")
      +(n.mode==="qa" ? " · its QA given up by " : " · given up by ")+(n.who||"an editor")
      +" "+whenText(n.at)));
    if(n.reason) li.appendChild(el("div","muted","“"+n.reason+"”"));
    const ok = el("button","plain","Dismiss");
    ok.style.marginLeft="8px";
    ok.onclick = () => dismissGivenUp(n.id);
    li.appendChild(ok);
    ul.appendChild(li);
  });
  box.appendChild(ul);
  if(list.length>1){
    const all = el("button","plain","Dismiss all");
    all.onclick = () => dismissGivenUp("all");
    box.appendChild(all);
  }
  return box;
}

async function dismissGivenUp(id){
  try{
    const d = await api("/api/chief/given-up",{dismiss:id});
    S.sharing.given_up = d.given_up;
    renderWorklist();
  }catch(err){ toast(err.message, true); }
}

/* A toast for each paper given up since the page last looked. */
function noteGivenUp(){
  const list = (S.sharing && S.sharing.given_up) || [];
  const fresh = list.filter(n=>!S.givenUpSeen.has(n.id));
  list.forEach(n=>S.givenUpSeen.add(n.id));
  if(S.givenUpPrimed && fresh.length){
    toast(fresh.map(n=>(n.who||"An editor")+" gave up "+(n.mode==="qa" ? "the QA of " : "")
      +n.paper).join(" · "), true);
  }
  S.givenUpPrimed = true;
}

function sharingPanel(){
  const sh = S.sharing;
  const box = el("div","card pad"); box.style.marginBottom="18px";
  box.appendChild(el("h2",null,"Editors on the network"));
  box.appendChild(el("p","sub","Each editor works on their own computer: their desk "
    +"takes a paper from this one, works on a copy, and sends the work back as they "
    +"go. They never open this folder."));
  const t = el("table","cmp");
  const fact = (k, v) => { const tr = el("tr"); tr.appendChild(el("th",null,k));
    tr.appendChild(el("td","mono",v)); t.appendChild(tr); };
  if(sh.local_only){
    box.appendChild(el("p","muted","This computer only: the desk was started with "
      +"--no-share, so only your own editing desk can take papers. Start it without "
      +"--no-share to let editors on the network join."));
  } else {
    fact("Address", sh.addresses.join("   or   "));
    fact("Join code", sh.code);
    const host = (sh.addresses[0]||"").replace(/^https?:\/\//,"");
    fact("Editors start", "uv run python main.py join "+host+" --code "+sh.code);
    box.appendChild(t);
  }
  if(sh.editors.length){
    const ul = el("ul","people");
    sh.editors.forEach(e=>{
      const li = el("li");
      li.appendChild(el("span","tag "+(e.connected ? "both" : e.connected===false ? "to-paper" : ""),
        e.connected ? "connected" : e.connected===false ? "disconnected" : "not heard from yet"));
      li.appendChild(document.createTextNode(" "+(e.name||"(no name yet)")
        +(e.machine ? " · on "+e.machine : "")+" · last seen "+whenText(e.last_seen)
        +((e.papers||[]).length ? " · has "+e.papers.join(", ") : "")));
      if(!e.indico_id) li.appendChild(el("span","tiny muted"," · no Indico account yet"));
      else if(e.editing_manager) li.appendChild(el("span","tiny muted",
        " · editing manager in Indico"));
      else if(e.paper_editor===false)
        li.appendChild(el("span","bad-text"," · neither a paper editor nor an editing "
          +"manager in Indico: add them to the paper editing team there, or they "
          +"cannot take papers"));
      ul.appendChild(li);
    });
    box.appendChild(el("b",null,"Desks that have connected"));
    box.appendChild(ul);
  } else {
    box.appendChild(el("p","muted","No editor's desk has connected yet."));
  }
  return box;
}

/* On an editor's desk joined to the chief's: the chief's papers, to take. */
async function loadPoolPapers(){
  try{
    const res = await api("/api/pool/papers",{});
    S.poolPapers = res.papers; S.poolYou = res.you || null; S.poolError = "";
  }
  catch(err){ S.poolError = err.message; }
  if(!S.folder) renderWorklist();
}

async function takePaper(paper, btn, mode){
  if(!(S.account && S.account.connected)){
    toast("Paste your Indico token first: the chief editor's desk knows you by "
      +"your Indico account", true);
    const token = document.querySelector("#accountBox input");
    if(token) token.focus();
    return;
  }
  btn.disabled = true; btn.textContent = "Taking…";
  try{
    const res = await api("/api/pool/take",{paper, mode: mode||"edit"});
    await loadWorklist();
    loadPoolPapers();
    toast(mode==="qa" ? paper+" is yours to QA: a copy is on this computer"
      : paper+" is yours: a copy is on this computer");
    openPaper(res.folder);
  }catch(err){
    toast(err.message, true); btn.disabled = false;
    btn.textContent = mode==="qa" ? "Take for QA" : "Take to edit";
    loadPoolPapers();
  }
}

const POOL_SHOW = [["edit","To edit"],["qa","To QA"],["yours","Assigned to you"],
                   ["all","All"]];

function poolPanel(){
  const box = el("div","card pad"); box.style.marginBottom="18px";
  box.appendChild(el("h2",null,"Papers on the chief editor's desk"));
  const where = S.pool.url + (S.pool.pool ? " · "+S.pool.pool : "")
    + (S.pool.event ? " · Indico event "+S.pool.event : "");
  box.appendChild(el("p","sub","Take a paper to work on it here. Your work is sent to "
    +"the chief editor's desk as you go; finishing a paper, or giving it back, frees "
    +"it for the others. ("+where+")"));
  if(!(S.account && S.account.connected))
    box.appendChild(accountBox("Paste your Indico token here once to take papers: the "
      +"chief editor's desk knows you by your Indico account, and assigns you the "
      +"papers you take there. Make one in Indico → My profile → API tokens, scope "
      +"'read:everything'. You never need to open Indico yourself."));
  else box.appendChild(accountBox(""));
  const notEditor = S.poolYou && S.poolYou.why ? S.poolYou.why : "";
  if(notEditor && S.account && S.account.connected){
    box.appendChild(el("p","bad-text",notEditor));
    if(S.poolYou.indico_said)
      box.appendChild(el("p","tiny muted","Asking Indico whether you are an editing "
        +"manager: "+S.poolYou.indico_said));
  } else if(S.poolYou && S.poolYou.role){
    box.appendChild(el("p","tiny muted","In Indico you are "
      +(S.poolYou.role==="editing manager" ? "an editing manager" : "a paper editor")
      +" of this conference."));
  }
  if(S.poolError){
    box.appendChild(el("p","bad-text",S.poolError));
    const retry = el("button",null,"Try again"); retry.onclick = loadPoolPapers;
    box.appendChild(retry);
    if(!S.poolPapers) return box;
  }
  if(!S.poolPapers){
    const r = el("div","row"); r.appendChild(el("span","spin"));
    r.appendChild(el("span",null,"Asking the chief editor's desk…"));
    box.appendChild(r); return box;
  }
  const rows = S.poolPapers;
  const keep = {
    edit: p=>!p.claim && p.take==="edit" && !p.blocked,
    qa: p=>!p.claim && p.take==="qa",
    yours: p=>p.indico && p.indico.yours,
    all: p=>true,
  };
  const filters = el("div","filters");
  POOL_SHOW.forEach(([key,label])=>{
    const n = rows.filter(keep[key]).length;
    const b = el("button",null,label+" ("+n+")");
    b.setAttribute("aria-pressed", S.poolShow===key ? "true":"false");
    b.onclick = () => { S.poolShow = key; renderWorklist(); };
    filters.appendChild(b);
  });
  box.appendChild(filters);
  const shown = rows.filter(keep[S.poolShow] || keep.all);
  if(!shown.length){
    box.appendChild(el("p","muted", S.poolShow==="edit" ? "No paper is waiting to be "
      +"edited right now." : S.poolShow==="qa" ? "No edited paper is waiting for its QA."
      : "No papers here.")); return box;
  }
  const t = el("table","wl"); const hr = el("tr");
  ["Paper","Title","Assigned to","Edited","QA","Being worked on by",""]
    .forEach(h=>hr.appendChild(el("th",null,h)));
  const th = el("thead"); th.appendChild(hr); t.appendChild(th);
  const tb = el("tbody");
  shown.forEach(p=>{
    const tr = el("tr");
    tr.appendChild(el("td","pid",p.paper_id));
    const tt = el("td"); const d = el("div","ttl",p.title||p.paper); d.title = p.title||"";
    tt.appendChild(d); tr.appendChild(tt);
    const ind = el("td");
    if(p.indico) ind.appendChild(el("span","pill who-"+(p.indico.yours ? "you"
      : p.indico.editor ? "other" : "nobody"),
      p.indico.yours ? "You" : p.indico.editor || "Nobody yet"));
    tr.appendChild(ind);
    tr.appendChild(stageCell(editedState(p)));
    tr.appendChild(stageCell(qaState(p)));
    tr.appendChild(el("td",null, !p.claim
      ? (p.blocked && p.indico ? p.indico.editor+" (in Indico)" : "—")
      : (p.claim.mine ? "You" : p.claim.who)+(p.claim.mode==="qa" ? " (QA)" : "")));
    const act = el("td"); act.style.textAlign="right"; act.style.whiteSpace="nowrap";
    if(p.claim && p.claim.mine && p.here){
      const b = el("button",null,"Open"); b.onclick = () => openPaper(p.folder);
      act.appendChild(b);
    } else if(p.claim && p.claim.mine){
      // Yours on the chief's desk, but no copy on this computer (cleared, or
      // taken on another computer with this desk's settings): fetch it again.
      const b = el("button","primary","Download your copy");
      b.title = "The chief editor's desk has this paper as yours, but this computer has "
        +"no copy of it. Download it again and carry on.";
      b.onclick = () => takePaper(p.paper, b, p.claim.mode || "edit");
      act.appendChild(b);
    } else if(!p.claim && p.take==="edit" && p.blocked){
      const s2 = el("span","tiny muted","taken in Indico");
      s2.title = p.blocked+" Ask the chief editor if it should be yours.";
      act.appendChild(s2);
    } else if(!p.claim && p.take && notEditor){
      act.appendChild(el("span","tiny muted","not an editor in Indico"));
    } else if(!p.claim && p.take){
      const b = el("button","primary", p.take==="qa" ? "Take for QA"
        : p.stage==="to_reedit" ? "Take to re-edit" : "Take to edit");
      b.onclick = () => takePaper(p.paper, b, p.take);
      act.appendChild(b);
    } else if(!p.prepared){
      act.appendChild(el("span","tiny muted","not prepared yet"));
    } else if(p.stage==="to_qa" && p.edited_by_you){
      act.appendChild(el("span","tiny muted","you edited it: another editor does its QA"));
    } else if(p.stage==="qa_passed"){
      act.appendChild(el("span","tiny muted","done"));
    }
    tr.appendChild(act);
    tb.appendChild(tr);
  });
  t.appendChild(tb); box.appendChild(t);
  return box;
}
