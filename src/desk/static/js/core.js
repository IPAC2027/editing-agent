/* State, small helpers, talking to the desk, and who is editing a paper.
   Loaded first: every other file uses S, $, el, api and toast.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ------------------------------------------------------------------ state */
const S = {
  root:"", editor:"", papers:[], filter:"all", whose:"any", indico:null,
  folder:null, paper:null, tab:"names", cursor:0, job:null, refFilter:"all", side:"review",
  showApplied:false, givenUpSeen:new Set(), givenUpPrimed:false,
  chief:null, chiefPapers:null, chiefLoading:false, chiefError:"", chiefListOpen:null,
  sharing:null, pool:null, poolPapers:null, poolYou:null, poolError:"", poolShow:"edit", manageShow:"all",
  account:null, indicoSync:null, conn:null, deskDown:false, freedSeen:new Set(), placeKey:null,
  file:null, fileView:null, fileScroll:0, fileMine:null, treeShut:new Set(), showTree:true,
};
try{ S.showTree = localStorage.getItem("desk.showTree") !== "0"; }catch(_){}

const $  = (s, r=document) => r.querySelector(s);
const el = (t, cls, txt) => { const n=document.createElement(t);
  if(cls) n.className=cls; if(txt!=null) n.textContent=txt; return n; };
const esc = (s) => String(s==null?"":s);

function toast(msg, bad){
  const t = el("div","toast"+(bad?" bad":""),msg);
  document.body.appendChild(t);
  setTimeout(()=>t.remove(), bad?5200:2400);
}

async function api(path, body){
  const opts = body===undefined ? {} :
    {method:"POST", headers:{"Content-Type":"application/json"},
     body:JSON.stringify(body)};
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch(_) {}
  if(res.status===409 && data && data.claim && S.paper){
    // Another desk is editing this paper: show who, without a reload that
    // would throw away what the editor was typing.
    S.paper.claim = data.claim; showClaim();
  }
  if(!res.ok || (data && data.error)){
    throw new Error((data && data.error) || ("Request failed ("+res.status+")"));
  }
  return data;
}

/* ---------------------------------------------- who is editing a paper */
/* A paper is claimed by an editor's first change, so two desks on a shared
   folder never write over each other. Indico still decides whose paper it is. */
function claimNotice(c){
  if(S.pool && c) return poolClaimNotice(c);
  const box = el("div","held claim");
  box.id = "claimBox";
  if(!c){ box.hidden = true; return box; }
  if(c.state==="mine"){
    box.classList.add("you");
    box.appendChild(el("b",null,"You are editing this paper."));
    box.appendChild(el("span",null,"Other editors see it as taken until you "
      +"finish it or let it go."));
    const go = el("button","plain","Let it go");
    go.onclick = () => claimAction("release");
    box.appendChild(go);
  } else {
    box.classList.add("other");
    box.appendChild(el("b",null,c.who+" is editing this paper."));
    box.appendChild(el("span",null,"You can read everything, but your changes "
      +"are not saved while they have it."));
    if(c.since) box.appendChild(el("span","tiny muted","Since "+whenText(c.since)
      +(c.machine ? " · on "+c.machine : "")));
    const take = el("button","plain","Take it over");
    take.onclick = () => {
      if(!confirm("Take "+(S.paper.paper_id||"this paper")+" over from "+c.who+"?\n\n"
        +"Do this only if they have finished with it or agreed. Their saved work "
        +"stays; any change they make after this is refused.")) return;
      claimAction("take_over");
    };
    box.appendChild(take);
  }
  return box;
}

/* On a desk joined to the chief's, the claim that counts is on the chief's
   desk; this copy is either still the editor's or given back. */
function poolClaimNotice(c){
  const box = el("div","held claim"); box.id = "claimBox";
  const s = (S.paper && S.paper.sync) || {};
  const qa = s.mode==="qa", q = (S.paper && S.paper.qa) || {};
  if(c.state==="mine"){
    box.classList.add("you");
    box.appendChild(el("b",null, qa ? "You have this paper for QA on the chief editor's desk."
      : "You have this paper on the chief editor's desk."));
    if(qa) box.appendChild(el("span",null,"Edited by "+(S.paper.editor||"another editor")
      +". Check the editing, then pass or fail its QA with the buttons at the bottom."));
    else if(q.status==="failed") box.appendChild(el("span","bad-text","QA failed ("
      +(q.by||"an editor")+", "+whenText(q.at)+"): "+q.note+" Fix this, then finish the "
      +"paper again: it goes back for QA."));
    box.appendChild(el("span", s.error ? "bad-text" : null,
      s.error ? "Not sent yet: "+s.error
      : s.dirty ? "Your latest changes go to the chief editor's desk in a few seconds."
      : s.sent_at ? "Your work was sent to the chief editor's desk "+whenText(s.sent_at)+"."
      : "Your changes are sent to the chief editor's desk as you work."));
    const send = el("button","plain","Send now");
    send.onclick = () => claimAction("send");
    const give = el("button","plain", qa ? "Give up this QA" : "Give up this paper");
    give.onclick = () => {
      $("#giveUpTitle").textContent = "Give up "+(S.paper.paper_id||"this paper")+"?";
      $("#giveUpReason").value = "";
      $("#dlgGiveUp").showModal();
    };
    box.appendChild(send); box.appendChild(give);
  } else {
    box.classList.add("other");
    box.appendChild(el("b",null,"This copy is no longer yours on the chief editor's desk."));
    box.appendChild(el("span",null, s.error ||
      "You can read it. To change it, take the paper again: you get the chief's "
      +"latest version."));
    const take = el("button","plain","Take it again");
    take.onclick = () => claimAction("take");
    box.appendChild(take);
  }
  return box;
}

function showClaim(){
  const old = $("#claimBox");
  if(old) old.replaceWith(claimNotice(S.paper && S.paper.claim));
}

async function claimAction(action, extra){
  try{
    const data = await api("/api/claim",Object.assign({folder:S.folder, action}, extra||{}));
    if(data.pool_error){ toast(data.pool_error, true); }
    else if(action==="release" && S.pool){
      // Given up: back to the list, where it is free for the others now.
      toast("Given up — "+(data.paper_id||"the paper")+" is free for another editor");
      await loadWorklist(); backToList(); return;
    }
    S.paper = data;
    if(S.paper.screened) renderPaper(); else renderUnprepared();
    if(data.pool_error) return;
    toast(action==="send" ? "Sent to the chief editor's desk"
          : action==="release" ? "Let go — anyone can pick this paper up now"
          : "This paper is yours to edit now");
  }catch(err){ toast(err.message, true); }
}

$("#dlgGiveUp").addEventListener("close", () => {
  if($("#dlgGiveUp").returnValue !== "ok") return;
  claimAction("release", {reason: $("#giveUpReason").value.trim()});
});
