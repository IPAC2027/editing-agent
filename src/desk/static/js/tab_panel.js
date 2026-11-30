/* Tab 4: the editor's panel (tags, letter, notes, files).

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* --------------------------------------------- tab 4: editor's panel */
function tabPanel(host){
  tagsSection(host);
  letterSection(host);
  notesSection(host);
  filesSection(host);
}

const TAG_COLOURS = ["red","orange","yellow","violet","pink","green","brown"];

function tagsSection(host){
  const T = S.paper.tags;
  if(!T) return;
  const g = el("div","group");
  g.appendChild(el("h2",null,"JACoW tags"));
  g.appendChild(el("p",null,"The editorial tags for this paper, proposed from what was "
    +"corrected and what the author must fix. Tick or untick any of them. The desk does not "
    +"write to Indico: copy the codes into the paper's revision there."));
  const card = el("div","card pad");
  const chosenRow = el("div","row tagrow");
  if(T.chosen.length){
    T.chosen.forEach(code=>{
      const t = T.vocabulary.find(v=>v.code===code) || {colour:""};
      const chip = el("span","tagc "+(TAG_COLOURS.includes(t.colour)?t.colour:""), code);
      chip.title = t.title || "";
      chosenRow.appendChild(chip);
    });
    const copy = el("button",null,"Copy the codes");
    copy.onclick = async () => {
      const text = T.chosen.join(", ");
      try{ await navigator.clipboard.writeText(text); toast("Copied: "+text); }
      catch(_){ toast(text); }
    };
    chosenRow.appendChild(copy);
  } else chosenRow.appendChild(el("span","muted","No tag chosen yet."));
  if(Object.keys(T.explicit || {}).length){
    const reset = el("button","plain","Back to the proposed tags");
    reset.onclick = async () => {
      try{ S.paper = await api("/api/tags",{folder:S.folder, reset:true}); renderPaper(); }
      catch(err){ toast(err.message,true); }
    };
    chosenRow.appendChild(reset);
  }
  card.appendChild(chosenRow);

  const fams = el("div","tagfams");
  Object.entries(T.families).forEach(([fam, title])=>{
    const codes = T.vocabulary.filter(v=>v.family===fam);
    if(!codes.length) return;
    const det = el("details","tagfam");
    det.open = codes.some(v=>T.chosen.includes(v.code) || T.proposed[v.code]);
    const sum = el("summary"); sum.appendChild(el("b",null,fam)); sum.appendChild(document.createTextNode(" · "+title));
    det.appendChild(sum);
    codes.forEach(v=>{
      const lab = el("label","opt tagopt");
      const cb = el("input"); cb.type = "checkbox"; cb.checked = T.chosen.includes(v.code);
      cb.onchange = async () => {
        try{ S.paper = await api("/api/tags",{folder:S.folder, code:v.code, on:cb.checked});
             const y = window.scrollY; renderPaper(); window.scrollTo({top:y}); }
        catch(err){ toast(err.message,true); cb.checked = !cb.checked; }
      };
      lab.appendChild(cb);
      const sp = el("span");
      sp.appendChild(el("span","tagc small "+(TAG_COLOURS.includes(v.colour)?v.colour:""), v.code));
      sp.appendChild(document.createTextNode(" "+v.title));
      if(T.proposed[v.code]) sp.appendChild(el("small",null,"Proposed: "+T.proposed[v.code].join("; ")));
      lab.appendChild(sp);
      det.appendChild(lab);
    });
    fams.appendChild(det);
  });
  card.appendChild(fams);
  g.appendChild(card);
  host.appendChild(g);
}

function letterSection(host){
  const g = el("div","group letter");
  g.appendChild(el("h2",null,"Letter to the author"));
  g.appendChild(el("p",null,
    "Drafted for you from your decisions, the problems only the author can fix, and your "
    +"notes. Edit it however you like — it is saved with the paper and written to a file "
    +"when you finish."));

  const box = el("div","card pad");
  const ta = el("textarea");
  ta.value = S.paper.letter_override || S.paper.letter;
  box.appendChild(ta);
  const acts = el("div","row"); acts.style.marginTop="10px";
  const save = el("button","primary","Save my wording");
  save.onclick = async () => {
    try{ await api("/api/letter",{folder:S.folder,letter:ta.value});
      toast("Letter saved"); await refresh(); }catch(err){ toast(err.message,true); }
  };
  const mail = el("button",null,"Open in my mail program");
  mail.onclick = () => openMail(ta.value, S.paper.paper_id+": your paper for the proceedings");
  const reset = el("button",null,"Start again from the automatic version");
  reset.onclick = async () => {
    try{ const r = await api("/api/letter",{folder:S.folder,reset:true});
      ta.value = r.letter; toast("Reset"); await refresh(); }
    catch(err){ toast(err.message,true); }
  };
  const copy = el("button",null,"Copy");
  copy.onclick = async () => {
    try{ await navigator.clipboard.writeText(ta.value); toast("Copied"); }
    catch(_){ ta.select(); toast("Press Ctrl-C / ⌘-C to copy"); }
  };
  acts.appendChild(save); acts.appendChild(mail); acts.appendChild(copy); acts.appendChild(reset);
  if(S.paper.letter_override) acts.appendChild(el("span","tiny muted","Your wording is kept: "
    +"later decisions do not change it until you start again."));
  box.appendChild(acts);
  g.appendChild(box);
  host.appendChild(g);
}

function notesSection(host){
  const g = el("div","group");
  g.appendChild(el("h2",null,"Something you found yourself"));
  g.appendChild(el("p",null,
    "The agent only checks what it knows how to check. Anything else you spot "
    +"goes here, and it will appear in the letter to the author."));

  const form = el("div","card pad");
  const f1 = el("div"); f1.style.marginBottom="11px";
  f1.appendChild(el("label","tiny muted","What did you find?"));
  const ta = el("textarea");
  ta.placeholder = "e.g. Figure 3 is unreadable at print size.";
  f1.appendChild(ta); form.appendChild(f1);

  const f2 = el("div"); f2.style.marginBottom="11px";
  f2.appendChild(el("label","tiny muted","Where? (optional)"));
  const where = el("input"); where.type="text";
  where.placeholder = "e.g. Figure 3, reference 7, page 2";
  f2.appendChild(where); form.appendChild(f2);

  const f3 = el("div","row"); f3.style.marginBottom="11px";
  const sev = el("select");
  [["must_fix","Must be fixed"],["worth_a_look","Worth a look"],
   ["note","Just a note"]].forEach(([v,l])=>{
    const o = el("option",null,l); o.value=v; sev.appendChild(o);
  });
  sev.value="worth_a_look";
  f3.appendChild(sev);
  const forAuthorLab = el("label","opt"); forAuthorLab.style.margin="0";
  const forAuthor = el("input"); forAuthor.type="checkbox"; forAuthor.checked=true;
  forAuthorLab.appendChild(forAuthor);
  forAuthorLab.appendChild(el("span",null,"Tell the author"));
  f3.appendChild(forAuthorLab);
  form.appendChild(f3);

  const add = el("button","primary","Add this");
  add.onclick = async () => {
    if(!ta.value.trim()){ toast("Write what you found first", true); return; }
    try{
      const res = await api("/api/my-note",{folder:S.folder,text:ta.value,
        where:where.value, severity:sev.value, for_author:forAuthor.checked});
      S.paper = res.paper; toast("Added"); renderPaper();
    }catch(err){ toast(err.message,true); }
  };
  form.appendChild(add);
  g.appendChild(form);
  host.appendChild(g);

  if(S.paper.my_notes.length){
    const g2 = el("div","group");
    g2.appendChild(el("h2",null,"What you have found ("+S.paper.my_notes.length+")"));
    S.paper.my_notes.forEach(n=>{
      const item = el("div","item");
      const top = el("div","item-top");
      top.appendChild(el("h3",null,n.text));
      if(n.where) top.appendChild(el("span","where",n.where));
      top.appendChild(el("span","pill count",
        {must_fix:"Must be fixed",worth_a_look:"Worth a look",note:"Note"}[n.severity]||n.severity));
      item.appendChild(top);
      item.appendChild(el("p","why", n.for_author
        ? "This will appear in the letter to the author."
        : "Kept for the record only — not sent to the author."));
      const acts = el("div","acts");
      const del = el("button","plain","remove");
      del.onclick = async () => {
        try{ S.paper = await api("/api/my-note/delete",{folder:S.folder,id:n.id});
          renderPaper(); }catch(err){ toast(err.message,true); }
      };
      acts.appendChild(del); item.appendChild(acts);
      g2.appendChild(item);
    });
    host.appendChild(g2);
  }

  const g4 = el("div","group");
  g4.appendChild(el("h2",null,"A note about the whole paper"));
  g4.appendChild(el("p",null,"Added to the end of the letter to the author."));
  const box = el("div","card pad");
  const pta = el("textarea"); pta.value = S.paper.paper_note || "";
  pta.placeholder = "Anything you want to say about the paper as a whole.";
  box.appendChild(pta);
  const savep = el("button","primary","Save"); savep.style.marginTop="9px";
  savep.onclick = async () => {
    try{ await api("/api/paper-note",{folder:S.folder,note:pta.value});
      toast("Saved"); await refresh(); }catch(err){ toast(err.message,true); }
  };
  box.appendChild(savep);
  g4.appendChild(box);
  host.appendChild(g4);
}

function filesSection(host){
  const g = el("div","group");
  g.appendChild(el("h2",null,"Files for this paper"));
  g.appendChild(el("p",null,
    "Everything the agent wrote sits beside the author's own files, which are "
    +"never changed."));
  const list = el("div","filelist");
  if(!S.paper.files.length){
    g.appendChild(el("div","empty","Nothing written yet."));
  }
  S.paper.files.forEach(f=>{
    const row = el("div","filerow");
    const grow = el("div","grow");
    grow.appendChild(el("div",null,f.label));
    grow.appendChild(el("div","nm",f.name+"  ·  "+Math.max(1,Math.round(f.size/1024))+" kB"));
    row.appendChild(grow);
    const a = el("a"); a.href = "/file?folder="+encodeURIComponent(S.folder)
      +"&name="+encodeURIComponent(f.name);
    a.target = "_blank"; a.rel="noopener";
    const b = el("button",null,"Open"); a.appendChild(b);
    row.appendChild(a);
    list.appendChild(row);
  });
  g.appendChild(list);
  host.appendChild(g);

  if(S.paper.lookups && S.paper.lookups.length){
    const det = el("details","autobox");
    const sum = el("summary"); sum.appendChild(el("b",null,"Which checks could run"));
    sum.appendChild(el("span","sub2","online services the agent asked"));
    det.appendChild(sum);
    const inner = el("div","inner");
    S.paper.lookups.forEach(s=>{
      const row = el("div","filerow");
      const grow = el("div","grow");
      grow.appendChild(el("div",null,s.service));
      grow.appendChild(el("div","nm", s.reachable ? "answered"
        : (s.attempted ? "could not be reached" : "not needed")));
      row.appendChild(grow);
      row.appendChild(el("span","pill "+(s.reachable?"done":(s.attempted?"needs_author":"new")),
        s.reachable?"ok":(s.attempted?"offline":"—")));
      inner.appendChild(row);
    });
    det.appendChild(inner);
    host.appendChild(det);
  }
}
