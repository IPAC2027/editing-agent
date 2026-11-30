/* Tab 2: references, as submitted beside the result.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ------------------------------------------------- tab 2: references */
/* Each reference as written, beside what it becomes. Green: rewritten in
   Appendix B's layout with nothing missing. Red: something the desk cannot
   put right by itself. Grey: already right. */
const REF_FILTERS = [
  ["all","All"], ["undecided","To decide"], ["fixed","Fixed"],
  ["problem","Problems"], ["ok","Already right"],
];

function refMatches(r, f){
  if(f==="all") return true;
  if(f==="undecided") return (r.suggest_ids||[]).length>0 && r.decision==="undecided" && r.own==null;
  return r.status===f;
}
const visibleRefRows = () => ((S.paper.references||{}).rows||[])
  .filter(r=>refMatches(r, S.refFilter||"all"));

function tabRefs(host){
  const R = S.paper.references || {rows:[], counts:{}};
  const rows = R.rows || [];
  const g = el("div","group");
  g.appendChild(el("h2",null,"The reference list"));
  const intro = {
    bibitem: "Each \\bibitem as the author wrote it (left), beside the same reference in "
      +"Appendix B's layout, written as LaTeX (right). Accepting puts the right-hand text in "
      +"the reviewed source.",
    word: "Each reference as the author wrote it (left), beside the same reference in "
      +"Appendix B's layout (right). What you accept goes into the Word file as a tracked change.",
    bib: "Each .bib entry as the author wrote it (left), beside the entry with the fields the "
      +"JACoW bibliography style needs (right). “Prints as” is the reference as it will appear "
      +"in the paper. What you accept goes into the reviewed .bib.",
  }[R.origin] || "Each reference as the author wrote it, beside the same reference in "
      +"Appendix B's layout.";
  g.appendChild(el("p",null,intro));
  const legend = el("div","reflegend");
  [["fixed","Rewritten, nothing missing: accept it, edit it, or keep the author's"],
   ["problem","Something the desk cannot put right by itself (a missing part, an unknown "
     +"kind, a wrong DOI): edit it yourself, or leave it for the author"],
   ["ok","Already in the layout"]].forEach(([cls,text])=>{
    const s = el("span","lg "+cls); s.appendChild(el("i")); s.appendChild(document.createTextNode(text));
    legend.appendChild(s);
  });
  g.appendChild(legend);
  host.appendChild(g);

  if(!R.recorded && S.paper.screened){
    const box = el("div","held other");
    box.appendChild(el("b",null,"Prepared with an older version of the desk."));
    box.appendChild(el("span",null, S.pool
      ? "Its references were not recorded one by one. Ask the chief editor to prepare it again."
      : "Its references were not recorded one by one. Prepare it again to see them side by "
        +"side — your decisions and notes are kept."));
    if(!S.pool){
      const b = el("button","plain","Prepare it again");
      b.onclick = () => prepare({folder:S.folder});
      box.appendChild(b);
    }
    host.appendChild(box);
    // What there is: the reference changes as cards.
    S.paper.decisions.filter(d=>d.scope==="reference").forEach(d=>host.appendChild(decisionCard(d,-1)));
    return;
  }
  if(!rows.length){
    const e = el("div","empty"); e.appendChild(el("b",null,"No reference list found"));
    e.appendChild(el("div",null,"The desk found no \\bibitem, .bib entry or numbered reference in this paper."));
    host.appendChild(e);
  }

  if(R.reorder) host.appendChild(decisionCard(R.reorder, -1));

  if(rows.length){
    const bar = el("div","filters");
    REF_FILTERS.forEach(([key,label])=>{
      const n = rows.filter(r=>refMatches(r,key)).length;
      if(key!=="all" && !n) return;
      const b = el("button",null,label+" ("+n+")");
      b.setAttribute("aria-pressed", (S.refFilter||"all")===key ? "true" : "false");
      b.onclick = () => { S.refFilter = key; S.cursor = 0; renderPaper(); };
      bar.appendChild(b);
    });
    const greens = rows.filter(r=>r.status==="fixed" && refMatches(r,"undecided"));
    if(greens.length>1){
      const all = el("button","yes","Accept all "+greens.length+" green");
      all.title = "Accept every green rewrite still to decide. Each one can be changed afterwards.";
      all.onclick = () => decideMany(greens.flatMap(r=>r.suggest_ids), "accepted");
      bar.appendChild(all);
    }
    host.appendChild(bar);
    const hint = el("div","keyhint");
    hint.innerHTML = 'Keyboard: <kbd>a</kbd> accept · <kbd>r</kbd> keep as submitted '
      + '· <kbd>e</kbd> edit · <kbd>j</kbd>/<kbd>k</kbd> move';
    host.appendChild(hint);
  }

  const lists = R.list_findings || [];
  if(lists.length){
    const det = el("details","autobox");
    const sum = el("summary");
    sum.appendChild(el("b",null,"About the list as a whole ("+lists.length+")"));
    sum.appendChild(el("span","sub2","citation order, unresolved citations, the bibliography style"));
    det.appendChild(sum);
    const inner = el("div","inner");
    lists.forEach(f=>inner.appendChild(findingCard(f)));
    det.appendChild(inner);
    host.appendChild(det);
  }

  visibleRefRows().forEach((r,i)=>host.appendChild(refRow(r,i)));
}

const STATUS_WORDS_REF = {fixed:"Fixed", problem:"Problem", ok:"Already right"};

function refRow(r, index){
  const row = el("div","ref "+r.status
    + ((r.decision==="rejected"||r.decision==="reverted") && r.own==null ? " kept" : "")
    + (r.own!=null ? " own" : "") + (index===S.cursor ? " focus" : ""));
  row.dataset.index = index;
  row.dataset.ref = r.id;

  const top = el("div","ref-top");
  top.appendChild(el("span","num", r.origin==="word" ? "["+r.n+"]" : "["+r.n+"]"));
  if(r.origin!=="word") top.appendChild(el("span","where", r.key));
  if(r.kind) top.appendChild(el("span","kind", r.kind));
  top.appendChild(el("span","pill st-"+(r.own!=null ? "warn" : {fixed:"good",problem:"bad",ok:"none"}[r.status]),
    r.own!=null ? "Your version" : STATUS_WORDS_REF[r.status]));
  if(r.edit_id && r.own==null){
    if(r.auto) top.appendChild(el("span","decided "+r.decision,
      r.decision==="reverted" ? "↩ Put back as submitted" : "✓ Applied"));
    else if(r.decision!=="undecided") top.appendChild(el("span","decided "+r.decision,
      r.decision==="accepted" ? "✓ Accepted" : "✗ Kept as submitted"));
  }
  if(r.parsed_by==="model") top.appendChild(el("span","pill st-info","read by the local model"));
  row.appendChild(top);

  const grid = el("div","ref-grid");
  const left = el("div","src-col"); left.appendChild(el("div","lab","As written"));
  const right = el("div","res");
  let result = null, label = "";
  if(r.own!=null){ result = r.own; label = "Your version"; }
  else if(r.edit_id){ result = r.proposed;
    label = r.origin==="bib" ? "Entry for the JACoW style" : "Appendix B"; }
  if(result!=null){
    const d = tokenDiff(r.source, result);
    const latex = r.origin !== "word";
    left.appendChild(diffNode(d.a, "del", latex));
    right.appendChild(el("div","lab",label));
    right.appendChild(diffNode(d.b, "ins", latex));
  } else {
    left.appendChild(diffNode([[r.source,false]], "", r.origin !== "word"));
    right.appendChild(el("div","lab","Appendix B"));
    const t = el("div","reftext muted-box");
    if(r.status==="ok") t.textContent = "No change needed: already in Appendix B's layout.";
    else{
      t.textContent = "The desk could not rewrite this reference by itself.";
      if(r.text && r.text!==r.source){
        t.appendChild(el("div","nearest","Nearest it got: "+r.text));
      }
    }
    right.appendChild(t);
  }
  if(r.origin==="bib" && r.text && result!=null){
    const pr = el("div","prints"); pr.appendChild(el("b",null,"Prints as: "));
    pr.appendChild(document.createTextNode(r.text)); right.appendChild(pr);
  }
  grid.appendChild(left); grid.appendChild(right);
  row.appendChild(grid);

  const meta = el("div","refmeta");
  if(r.missing.length){
    const m = el("div","missing");
    m.textContent = "Missing: "+r.missing.map(x=>x.replace(/_/g," ")).join(", ")
      + " — no registry had "+(r.missing.length===1?"it":"them")+"; it is never invented.";
    meta.appendChild(m);
  }
  r.problems.forEach(pb=>{
    const line = el("div","prob "+(pb.severity||"warning"));
    line.appendChild(el("span","sevdot "+(pb.severity==="error"?"error":"warning")));
    line.appendChild(document.createTextNode(" "+pb.message));
    if(pb.key){
      const lab = el("label","inline");
      const cb = el("input"); cb.type="checkbox"; cb.checked=!!pb.handled;
      cb.onchange = async () => {
        try{ await api("/api/finding",{folder:S.folder,key:pb.key,handled:cb.checked}); await refresh(); }
        catch(err){ toast(err.message,true); cb.checked=!cb.checked; }
      };
      lab.appendChild(cb); lab.appendChild(document.createTextNode(" handled"));
      line.appendChild(lab);
    }
    meta.appendChild(line);
  });
  if(r.changes.length && r.own==null && r.edit_id)
    meta.appendChild(el("div","tiny muted","Changed: "+r.changes.join("; ")));
  if(r.sources.length) meta.appendChild(el("div","tiny muted","Values from "+r.sources.join(", ")+"."));
  if(meta.childNodes.length) row.appendChild(meta);

  const acts = el("div","acts");
  if(r.own==null && r.edit_id && !r.auto){
    if(r.decision==="undecided"){
      const yes = el("button","yes","Accept"); yes.onclick = () => refDecide(r,"accepted");
      const no = el("button","no","Keep as submitted"); no.onclick = () => refDecide(r,"rejected");
      acts.appendChild(yes); acts.appendChild(no);
    } else {
      const ch = el("button","plain","change"); ch.onclick = () => refDecide(r,"undecided");
      acts.appendChild(ch);
    }
  }
  if(r.own==null && r.edit_id && r.auto){
    const b = r.decision==="reverted" ? el("button","plain","apply it again")
                                      : el("button","no","Put back as submitted");
    b.onclick = () => refDecide(r, r.decision==="reverted" ? "undecided" : "reverted");
    acts.appendChild(b);
  }
  const edit = el("button",null, r.own!=null ? "Edit my version…" : "Edit…");
  edit.onclick = () => openRefEditor(row, r);
  acts.appendChild(edit);
  if(r.own!=null){
    const drop = el("button","plain","Drop my version");
    drop.onclick = () => saveRefText(r, null);
    acts.appendChild(drop);
  }
  row.appendChild(acts);
  row.onclick = (e) => {
    if(e.target.closest("button,textarea,input,label,a")) return;
    if(S.cursor!==index){ S.cursor = index;
      document.querySelectorAll(".ref.focus").forEach(n=>n.classList.remove("focus"));
      row.classList.add("focus"); }
  };
  return row;
}

/* A reference's changes are decided together: the whole rewrite, or the
   narrow fixes inside it when there is no rewrite. */
async function refDecide(r, decision){
  try{
    const calls = [];
    (r.suggest_ids||[]).forEach(id=>calls.push([id, decision==="reverted" ? "rejected" : decision]));
    (r.auto_ids||[]).forEach(id=>calls.push([id,
      (decision==="rejected" || decision==="reverted") ? "reverted" : "undecided"]));
    for(const [id, d] of calls){
      S.paper = await api("/api/decide",{folder:S.folder,id,decision:d});
    }
    if(decision==="accepted" || decision==="rejected"){
      const rows = visibleRefRows();
      const next = rows.findIndex((x,i)=> i>S.cursor && refMatches(x,"undecided"));
      if(next>=0) S.cursor = next;
      else S.cursor = Math.min(S.cursor, Math.max(0, rows.length-1));
    }
    renderPaper(); focusCursor();
  }catch(err){ toast(err.message, true); }
}

function openRefEditor(row, r){
  if(row.querySelector(".modbox")) { row.querySelector(".modbox textarea").focus(); return; }
  const box = el("div","modbox");
  box.appendChild(el("label","tiny muted", {
    bibitem:"The reference as LaTeX, without its \\bibitem{"+r.key+"} — it replaces the whole reference.",
    word:"The reference as it should read — it replaces the whole reference, as a tracked change.",
    bib:"The whole .bib entry, from @type{"+r.key+", to its closing brace.",
  }[r.origin] || "The reference as it should read."));
  const ta = el("textarea"); ta.className = "mono"; ta.spellcheck = false;
  ta.value = r.own!=null ? r.own : (r.edit_id && r.proposed ? r.proposed : r.source);
  ta.rows = Math.min(14, Math.max(3, Math.ceil(ta.value.length/90) + (ta.value.match(/\n/g)||[]).length));
  box.appendChild(ta);
  if(r.text && r.edit_id==="" && r.status==="problem"){
    const hint = el("div","tiny muted","Appendix B's layout for it, as far as the desk got: "+r.text);
    box.appendChild(hint);
  }
  const bar = el("div","row"); bar.style.marginTop="8px";
  const save = el("button","primary","Save my version");
  save.onclick = () => saveRefText(r, ta.value);
  const cancel = el("button","plain","Cancel"); cancel.onclick = () => box.remove();
  bar.appendChild(save); bar.appendChild(cancel);
  box.appendChild(bar);
  row.appendChild(box);
  ta.focus();
}

async function saveRefText(r, text){
  try{
    S.paper = await api("/api/ref-text",{folder:S.folder, ref:r.id, text});
    toast(text==null ? "Your version dropped" : "Saved: your version of ["+r.n+"]");
    renderPaper(); focusCursor();
  }catch(err){ toast(err.message, true); }
}

/* Word-level differences, so the eye goes to what changed. */
function tokenDiff(a, b){
  // A tie (~) is a space for the eye: "G.~J.~Portmann" is "G. J. Portmann".
  const split = (s) => (s||"").split(/([\s~]+)/).filter(x=>x!=="");
  const A = split(a), B = split(b);
  const key = (t) => /^[\s~]+$/.test(t) ? " " : t;
  const n = A.length, m = B.length;
  if(!n || !m || n*m > 400000) return {a:A.map(t=>[t,!!m]), b:B.map(t=>[t,!!n])};
  const L = Array.from({length:n+1}, ()=>new Uint16Array(m+1));
  for(let i=n-1;i>=0;i--) for(let j=m-1;j>=0;j--)
    L[i][j] = key(A[i])===key(B[j]) ? L[i+1][j+1]+1 : Math.max(L[i+1][j], L[i][j+1]);
  const outA = [], outB = []; let i = 0, j = 0;
  while(i<n && j<m){
    if(key(A[i])===key(B[j])){ outA.push([A[i],false]); outB.push([B[j],false]); i++; j++; }
    else if(L[i+1][j]>=L[i][j+1]){ outA.push([A[i],true]); i++; }
    else { outB.push([B[j],true]); j++; }
  }
  while(i<n) outA.push([A[i++],true]);
  while(j<m) outB.push([B[j++],true]);
  return {a:outA, b:outB};
}

function diffNode(tokens, cls, latex){
  const box = el("div","reftext");
  const hl = {math:false};
  tokens.forEach(([t,changed])=>{
    const node = latex ? paint(t, 0, texTokens(t, hl)) : document.createTextNode(t);
    if(changed && cls && /[^\s~]/.test(t)){ const w = el("span",cls); w.appendChild(node);
      box.appendChild(w); }
    else box.appendChild(node);
  });
  return box;
}

function gotoRef(id){
  S.tab = "refs"; S.refFilter = "all";
  const rows = visibleRefRows();
  const i = rows.findIndex(r=>r.id===id);
  S.cursor = i>=0 ? i : 0;
  renderPaper(); focusCursor();
}
