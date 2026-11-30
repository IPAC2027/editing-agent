/* QA, finishing a paper, and moving between papers (buttons and keys).

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ------------------------------------------------------------------ QA */
/* A paper taken for QA: the editor checks the editing, then passes it, or
   fails it back to the editors with a note for whoever re-edits it. */
$("#btnQaPass").onclick = () => {
  if(!confirm("Pass the QA of "+(S.paper.paper_id||"this paper")+"?\n\nIt is then done: "
    +"nothing further is needed from the editors.")) return;
  qaVerdict("passed", "");
};
$("#btnQaFail").onclick = () => {
  $("#qaFailTitle").textContent = "Fail the QA of "+(S.paper.paper_id||"this paper")+"?";
  $("#qaFailNote").value = "";
  $("#dlgQaFail").showModal();
};
$("#dlgQaFail").addEventListener("close", () => {
  if($("#dlgQaFail").returnValue !== "ok") return;
  qaVerdict("failed", $("#qaFailNote").value.trim());
});

async function qaVerdict(verdict, note){
  const id = S.paper.paper_id || "The paper";
  try{
    const res = await api("/api/qa", {folder:S.folder, verdict, note});
    if(res.pool_error) toast(res.pool_error, true);
    else toast(verdict==="passed" ? "QA passed: "+id+" is done"
      : "QA failed: "+id+" is back with the editors to re-edit");
    await loadWorklist(); backToList(); loadPoolPapers();
  }catch(err){ toast(err.message, true); }
}

/* ------------------------------------------------------------- finish */
$("#btnFinish").onclick = () => {
  const c = S.paper.counts;
  const box = $("#finishSummary");
  box.innerHTML = "";
  const ul = el("ul");
  const add = (t) => ul.appendChild(el("li",null,t));
  add(c.applied+" correction(s) applied automatically");
  add(c.accepted+" suggestion(s) accepted, "+c.rejected+" kept as submitted");
  if(c.to_decide) add(c.to_decide+" suggestion(s) still undecided — these will be "
    +"left as the author wrote them");
  if(c.must_fix) add(c.must_fix+" problem(s) for the author");
  if(c.my_notes) add(c.my_notes+" note(s) of your own");
  if(c.my_edits) add(c.my_edits+" line(s) you changed yourself");
  box.appendChild(ul);
  if(theirs(S.paper)){
    box.appendChild(el("p","held other", S.paper.indico.editor+" has this paper in "
      +"Indico. Agree with them who answers the author before anything is sent."));
  }
  const radios = document.getElementsByName("closeStatus");
  radios[c.must_fix || c.my_notes ? 1 : 0].checked = true;
  $("#dlgFinish").showModal();
};

$("#dlgFinish").addEventListener("close", async (e) => {
  if($("#dlgFinish").returnValue !== "ok") return;
  const status = [...document.getElementsByName("closeStatus")]
    .find(r=>r.checked).value;
  try{
    const res = await api("/api/close",{folder:S.folder,status,editor:S.editor});
    const body = $("#doneBody"); body.innerHTML = "";
    $("#doneTitle").textContent = status==="done"
      ? "Finished — ready for the proceedings"
      : "Sent back to the author";
    body.appendChild(el("p",null,"Written next to the author's files:"));
    const ul = el("ul");
    res.written.forEach(n=>ul.appendChild(el("li",null,n)));
    body.appendChild(ul);
    if(S.pool){
      body.appendChild(el("p", res.pool_error ? "bad-text" : "tiny muted",
        res.pool_error || "Sent to the chief editor's desk and given back, so "
          +"another editor can pick it up. You can read your copy here until "
          +"the desk is next started."));
    } else {
      body.appendChild(el("p","tiny muted",
        "You can reopen this paper at any time. It is no longer marked as "
        +"yours, so another editor can pick it up."));
    }
    await loadWorklist();
    $("#dlgDone").showModal();
  }catch(err){ toast(err.message, true); }
});

$("#btnBackToList").onclick = () => { $("#dlgDone").close(); backToList(); };
$("#btnGoNext").onclick = () => { $("#dlgDone").close(); goRelative(1, true); };

/* ---------------------------------------------------------- navigation */
function goRelative(delta, preferUnfinished){
  let i = S.papers.findIndex(x=>x.folder===S.folder);
  if(i<0) { backToList(); return; }
  if(preferUnfinished){
    const open = (x) => x.status!=="done" && !theirs(x) && !(x.hold && !x.hold.over);
    for(let k=i+1;k<S.papers.length;k++){
      if(open(S.papers[k])){ openPaper(S.papers[k].folder); return; }
    }
    for(let k=0;k<i;k++){
      if(open(S.papers[k])){ openPaper(S.papers[k].folder); return; }
    }
    toast(S.indico ? "Every paper not held by another editor is finished"
                   : "Every paper is finished");
    backToList(); return;
  }
  const j = i+delta;
  if(j<0 || j>=S.papers.length) return;
  openPaper(S.papers[j].folder);
}
$("#btnPrev").onclick = () => goRelative(-1);
$("#btnNext").onclick = () => goRelative(1);

document.addEventListener("keydown", (e)=>{
  if(e.metaKey||e.ctrlKey||e.altKey) return;
  const t = e.target;
  if(t && (t.tagName==="INPUT"||t.tagName==="TEXTAREA"||t.tagName==="SELECT")) return;
  if(document.querySelector("dialog[open]")) return;
  if(!S.paper || !S.paper.screened) return;
  if(["1","2","3","4"].includes(e.key)){
    e.preventDefault(); S.tab = TABS[+e.key-1][0]; S.cursor = 0; renderPaper(); return;
  }
  const move = (list, delta) => {
    S.cursor = Math.max(0, Math.min(S.cursor+delta, list.length-1));
    renderPaper(); focusCursor();
  };
  if(S.tab==="body"){
    const list = bodyDecisions();
    if(!list.length) return;
    const cur = list[S.cursor];
    if(e.key==="a" && cur){ e.preventDefault(); decide(cur.id,"accepted"); }
    else if(e.key==="r" && cur){ e.preventDefault(); decide(cur.id,"rejected"); }
    else if(e.key==="j"){ e.preventDefault(); move(list, 1); }
    else if(e.key==="k"){ e.preventDefault(); move(list, -1); }
    else if(e.key==="n"){
      const node = document.querySelector('.item[data-index="'+S.cursor+'"] .notebox');
      if(node){ e.preventDefault(); node.open=true; node.querySelector("textarea").focus(); }
    }
  } else if(S.tab==="refs"){
    const rows = visibleRefRows();
    if(!rows.length) return;
    const cur = rows[S.cursor];
    const decidable = cur && cur.edit_id && !cur.auto && cur.own==null;
    if(e.key==="a" && decidable){ e.preventDefault(); refDecide(cur,"accepted"); }
    else if(e.key==="r" && decidable){ e.preventDefault(); refDecide(cur,"rejected"); }
    else if(e.key==="e" && cur){
      const node = document.querySelector('.ref[data-index="'+S.cursor+'"]');
      if(node){ e.preventDefault(); openRefEditor(node, cur); }
    }
    else if(e.key==="j"){ e.preventDefault(); move(rows, 1); }
    else if(e.key==="k"){ e.preventDefault(); move(rows, -1); }
  }
});
