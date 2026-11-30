/* Tab 3: LaTeX in colour, and suggestions shown word by word in the source.

   Part of the review desk page: index.html loads these files in order, as
   plain scripts sharing one scope (see src/desk/ui.py). */
"use strict";

/* ------------------------------------------------ LaTeX, in colour */
/* A small LaTeX highlighter: the page loads nothing from the network, so no
   library. texTokens() reads one line and returns [start, end, class] spans;
   *state* carries maths mode from line to line ($$…$$, \[…\], equation…). */
const HL_STRUCT = new Set(["documentclass","usepackage","title","author","maketitle",
  "section","subsection","subsubsection","paragraph","chapter","part","abstract",
  "caption","item","thanks","affiliation","email","bibliography","printbibliography",
  "addbibresource","appendix"]);
const HL_KEYED = new Set(["cite","citep","citet","ref","eqref","autoref","cref","Cref",
  "label","bibitem","url","doi","href","includegraphics","input","include",
  "addbibresource","bibliography","usepackage","documentclass","nocite"]);
const HL_MATH_ENV = /^(equation|align|gather|multline|eqnarray|displaymath|math|flalign|alignat)\*?$/;

function texTokens(text, state){
  const out = [];
  const push = (a, b, cls) => { if(cls && b > a) out.push([a, b, cls]); };
  const n = text.length;
  let i = 0;
  while(i < n){
    const c = text[i];
    if(c === "%"){ push(i, n, "hl-com"); break; }           // an escaped \% is a command
    if(c === "\\"){
      let j = i + 1;
      if(j < n && /[A-Za-z@]/.test(text[j])){
        while(j < n && /[A-Za-z@]/.test(text[j])) j++;
        if(text[j] === "*") j++;
      } else if(j < n) j++;
      const name = text.slice(i + 1, j).replace(/\*$/, "");
      if(name === "begin" || name === "end"){
        push(i, j, "hl-struct");
        const m = /^\s*\{([^}]*)\}/.exec(text.slice(j));
        if(m){
          const open = j + m[0].indexOf("{");
          push(open, open + 1, "hl-brace");
          push(open + 1, open + 1 + m[1].length, "hl-envname");
          push(open + 1 + m[1].length, j + m[0].length, "hl-brace");
          if(HL_MATH_ENV.test(m[1])) state.math = name === "begin" ? "env" : false;
          j += m[0].length;
        }
        i = j; continue;
      }
      if(name === "[" || name === "("){ push(i, j, "hl-math"); state.math = name; i = j; continue; }
      if((name === "]" && state.math === "[") || (name === ")" && state.math === "(")){
        push(i, j, "hl-math"); state.math = false; i = j; continue;
      }
      push(i, j, state.math ? "hl-mcmd" : HL_STRUCT.has(name) ? "hl-struct" : "hl-cmd");
      if(HL_KEYED.has(name)){                  // \label{…} inside an equation too
        const m = /^(\[[^\]]*\])?\{([^{}]*)\}/.exec(text.slice(j));
        if(m){
          const open = j + (m[1] ? m[1].length : 0);
          push(j, open, "hl-opt");
          push(open, open + 1, "hl-brace");
          push(open + 1, open + 1 + m[2].length, "hl-key");
          push(open + 1 + m[2].length, open + 2 + m[2].length, "hl-brace");
          j = open + 2 + m[2].length;
        }
      }
      i = j; continue;
    }
    if(c === "$"){
      const len = text[i + 1] === "$" ? 2 : 1;
      if(!state.math) state.math = len === 2 ? "$$" : "$";
      else if((state.math === "$$" && len === 2) || (state.math === "$" && len === 1)) state.math = false;
      push(i, i + len, "hl-math"); i += len; continue;
    }
    if(c === "{" || c === "}"){ push(i, i + 1, "hl-brace"); i++; continue; }
    if(c === "&" || c === "~" || ((c === "^" || c === "_") && state.math)){
      push(i, i + 1, "hl-special"); i++; continue;
    }
    let j = i + 1;
    while(j < n && !/[%\\$\{\}&~^_]/.test(text[j])) j++;
    push(i, j, state.math ? "hl-math" : null);
    i = j;
  }
  return out;
}

/* *text*, which starts at *offset* in a line coloured by *tokens*, as nodes. */
function paint(text, offset, tokens){
  const frag = document.createDocumentFragment();
  let i = 0;
  for(const [a, b, cls] of tokens){
    const from = Math.max(a - offset, i), to = Math.min(b - offset, text.length);
    if(to <= from) continue;
    if(from > i) frag.appendChild(document.createTextNode(text.slice(i, from)));
    frag.appendChild(el("span", cls, text.slice(from, to)));
    i = to;
  }
  if(i < text.length) frag.appendChild(document.createTextNode(text.slice(i)));
  return frag;
}

/* A suggestion still to decide, word by word. What stays is shown once, in
   the source's colours, and only the words that change are struck out or
   added; a whole reference rewritten otherwise read as one struck-out block
   followed by one new block. Words are split at spaces and at ties (~), so
   adding a tie shows as a green ~ where the space was. */
function texWords(s){ return (s||"").split(/(\s+|~)/).filter(x=>x!==""); }

function wordOps(a, b){
  const A = texWords(a), B = texWords(b);
  const key = (t) => /^\s+$/.test(t) ? " " : t;     // line breaks and indents are spaces
  // A word in common counts for more than a space in common, so "pp. 4009"
  // lines up with "pp.~4009", not with whichever words sit between spaces.
  const worth = (t) => /^[\s~]+$/.test(t) ? 1 : 4;
  const n = A.length, m = B.length;
  if(!n || !m || n*m > 400000) return null;
  const L = Array.from({length:n+1}, ()=>new Uint16Array(m+1));
  for(let i=n-1;i>=0;i--) for(let j=m-1;j>=0;j--)
    L[i][j] = key(A[i])===key(B[j]) ? L[i+1][j+1]+worth(A[i]) : Math.max(L[i+1][j], L[i][j+1]);
  const ops = []; let i = 0, j = 0, dels = [], adds = [];
  const flush = () => { dels.forEach(t=>ops.push([t,"del"])); adds.forEach(t=>ops.push([t,"ins"]));
                        dels = []; adds = []; };
  while(i<n || j<m){
    if(i<n && j<m && key(A[i])===key(B[j]) && L[i][j]===L[i+1][j+1]+worth(A[i])){
      flush(); ops.push([A[i],"same"]); i++; j++;
    }
    else if(j>=m || (i<n && L[i+1][j]>=L[i][j+1])) dels.push(A[i++]);
    else adds.push(B[j++]);
  }
  flush();
  return ops;
}

/* For every suggestion still to decide whose text and proposal share words:
   a map from each of its pieces (one per source line) to what that line shows,
   as [text, "same"|"del"|"ins", offset in the piece]. */
function suggestionPieces(lines){
  const groups = new Map();
  lines.forEach(line => { if(line.mine) return; line.segs.forEach(seg => {
    if(!seg.id || seg.state!=="undecided") return;
    if(!groups.has(seg.id)) groups.set(seg.id, []);
    groups.get(seg.id).push(seg);
  }); });
  const plan = new Map();
  groups.forEach(segs => {
    const last = segs[segs.length-1];
    if(!segs[0].first || !last.last || last.proposed==null) return;  // a line of it edited by hand
    const ops = wordOps(segs.map(s=>s.t).join("\n"), last.proposed);
    if(!ops || !ops.some(([t,k])=>k==="same" && /[^\s~]/.test(t))) return;
    const starts = []; let at = 0;
    segs.forEach(s=>{ starts.push(at); at += s.t.length + 1; });
    const out = segs.map(()=>[]);
    const segAt = (p) => { let k = 0;
      while(k < segs.length-1 && p > starts[k] + segs[k].t.length) k++; return k; };
    let p = 0;
    const place = (text, kind) => {          // old text from p on, over the lines it covers
      let rest = text;
      while(rest.length){
        const k = segAt(p), end = starts[k] + segs[k].t.length;
        if(p >= end){ if(k === segs.length-1) break; p++; rest = rest.slice(1); continue; }
        const take = Math.min(rest.length, end - p);
        if(kind !== "hide") out[k].push([rest.slice(0, take), kind, p - starts[k]]);
        p += take; rest = rest.slice(take);
      }
    };
    for(let x = 0; x < ops.length; ){
      if(ops[x][1]==="same"){ place(ops[x][0], "same"); x++; continue; }
      let y = x; while(y < ops.length && ops[y][1]!=="same") y++;
      const region = ops.slice(x, y);
      const added = region.filter(([,k])=>k==="ins").map(([t])=>t).join("").replace(/\s+/g, " ");
      // A space that gives way to something (a tie, a word) is not struck out:
      // a struck-out space is only a red smear.
      region.forEach(([t,k])=>{ if(k==="del") place(t, !/^\s+$/.test(t) ? "del"
                                                   : added.trim() ? "hide" : "same"); });
      if(added.trim()){ const k = segAt(p); out[k].push([added, "ins", p - starts[k]]); }
      x = y;
    }
    segs.forEach((s, k) => plan.set(s, out[k]));
  });
  return plan;
}

function srcLine(line, hl, pieces){
  const changed = line.segs.some(s=>s.id && (s.state==="applied"||s.state==="accepted"));
  const pending = line.segs.some(s=>s.state==="undecided");
  const row = el("div","srcline"+(line.mine?" mine":"")+(changed?" changed":"")
    +(pending?" pending":""));
  row.dataset.n = line.n;
  const ln = el("div","ln", String(line.n));
  if(line.findings){ ln.classList.add("flag");
    ln.title = line.findings.length+" problem(s) on this line: see Review"; }
  if(line.mine) ln.title = "You changed this line (was: "+(line.was||"")+")";
  row.appendChild(ln);
  const tx = el("div","tx");
  if(!line.segs.length || line.segs.every(s=>s.t==="" && !s.id)) tx.textContent = " ";
  // Coloured as the line stands now (a suggestion still to decide counts as
  // the author's text), with maths mode carried on from the line before.
  const tokens = texTokens(line.segs.map(s=>s.t).join(""), hl || {math:false});
  let offset = 0;
  line.segs.forEach(seg => {
    tx.appendChild(segNode(seg, tokens, offset, pieces && pieces.get(seg)));
    offset += seg.t.length;
  });
  tx.onclick = (e) => { if(e.target.closest(".sg")) return; openLineEditor(row, line); };
  row.appendChild(tx);
  return row;
}

function segNode(seg, tokens, offset, pieces){
  if(!seg.id && seg.state!=="own") return tokens ? paint(seg.t, offset, tokens)
                                                : document.createTextNode(seg.t);
  // Not "ref": that is a card on the References tab, with a border and padding.
  const span = el("span","sg "+seg.state+(seg.scope==="reference"?" refsg":""));
  if(seg.id) span.dataset.id = seg.id;
  if(seg.state==="undecided"){
    if(pieces) pieces.forEach(([t, kind, at]) => span.appendChild(
      kind==="same" ? (tokens ? paint(t, offset + at, tokens) : document.createTextNode(t))
                    : el(kind, null, t)));
    else {
      if(seg.t) span.appendChild(el("del",null,seg.t));
      if(seg.last && seg.proposed) span.appendChild(el("ins",null,seg.proposed));
      if(seg.first && seg.last && !seg.t && !seg.proposed) span.appendChild(el("ins",null,"∅"));
    }
    span.title = seg.scope==="reference" ? "A reference suggestion: decide it on the References tab"
                                         : "A suggestion: click to decide it";
  } else {
    span.appendChild(tokens ? paint(seg.t, offset, tokens) : document.createTextNode(seg.t));
    if(seg.last && seg.was!=null) span.title = "Was: "+seg.was;
    else if(seg.last && seg.proposed!=null) span.title = "You kept the author's text. Suggested: "+seg.proposed;
  }
  span.onclick = (e) => {
    e.stopPropagation();
    if(seg.scope==="reference"){ if(seg.ref) gotoRef(seg.ref); else { S.tab="refs"; renderPaper(); } return; }
    if(seg.scope==="title"){ S.tab = "names"; renderPaper();
      requestAnimationFrame(()=>{ const c = document.querySelector('.item[data-id="'+seg.id+'"]');
        if(c){ c.scrollIntoView({block:"center"}); c.classList.add("focus"); } }); return; }
    if(seg.id) focusSuggestion(seg.id);
  };
  return span;
}
