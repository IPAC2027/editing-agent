/* Tab 1: title and authors, compared with Indico.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* --------------------------------------------- tab 1: title & authors */
function tabNames(host){
  const t = S.paper.title_authors;
  if(!t){ namesWithoutIndico(host); titleFormatting(host); return; }
  const c = t.comparison;
  const g = el("div","group");
  g.appendChild(el("h2",null,"Title and authors against Indico"));
  g.appendChild(el("p",null,"The proceedings' table of contents, author index and DOI "
    +"metadata come from Indico. Where Indico differs from the paper, the paper's title "
    +"is taken as right and the author list becomes the combined list, after the "
    +"author has had 48 hours to say otherwise."));

  const tone = {match:"you", done:"you", differs:"other", due:"other",
                changed:"other"}[t.status] || "";
  const state = el("div","held "+tone);
  state.appendChild(el("b",null,(tone==="you" ? "✓ " : "")+t.status_word+"."));
  const say = {
    match: "The paper's title and authors match Indico. Nothing to do.",
    done: "Corrected"+(t.reply==="agreed" ? " as the author agreed" : " after 48 hours without a reply")
      +", and every change in Indico is ticked off.",
    unknown: c && c.unreadable.length
      ? "The desk cannot compare this paper on its own: "+c.unreadable.join("; ")+"."
      : t.why_not,
    differs: "Check the email below, change anything you like, send it from your own mail "
      +"(or as a comment on the paper in Indico), then press “I’ve sent it”. If the author "
      +"does not reply within 48 hours, the changes it describes are made.",
    waiting: "Sent "+whenText(t.sent_at)+". The author has until "+t.deadline_text+".",
    due: "No reply by "+t.deadline_text+". The changes the email described are ready.",
    applied: "Applied "+whenText(t.applied_at)+(t.reply==="agreed" ? ", as the author agreed" : "")
      +". The reviewed files carry the paper's side; Indico's side is below for you to make.",
    replied: "The author replied, so the prepared changes are dropped. Follow their answer by hand.",
    changed: "The paper or its Indico record has changed since the email was sent; perhaps "
      +"the author has already fixed it. Compare again before changing anything.",
  }[t.status];
  if(say) state.appendChild(el("span",null,say));
  g.appendChild(state);

  const step = async (action, extra) => {
    try{
      S.paper = await api("/api/title-authors", Object.assign({folder:S.folder, action}, extra||{}));
      renderPaper();
    }catch(err){ toast(err.message, true); }
  };

  // Just sent: set the paper aside until the author answers, or keep going.
  if(t.status==="waiting" && !S.paper.hold && !S.keepWorking){
    const ask = el("div","card pad setaside");
    ask.appendChild(el("b",null,"Set this paper aside until the author replies?"));
    ask.appendChild(el("p","why","It stays yours, and leaves your list of papers to work "
      +"on now. It comes back when you take it up again, or when "+t.deadline_text
      +" has passed."));
    const row = el("div","row");
    const yes = el("button","primary","Set it aside until "+t.deadline_text);
    yes.onclick = () => holdAction("set", "waiting for the author's reply about the title and authors");
    const no = el("button",null,"Keep working on it");
    no.onclick = () => { S.keepWorking = true; renderPaper(); };
    row.appendChild(yes); row.appendChild(no);
    ask.appendChild(row);
    g.appendChild(ask);
  }

  const acts = el("div","row"); acts.style.margin = "0 0 16px";
  const button = (label, cls, action) => {
    const b = el("button", cls, label); b.onclick = () => step(action); acts.appendChild(b);
  };
  if(t.status==="due") button("Apply the changes","primary","apply");
  if(["waiting","due","changed"].includes(t.status)){
    button("The author agreed: apply now", null, "agreed");
    button("The author replied otherwise: drop the changes", null, "declined");
  }
  if(t.status==="applied" || t.status==="done") button("Undo the changes", null, "undo");
  if(["waiting","due","replied","changed","applied","done"].includes(t.status))
    button("Start again", "plain", "restart");
  if(t.status==="waiting" && !S.paper.hold && S.keepWorking){
    const b = el("button",null,"Set it aside until the author replies");
    b.onclick = () => holdAction("set", "waiting for the author's reply about the title and authors");
    acts.appendChild(b);
  }
  if(acts.childNodes.length) g.appendChild(acts);

  if(c && !t.roles_known){
    const warn = el("div","held other");
    warn.appendChild(el("b",null,"Indico's authors have not been read yet."));
    warn.appendChild(el("span",null,"This compares against the names the pull recorded, "
      +"which include speakers and carry no affiliation. Press “Check Indico now” on the "
      +"paper list before you send anything."));
    g.appendChild(warn);
  }

  const withAff = (x) => x.affiliation ? x.name+" ("+x.affiliation+")" : x.name;
  if(t.status==="applied" || t.status==="done"){
    if(t.plan.add_to_paper.length)
      g.appendChild(el("p",null,"Added to the paper's author list in the reviewed files: "
        + t.plan.add_to_paper.map(withAff).join(", ")+"."));
    if(t.indico_tasks.length){
      g.appendChild(el("h3",null,"For you to change in Indico"));
      const ul = el("ul","people");
      t.indico_tasks.forEach(task=>{
        const li = el("li"); const label = el("label");
        const box = el("input"); box.type = "checkbox"; box.checked = task.done;
        box.onchange = () => step("tick", {key:task.key, done:box.checked});
        label.appendChild(box); label.appendChild(document.createTextNode(" "+task.text));
        li.appendChild(label); ul.appendChild(li);
      });
      g.appendChild(ul);
      if(t.indico_url){
        const a = el("a",null,"Open the paper in Indico ↗");
        a.href = t.indico_url; a.target = "_blank"; a.rel = "noopener noreferrer";
        const line = el("p"); line.appendChild(a); g.appendChild(line);
      }
    }
  }

  if(c){
    const cols = el("div","names-cols");
    const left = el("div");
    left.appendChild(el("h3",null,"Title"));
    const table = el("table","cmp");
    const row = (k, v) => { const tr = el("tr"); tr.appendChild(el("th",null,k));
      tr.appendChild(el("td",null,v)); table.appendChild(tr); };
    row("In the paper", c.paper_title || "—");
    row("In Indico", c.indico_title || "—");
    if(c.title_differs)
      row("Indico becomes", c.proposed_indico_title
        + (c.check_capitals ? "  (check its capitals)" : ""));
    left.appendChild(table);
    cols.appendChild(left);

    const rightCol = el("div");
    rightCol.appendChild(el("h3",null,"Authors"));
    const ul = el("ul","people");
    const person = (name, detail, cls, tag) => {
      const li = el("li"); li.appendChild(el("span",null,name));
      li.appendChild(el("span","tag "+cls, tag));
      if(detail) li.appendChild(el("div","tiny muted", detail));
      ul.appendChild(li);
    };
    c.matched.forEach(([paper, indico]) =>
      person(paper, paper===indico ? "" : "In Indico as "+indico, "both", "in both"));
    c.paper_only.forEach(name =>
      person(name, "In the paper only", "to-indico", "will be added to Indico"));
    c.indico_only.forEach(x => person(x.jacow,
      ["In Indico only as "+x.name, x.affiliation,
       {primary:"primary author", coauthor:"co-author"}[x.role]].filter(Boolean).join(" · "),
      "to-paper", "will be added to the paper"));
    rightCol.appendChild(ul);
    if(c.not_names.length)
      rightCol.appendChild(el("p","tiny muted","Not read as names (address or footnote "
        +"fragments): "+c.not_names.join(", ")));
    if(c.unreadable.length && t.status!=="unknown")
      rightCol.appendChild(el("p","tiny muted","Not compared: "+c.unreadable.join("; ")+"."));
    cols.appendChild(rightCol);
    g.appendChild(cols);
  }

  if(t.email && ["differs","waiting","due","changed"].includes(t.status)){
    g.appendChild(el("h3",null,"Email to the author"));
    const box = el("div","card pad");
    box.appendChild(el("p","tiny muted","Edit it as you like: your wording is kept with the "
      +"paper. The changes it describes are applied no earlier than the time printed in it."));
    const text = el("textarea"); text.value = t.email; text.rows = 22; text.className = "mailtext";
    box.appendChild(text);
    const row2 = el("div","row"); row2.style.marginTop = "10px";
    const save = async () => { if(text.value !== t.email)
      await api("/api/title-authors",{folder:S.folder, action:"email", text:text.value}); };
    const mail = el("button", t.status==="differs" ? "primary" : null, "Open in my mail program");
    mail.title = "Opens a new message with this subject and text in your own mail program; "
      +"add the author's address and send it from there.";
    mail.onclick = async () => { try{ await save(); }catch(err){ toast(err.message,true); return; }
      openMail(text.value, ""); };
    row2.appendChild(mail);
    const copy = el("button",null,"Copy");
    copy.onclick = async () => {
      try{ await navigator.clipboard.writeText(text.value); toast("Copied"); }
      catch(_){ text.select(); toast("Press Ctrl-C / ⌘-C to copy"); }
    };
    row2.appendChild(copy);
    if(t.status==="differs"){
      const sent = el("button","yes","I’ve sent it");
      sent.onclick = async () => { try{ await save(); }catch(err){ toast(err.message,true); return; }
        S.keepWorking = false; step("send"); };
      row2.appendChild(sent);
    }
    const keep = el("button",null,"Save my wording");
    keep.onclick = async () => { try{ await save(); toast("Saved"); await refresh(); }
      catch(err){ toast(err.message,true); } };
    row2.appendChild(keep);
    if(t.email_edited){
      const reset = el("button","plain","Back to the drafted text");
      reset.onclick = () => step("email", {text:""});
      row2.appendChild(reset);
    }
    if(t.indico_url){
      const a = el("a",null,"Open the paper in Indico ↗");
      a.href = t.indico_url; a.target = "_blank"; a.rel = "noopener noreferrer";
      row2.appendChild(a);
    }
    box.appendChild(row2);
    g.appendChild(box);
    g.appendChild(el("p","tiny muted","The desk sends nothing itself: the message opens in "
      +"your mail program for you to send, or paste it into a comment on the paper in "
      +"Indico, which notifies the submitter."));
  }
  host.appendChild(g);
  titleFormatting(host);
}

function namesWithoutIndico(host){
  const p = S.paper;
  const g = el("div","group");
  g.appendChild(el("h2",null,"Title and authors"));
  g.appendChild(el("div","held",
    "This paper is not part of a conference pulled from Indico, so its title and authors "
    +"cannot be compared with Indico's. They are shown as the paper gives them."));
  const table = el("table","cmp");
  const row = (k, v) => { const tr = el("tr"); tr.appendChild(el("th",null,k));
    tr.appendChild(el("td",null,v)); table.appendChild(tr); };
  row("Title", p.title || "—");
  const names = (p.authors||[]).map(a => typeof a==="string" ? a
    : [a.name || [a.given, a.family].filter(Boolean).join(" "), a.affiliation ? "("+a.affiliation+")" : ""]
      .filter(Boolean).join(" ")).filter(Boolean);
  row("Authors", names.join(", ") || "—");
  g.appendChild(table);
  host.appendChild(g);
}

/* The title's and authors' own formatting in the paper (sentence case of the
   title, names written the JACoW way). */
function titleFormatting(host){
  const p = S.paper;
  const dec = titleDecisions(), app = p.applied.filter(a=>a.scope==="title"),
        fnd = p.findings.filter(f=>f.scope==="title");
  if(!dec.length && !app.length && !fnd.length) return;
  const g = el("div","group");
  g.appendChild(el("h2",null,"Title and author formatting in the paper"));
  g.appendChild(el("p",null,"How the title and the author names are written in the paper "
    +"itself, separately from whether they match Indico."));
  dec.forEach(d=>g.appendChild(decisionCard(d, -1)));
  app.forEach(a=>g.appendChild(appliedCard(a)));
  fnd.forEach(f=>g.appendChild(findingCard(f)));
  host.appendChild(g);
}
