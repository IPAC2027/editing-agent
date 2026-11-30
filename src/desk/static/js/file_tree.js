/* Tab 3: the file tree (the editing version and the files as submitted) and
   one file of it in the source pane.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ------------------------------------------------------- the file tree */
function treePane(T){
  const box = el("div","ol-tree");
  box.appendChild(treeSection("editing", "Editing version", "working folder", T.editing));
  box.appendChild(treeSection("submitted", "As submitted", "read only", T.submitted));
  return box;
}

function treeSection(side, title, tag, F){
  const sec = el("div","tree-sec "+side);
  const h = el("div","tree-h");
  h.appendChild(el("b",null,title)); h.appendChild(el("span","tree-tag",tag));
  sec.appendChild(h);
  const where = el("div","tree-path", F.root+"/");
  where.title = F.path;
  sec.appendChild(where);
  if(F.error) sec.appendChild(el("div","tree-err", F.error));
  const root = {dirs:new Map(), files:[]};
  (F.files||[]).forEach(f=>{
    const parts = f.path.split("/");
    let node = root;
    parts.slice(0,-1).forEach((d,i)=>{
      if(!node.dirs.has(d)) node.dirs.set(d, {dirs:new Map(), files:[], path:parts.slice(0,i+1).join("/")});
      node = node.dirs.get(d);
    });
    node.files.push(Object.assign({name:parts[parts.length-1]}, f));
  });
  if(!(F.files||[]).length) sec.appendChild(el("div","tree-err muted","No files."));
  sec.appendChild(treeNodes(side, root, 0));
  return sec;
}

function treeNodes(side, node, depth){
  const list = el("div","tree-list");
  [...node.dirs.entries()].forEach(([name, sub])=>{
    const key = side+":"+sub.path;
    const shut = S.treeShut.has(key);
    const row = el("button","tree-row dir");
    row.style.paddingLeft = (8+depth*14)+"px";
    row.appendChild(el("span","tw", shut ? "▸" : "▾"));
    row.appendChild(el("span","tn", name+"/"));
    row.setAttribute("aria-expanded", shut ? "false" : "true");
    row.onclick = () => { if(shut) S.treeShut.delete(key); else S.treeShut.add(key); renderPaper(); };
    list.appendChild(row);
    if(!shut) list.appendChild(treeNodes(side, sub, depth+1));
  });
  node.files.forEach(f=>{
    const open = side==="editing" && f.main ? !S.file
      : !!S.file && S.file.side===side && S.file.path===f.path;
    const row = el("button","tree-row file k-"+f.kind+(f.main?" main":"")+(open?" current":""));
    row.style.paddingLeft = (8+depth*14+12)+"px";
    const ext = (f.name.includes(".") ? f.name.split(".").pop() : "").slice(0,4);
    row.appendChild(el("span","ti", ext || "·"));
    row.appendChild(el("span","tn", f.name));
    if(f.edited) row.appendChild(el("span","tdot","●"));
    row.title = f.path + (f.main ? " — the paper" : "")
      + (f.edited ? " · changed from what the author sent" : "") + " · " + size(f.size);
    if(open) row.setAttribute("aria-current","true");
    row.onclick = () => openTreeFile(side, f);
    list.appendChild(row);
  });
  return list;
}

function size(bytes){
  if(bytes < 1024) return bytes+" B";
  if(bytes < 1048576) return Math.round(bytes/1024)+" KB";
  return (bytes/1048576).toFixed(1)+" MB";
}

function rawUrl(want){
  return "/tree-raw?folder="+encodeURIComponent(S.folder)+"&side="+encodeURIComponent(want.side)
    + "&path="+encodeURIComponent(want.path)+"&t="+Date.now();
}

async function openTreeFile(side, f){
  if(side==="editing" && f.main){ S.file = null; S.fileView = null; renderPaper(); return; }
  S.file = {side, path:f.path}; S.fileView = null; S.fileScroll = 0;
  renderPaper();
  await loadFileView();
}

async function loadFileView(){
  const want = S.file;
  if(!want) return;
  try{
    const data = await api("/api/tree-file?folder="+encodeURIComponent(S.folder)
      + "&side="+encodeURIComponent(want.side)+"&path="+encodeURIComponent(want.path));
    if(S.file!==want) return;
    S.fileView = data;
  }catch(err){
    if(S.file!==want) return;
    toast(err.message, true); S.file = null; S.fileView = null;
  }
  if(S.tab==="body") renderPaper();
}

function backToMain(){ S.file = null; S.fileView = null; renderPaper(); }

/* Any other file of the tree in the source pane: a text file (lines of the
   editing version can be changed; the author's are read only), an image, or
   a PDF. */
function fileSource(left){
  const want = S.file, F = S.fileView;
  const tools = el("div","srctools");
  if(S.paper.tree) tools.appendChild(treeToggle());
  const main = (S.paper.tree && S.paper.tree.editing.main) || "the paper";
  const back = el("button",null,"← "+main);
  back.title = "Back to the paper's main file, with its suggestions";
  back.onclick = backToMain;
  tools.appendChild(back);
  const crumb = el("span","crumbpath");
  crumb.appendChild(el("b",null, want.side==="editing" ? "Editing version" : "As submitted"));
  crumb.appendChild(document.createTextNode(" › "+want.path));
  tools.appendChild(crumb);
  if(F && F.kind!=="text"){
    const a = el("a","plain", F.kind==="other" ? "Download" : "Open in a new tab");
    a.href = rawUrl(want); a.target = "_blank"; a.rel = "noopener";
    tools.appendChild(a);
  }
  left.appendChild(tools);

  const box = el("div","src ol-box"+(F && F.kind==="pdf" ? " pdfbox" : "")); box.id = "srcbox";
  if(!F){
    box.appendChild(el("div","empty","Opening "+want.path+"…"));
  } else if(F.kind==="text"){
    const hl = {math:false};
    (F.lines||[]).forEach(line => box.appendChild(fileLine(line, F, hl)));
    if(!(F.lines||[]).length) box.appendChild(el("div","empty","This file is empty."));
    box.onscroll = () => { S.fileScroll = box.scrollTop; };
  } else if(F.kind==="image"){
    const wrap = el("div","imgview");
    const img = el("img"); img.src = rawUrl(want); img.alt = want.path;
    wrap.appendChild(img); box.appendChild(wrap);
  } else if(F.kind==="pdf"){
    const frame = el("iframe","pdfframe"); frame.title = want.path; frame.src = rawUrl(want);
    box.appendChild(frame);
  } else {
    const e = el("div","empty");
    e.appendChild(el("b",null,"No preview for this kind of file"));
    if(F.note) e.appendChild(el("div",null,F.note));
    box.appendChild(e);
  }
  left.appendChild(box);

  const legend = el("p","tiny muted legend");
  legend.textContent = want.side==="submitted"
    ? "As the author submitted it, read only. Your work goes into the editing version."
    : F && F.editable ? "The editing version: click a line to change it. Orange line numbers are yours."
    : F && F.kind==="text" ? "The editing version. This file is written by the desk."
    : "The editing version.";
  left.appendChild(legend);

  requestAnimationFrame(()=>{
    if(S.fileMine){
      const row = box.querySelector('.srcline[data-mine="'+S.fileMine+'"]');
      S.fileMine = null;
      if(row){ scrollToLine(+row.dataset.n, true); return; }
    }
    if(S.fileScroll) box.scrollTop = S.fileScroll;
  });
}

function fileLine(line, F, hl){
  const row = el("div","srcline"+(line.mine?" mine":""));
  row.dataset.n = line.n;
  if(line.mine) row.dataset.mine = line.mine;
  const ln = el("div","ln", String(line.n));
  if(line.mine) ln.title = "You changed this line (was: "+(line.was||"")+")";
  row.appendChild(ln);
  const tx = el("div","tx");
  if(!line.text) tx.textContent = " ";
  else if(F.latex) tx.appendChild(paint(line.text, 0, texTokens(line.text, hl)));
  else tx.textContent = line.text;
  if(F.editable) tx.onclick = () => openLineEditor(row, {n:line.n, text:line.text, mine:line.mine,
                                                         segs:[]}, F.path);
  else tx.classList.add("ro");
  row.appendChild(tx);
  return row;
}

/* The source and the side panel fill the window down to the footer bar. */
function fitPanes(){
  const foot = $("#footbar");
  const bottom = (foot && !foot.hidden ? foot.offsetHeight : 0) + 14;
  const legend = document.querySelector(".ol-src .legend");
  const below = legend ? legend.offsetHeight + 10 : 0;
  const stacked = window.innerWidth <= 1000;
  document.querySelectorAll(".ol-box, .ol-side, .ol-tree").forEach(node=>{
    if(stacked && node.classList.contains("ol-tree")){ node.style.height = ""; return; }
    const top = node.getBoundingClientRect().top;
    node.style.height = Math.max(380, window.innerHeight - top - bottom - below) + "px";
  });
}
window.addEventListener("resize", () => { if(S.paper && S.tab==="body") fitPanes(); });
