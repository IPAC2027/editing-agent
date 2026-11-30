/* Cards shared by the tabs: corrections applied, decisions, findings.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ------------------------------------------------------ shared cards */
function appliedCard(a){
  const item = el("div","item "+a.decision);

  const top = el("div","item-top");
  top.appendChild(el("h3",null,a.heading));
  const whereA = whereLabel(a);
  if(whereA) top.appendChild(whereA);
  item.appendChild(top);
  item.appendChild(el("p","why", a.why));

  const ba = el("div","ba");
  const was = el("div","was"); was.appendChild(el("span","lab","As submitted"));
  was.appendChild(document.createTextNode(a.before));
  const now = el("div","now");
  now.appendChild(el("span","lab", a.decision==="reverted" ? "Was corrected to"
                                                           : "Corrected to"));
  now.appendChild(document.createTextNode(a.after || "(removed)"));
  ba.appendChild(was); ba.appendChild(now);
  item.appendChild(ba);

  const acts = el("div","acts");
  if(a.decision==="reverted"){
    acts.appendChild(el("div","decided reverted","↩ Put back as submitted"));
    const redo = el("button","plain","apply it again");
    redo.onclick = () => decide(a.id,"undecided");
    acts.appendChild(redo);
  } else {
    acts.appendChild(el("div","decided applied","✓ Applied"));
    const undo = el("button","no","Put back as submitted");
    undo.onclick = () => decide(a.id,"reverted");
    acts.appendChild(undo);
  }
  if(inSource(a)) acts.appendChild(showInSource(a.id, a.line));
  const id = el("span","checkid"); id.textContent = a.check_id;
  id.title = (a.rule||"") + (a.detail? "\n\n"+a.detail : "");
  acts.appendChild(el("span",null," ")); acts.appendChild(id);
  item.appendChild(acts);

  if(a.note){
    const n = el("div","hasnote");
    n.appendChild(el("b",null,"Your note: "));
    n.appendChild(document.createTextNode(a.note));
    item.appendChild(n);
  }
  item.appendChild(noteEditor(a.note, a.id, "edit"));
  return item;
}

/* A suggestion: accept it, keep the author's text, or accept it in your own
   words ("Modify"). */
function decisionCard(d, index){
  const item = el("div","item "+(d.decision!=="undecided"?d.decision:"")
    + (index===S.cursor?" focus":""));
  item.dataset.index = index;
  item.dataset.id = d.id;

  const top = el("div","item-top");
  top.appendChild(el("h3",null,d.heading));
  const whereD = whereLabel(d);
  if(whereD) top.appendChild(whereD);
  else if(d.kind==="reorder") top.appendChild(el("span","where","reference list"));
  item.appendChild(top);

  item.appendChild(el("p","why", d.why));

  const ba = el("div","ba");
  // Something added where nothing was (a caption's full stop): shown after the
  // words it follows, or the card would read "" becoming ".".
  const lead = !d.before && d.after
    ? "…" + (d.context_before || "").replace(/\s+/g, " ").slice(-40) : "";
  const was = el("div","was"); was.appendChild(el("span","lab","As submitted"));
  was.appendChild(document.createTextNode(lead || d.before));
  const now = el("div","now");
  const mine = d.edited_text!=null;
  now.appendChild(el("span","lab", mine ? "Accepted in your words" : "Proposed"));
  now.appendChild(document.createTextNode(lead + ((mine ? (d.edited_shown || d.edited_text)
                                                       : d.after) || "")
    || "(removed)"));
  ba.appendChild(was); ba.appendChild(now);
  item.appendChild(ba);

  const acts = el("div","acts");
  if(d.decision==="undecided"){
    const yes = el("button","yes","Accept");
    yes.onclick = () => decide(d.id,"accepted");
    const no = el("button","no","Keep as submitted");
    no.onclick = () => decide(d.id,"rejected");
    acts.appendChild(yes); acts.appendChild(no);
  } else {
    const badge = el("div","decided "+d.decision,
      d.decision==="accepted" ? (mine ? "✓ Accepted, your wording" : "✓ Accepted")
                              : "✗ Kept as submitted");
    acts.appendChild(badge);
    const undo = el("button","plain","change");
    undo.onclick = () => decide(d.id,"undecided");
    acts.appendChild(undo);
  }
  if(d.kind!=="reorder"){
    const mod = el("button",null,"Modify…");
    mod.onclick = () => openModify(item, d);
    acts.appendChild(mod);
  }
  if(inSource(d)) acts.appendChild(showInSource(d.id, d.line));
  const why = el("span","checkid"); why.textContent = d.check_id;
  why.title = (d.rule||"") + (d.detail? "\n\n"+d.detail : "");
  acts.appendChild(el("span",null," ")); acts.appendChild(why);
  item.appendChild(acts);

  if(d.note){
    const n = el("div","hasnote");
    n.appendChild(el("b",null,"Your note: "));
    n.appendChild(document.createTextNode(d.note));
    item.appendChild(n);
  }
  item.appendChild(noteEditor(d.note, d.id, "edit"));
  return item;
}

function openModify(item, d){
  if(item.querySelector(".modbox")) return;
  const box = el("div","modbox");
  const replaced = d.modify_before!=null ? d.modify_before : d.before;
  box.appendChild(el("label","tiny muted","Your wording for this change (it replaces “"
    + (replaced.length>60 ? replaced.slice(0,59)+"…" : replaced) + "”):"));
  const ta = el("textarea");
  ta.value = d.edited_text!=null ? d.edited_text
           : (d.modify_after!=null ? d.modify_after : d.after);
  ta.spellcheck = false; ta.className = "mono";
  box.appendChild(ta);
  const row = el("div","row"); row.style.marginTop="8px";
  const save = el("button","primary","Accept in my words");
  save.onclick = async () => {
    try{ S.paper = await api("/api/edit-text",{folder:S.folder,id:d.id,text:ta.value});
         toast("Accepted in your words"); renderPaper(); }
    catch(err){ toast(err.message,true); }
  };
  row.appendChild(save);
  if(d.edited_text!=null){
    const drop = el("button",null,"Back to the proposed text");
    drop.onclick = async () => {
      try{ S.paper = await api("/api/edit-text",{folder:S.folder,id:d.id,text:null});
           renderPaper(); }catch(err){ toast(err.message,true); }
    };
    row.appendChild(drop);
  }
  const cancel = el("button","plain","Cancel"); cancel.onclick = () => box.remove();
  row.appendChild(cancel);
  box.appendChild(row);
  item.querySelector(".acts").after(box);
  ta.focus();
}

function noteEditor(current, id, kind){
  const det = el("details","notebox");
  if(kind==="edit") det.dataset.noteFor = id;
  det.appendChild(el("summary",null, current? "Edit your note" : "Add a note"));
  const ta = el("textarea");
  ta.value = current || "";
  ta.placeholder = "Why you decided this, or anything a colleague should know.";
  det.appendChild(ta);
  const row = el("div","row"); row.style.marginTop="8px";
  const save = el("button","primary","Save note");
  save.onclick = async () => {
    try{
      if(kind==="edit") await api("/api/edit-note",{folder:S.folder,id,note:ta.value});
      else await api("/api/finding",{folder:S.folder,key:id,note:ta.value});
      toast("Note saved");
      await refresh();
    }catch(err){ toast(err.message, true); }
  };
  row.appendChild(save);
  det.appendChild(row);
  return det;
}

async function decide(id, decision){
  try{
    S.paper = await api("/api/decide",{folder:S.folder,id,decision});
    if(S.tab==="body" && decision!=="undecided" && decision!=="reverted"){
      const list = bodyDecisions();
      const next = list.findIndex((d,i)=> i>S.cursor && d.decision==="undecided");
      S.cursor = next>=0 ? next : Math.min(S.cursor+1, Math.max(0,list.length-1));
    }
    renderPaper();
    focusCursor();
  }catch(err){ toast(err.message, true); }
}

async function decideMany(ids, decision){
  try{
    for(const id of ids){
      S.paper = await api("/api/decide",{folder:S.folder,id,decision});
    }
    renderPaper();
    toast(ids.length+(decision==="accepted"?" accepted":" kept as submitted"));
  }catch(err){ toast(err.message, true); }
}

/* Scroll a node to the middle of the panel it scrolls in, not the page. */
function scrollWithin(node, smooth){
  if(!node) return;
  let box = node.parentElement;
  while(box && box!==document.body){
    const style = getComputedStyle(box);
    if(/(auto|scroll)/.test(style.overflowY) && box.scrollHeight>box.clientHeight) break;
    box = box.parentElement;
  }
  if(!box || box===document.body){ node.scrollIntoView({block:"center", behavior:smooth?"smooth":"auto"}); return; }
  const top = node.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
  box.scrollTo({top:Math.max(0, top - box.clientHeight/3), behavior:smooth?"smooth":"auto"});
}

function focusCursor(){
  const sel = S.tab==="refs" ? '.ref[data-index="'+S.cursor+'"]'
                             : '.item[data-index="'+S.cursor+'"]';
  scrollWithin(document.querySelector(sel), true);
}

const OWNER_GROUPS = [
  ["author","Only the author can fix these",
   "The agent will not touch these, because fixing them needs information it "
   +"does not have. They go into the letter unless you tick them off."],
  ["editor","For you to check",
   "Judgement calls and things the agent could not verify."],
  ["tool","For the record",
   "What the agent did, and which checks could not run. Nothing to do here."],
];

function findingCard(f){
  const item = el("div","item"+(f.handled?" handled":""));
  const top = el("div","item-top");
  top.appendChild(el("span","sevdot "+f.severity));
  top.appendChild(el("h3",null,f.heading));
  if(f.line){
    const where = el("span","where","line "+f.line);
    if(S.tab==="body" && S.paper.body && S.paper.body.editable){
      where.classList.add("link"); where.title = "Show it in the source";
      where.onclick = () => jumpToOrigLine(f.line);
    }
    top.appendChild(where);
  }
  top.appendChild(el("span","pill count", f.severity_word));
  item.appendChild(top);

  item.appendChild(el("p","why", f.why));
  if(f.detail){
    const d = el("p","why"); d.style.color="var(--ink)";
    d.textContent = f.detail; item.appendChild(d);
  }
  if(f.original){
    const ba = el("div","ba"); ba.style.gridTemplateColumns="1fr";
    const was = el("div","was"); was.appendChild(el("span","lab","In the paper"));
    was.appendChild(document.createTextNode(f.original));
    ba.appendChild(was);
    if(f.suggested){
      const now = el("div","now"); now.appendChild(el("span","lab","Suggested"));
      now.appendChild(document.createTextNode(f.suggested)); ba.appendChild(now);
    }
    item.appendChild(ba);
  }

  const acts = el("div","acts");
  const lab = el("label","opt"); lab.style.margin="0";
  const cb = el("input"); cb.type="checkbox"; cb.checked=!!f.handled;
  cb.onchange = async () => {
    try{ await api("/api/finding",{folder:S.folder,key:f.key,handled:cb.checked});
      await refresh(); }catch(err){ toast(err.message,true); cb.checked=!cb.checked; }
  };
  lab.appendChild(cb);
  lab.appendChild(el("span",null, f.owner==="author"
    ? "I have handled this — leave it out of the letter"
    : "I have checked this"));
  acts.appendChild(lab);
  const cid = el("span","checkid"); cid.textContent = f.check_id; acts.appendChild(cid);
  item.appendChild(acts);

  if(f.note){
    const n = el("div","hasnote");
    n.appendChild(el("b",null,"Your note: "));
    n.appendChild(document.createTextNode(f.note));
    item.appendChild(n);
  }
  item.appendChild(noteEditor(f.note, f.key, "finding"));
  return item;
}

function findingGroups(host, items){
  OWNER_GROUPS.forEach(([owner,title,blurb])=>{
    const list = items.filter(f=>f.owner===owner);
    if(!list.length) return;
    const g = el("div","group");
    g.appendChild(el("h2",null,title+" ("+list.length+")"));
    g.appendChild(el("p",null,blurb));
    list.forEach(f=>g.appendChild(findingCard(f)));
    host.appendChild(g);
  });
}
