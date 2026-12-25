import { Viewer, parse, VIEWS } from "./viewer.js";

const $ = s => document.querySelector(s), main = $("#main");
const h = (tag, props = {}, ...kids) => {
  const e = tag === "svg" || props.svg ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props)) { if (k === "svg" || v == null || v === false) continue; if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (k in e && !props.svg && typeof v !== "string") e[k] = v; else e.setAttribute(k, v === true ? "" : v); }
  e.append(...kids.flat(3).filter(x => x != null && x !== false)); return e;
};
let S = null, live = {}, viewer = null, filter = "all", query = "", scrollY = 0;
const phone = matchMedia("(max-width: 620px)"), finger = matchMedia("(pointer: coarse)");
const LABEL = { printed: "Printed", printing: "Printing now", partly: "Partly printed", failed: "Failed last time", unsure: "Did this print?", none: "Not printed", hold: "On hold", retired: "Retired", unknown: "Result unknown" };

/* ---------------------------------------------------------------- facts */
const mm = x => x >= 100 ? Math.round(x) : Math.round(x*10)/10;
const dur = s => { if (!s) return null; const m = Math.round(s/60); return m < 60 ? `${m} min` : `${Math.floor(m/60)} h ${m%60 ? `${m%60} min` : ""}`.trim(); };
const day = (t, dayOnly) => { const d = new Date(t*1000), y = d.getFullYear() !== new Date().getFullYear(); return d.toLocaleDateString(undefined, { month: "short", day: "numeric", ...(y && { year: "numeric" }) }) + (dayOnly ? "" : `, ${d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}`); };
const date = t => day(t, true);
const F = id => S.files[id], cur = p => p.files.at(-1), needed = d => d.pieces.filter(p => p.want > 0);

function piece(p) {
  const v = p.files.map(i => F(i).st), done = v.reduce((a, s) => a + s.printed, 0), top = v.at(-1);
  const state = v.some(s => s.state === "printing") ? "printing" : done >= Math.max(1, p.want) ? "printed" : done ? "partly" : v.some(s => s.state === "unsure") ? "unsure" : v.some(s => s.state === "failed") ? "failed" : "none";
  return { state, done, newer: done > 0 && !top.printed && top.state !== "printing" && p.files.length > 1 };
}
function design(d) {
  const ps = needed(d).map(piece), has = s => ps.some(p => p.state === s), done = ps.filter(p => p.state === "printed").length;
  let state = d.pieces.some(p => piece(p).state === "printing") ? "printing" : done === ps.length ? "printed" : done || has("partly") ? "partly" : has("unsure") ? "unsure" : has("failed") ? "failed" : "none";
  if (d.mine.plan === "retired" && state !== "printing") state = "retired"; else if (d.hold && (state === "none" || state === "failed")) state = "hold";
  const label = state !== "partly" ? LABEL[state] : ps.length > 1 ? `${done} of ${ps.length} pieces printed` : `${ps[0].done} of ${needed(d)[0].want} copies printed`;
  const newer = state === "printed" && ps.some(p => p.newer);
  return { state, done, total: ps.length, label: newer ? "Printed, newer version ready" : label, newer, ask: ps.some(p => p.state === "unsure") };
}
// what is still to print for a design, in seconds and grams
function left(d) { let s = 0, g = 0; for (const p of needed(d)) { const n = Math.max(0, p.want - piece(p).done), f = F(cur(p)); s += n*(f.seconds || 0); g += n*(f.grams || 0); } return { s, g }; }
const total = d => needed(d).reduce((a, p) => { const f = F(cur(p)); return { s: a.s + p.want*(f.seconds || 0), g: a.g + p.want*(f.grams || 0) }; }, { s: 0, g: 0 });
const time = x => [dur(x.s), x.g ? `${Math.round(x.g)} g` : null].filter(Boolean).join(", ");
const showFile = d => cur(needed(d).toSorted((a, b) => (F(cur(b)).size?.reduce((x, y) => x*y, 1) || 0) - (F(cur(a)).size?.reduce((x, y) => x*y, 1) || 0))[0] || d.pieces[0]);

/* ---------------------------------------------------------------- IDs to paste into a chat; find.py turns one back into its file */
const tag = (d, f) => `print:${d.id}${f ? `/${f}` : ""}`;
const nameFor = (d, p, f) => p ? `${d.title}, ${p.name}${p.files.length > 1 ? `, version ${p.files.indexOf(f) + 1} of ${p.files.length}` : ""} [${tag(d, f)}]` : `${d.title} [${tag(d)}]`;
async function copy(text) {
  try { await navigator.clipboard.writeText(text); }
  catch { const t = h("textarea", { readonly: true }); t.value = text; t.style.position = "fixed"; t.style.opacity = "0"; document.body.append(t); t.select(); const ok = document.execCommand("copy"); t.remove(); if (!ok) { toast("Copying was blocked. Select the ID and copy it by hand."); return; } }
  toast(`Copied: ${text}`);
}

/* ---------------------------------------------------------------- server */
async function api(path, body) {
  const r = await fetch(path, { redirect: "manual", ...(body && { method: "POST", headers: { "Content-Type": "application/json", "X-Gallery": "1" }, body: JSON.stringify(body) }) });
  if (r.type === "opaqueredirect") throw Object.assign(new Error("you've been signed out"), { out: true });   // a login page in front of the gallery
  const j = await r.json(); if (!r.ok) throw new Error(j.error || r.status); return j;
}
const change = async (path, body, say) => { try { S = await api(path, body); live = S.live; toast(say); refresh(); } catch (e) { toast(`That didn't save: ${e.message}`); } };
let tt; const toast = t => { const e = $("#toast"); e.textContent = t; e.classList.add("on"); clearTimeout(tt); tt = setTimeout(() => e.classList.remove("on"), 2600); };

/* ---------------------------------------------------------------- pictures, drawn once and then kept by the server */
let studio = null, chain = Promise.resolve(); const shots = new Map();
const fetchMesh = async id => { const r = await fetch(`/mesh/${id}?v=${F(id).v}`); if (!r.ok) throw new Error("This model isn't converted yet. Try again in a minute."); return parse(await r.arrayBuffer()); };
function shot(id) {
  if (!shots.has(id)) shots.set(id, chain = chain.catch(() => {}).then(async () => {
    const m = await fetchMesh(id); if (!studio) { const c = document.createElement("canvas"); c.width = 640; c.height = 480; studio = new Viewer(c, { plate: false, interactive: false }); }
    studio.load(m); cancelAnimationFrame(studio.raf); studio.raf = 0; studio.render();
    const small = document.createElement("canvas"); small.width = 640; small.height = 480; const g = small.getContext("2d"); g.imageSmoothingQuality = "high"; g.drawImage(studio.cv, 0, 0, 640, 480);
    const b = await new Promise(r => small.toBlob(r, "image/webp", .86));
    fetch(`/thumb/${id}`, { method: "POST", headers: { "X-Gallery": "1" }, body: b }).then(r => { if (r.ok && F(id)) F(id).thumb = Math.round(Date.now()/1000); });
    return URL.createObjectURL(b);
  })); shots.get(id).catch(() => shots.delete(id));
  return shots.get(id);
}
const seen = new IntersectionObserver(es => es.forEach(e => { if (!e.isIntersecting) return; seen.unobserve(e.target); const id = e.target.dataset.id; shot(id).then(u => e.target.src = u, () => setTimeout(() => e.target.isConnected && seen.observe(e.target), 15000)); }), { rootMargin: "300px" });
function picture(id, alt) {
  const f = F(id), img = h("img", { alt, "data-id": id, width: "640", height: "480", decoding: "async" });
  if (f.thumb) img.src = `/thumb/${id}?v=${f.v}${f.thumb}`; else seen.observe(img);
  return img;
}
window.drawAll = async () => { for (const id of Object.keys(S.files)) if (!F(id).thumb && !F(id).error) await shot(id).catch(() => {}); return Object.values(S.files).filter(f => !f.thumb).length; };

/* ---------------------------------------------------------------- printer strip */
function strip() {
  const p = $("#printer"), L = live, busy = ["RUNNING", "PREPARE", "PAUSE", "SLICING"].includes(L.state), nm = nice(L);
  p.dataset.s = busy ? "printing" : "none"; p.toggleAttribute("data-trouble", !!L.reload || (!!L.problem && !L.state));
  const txt = (a, b = "") => $("#ptext").replaceChildren(...[h("span", {}, a), b && h("span", {}, b)].filter(Boolean));
  if (L.problem && !L.state) txt(L.problem); else if (!busy) txt(`Printer idle${nm ? `. Last: ${nm}` : ""}`); else txt(`${L.state === "PAUSE" ? "Paused" : L.state === "RUNNING" ? "Printing" : "Getting ready"}: ${nm}`, `${L.pct ?? 0}%${L.left_min ? `, done ${new Date((L.at + L.left_min*60)*1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}` : ""}`);
  $("#pbar").hidden = !busy; $("#pbar i").style.width = `${L.pct || 0}%`;
}
const owner = id => S?.designs.find(d => d.pieces.some(p => p.files.includes(id)));
const nice = L => (L.fid && owner(L.fid)?.title) || clean(L.file || "");
const clean = s => s.replace(/(\.gcode)?(\.3mf)?$/i, "").replace(/_/g, " ").trim();

/* ---------------------------------------------------------------- gallery */
const FILTERS = [["all", "All", () => true], ["todo", "Not printed", s => ["none", "partly", "failed"].includes(s.state)], ["printed", "Printed", s => s.state === "printed"], ["ask", "Did this print?", s => s.ask && s.state !== "retired"], ["hold", "On hold or retired", s => ["hold", "retired"].includes(s.state)]];
const icon = p => h("svg", { svg: 1, viewBox: "0 0 24 24", "aria-hidden": "true" }, h("path", { svg: 1, d: p }));
function card(d) {
  const s = design(d), t = s.state === "partly" ? left(d) : total(d), tm = time(t);
  return h("div", { class: "cell" }, h("a", { class: `card${["hold", "retired"].includes(s.state) ? " off" : ""}`, href: `#/m/${d.id}` }, h("div", { class: "plate" }, picture(showFile(d), "")),
    h("div", { class: "txt" }, h("h3", {}, d.title), h("span", { class: "state", "data-s": s.state }, h("span", { class: "dot" }), s.label), h("span", { class: "facts" }, tm ? (s.state === "partly" ? `${tm} to go` : tm) : "Print time unknown"))),
    h("button", { class: "copy", "aria-label": `Copy the ID of ${d.title}`, title: `Copy ${tag(d)}`, onclick: () => copy(nameFor(d)) }, icon("M9 9h11v11H9zM5 15H4V4h11v1"), h("span", {}, "Copy ID")));
}
// folded topics are remembered in this browser; a search opens every topic so no match is hidden
const folded = new Set((() => { try { return JSON.parse(localStorage.getItem("folded")) || []; } catch { return []; } })());
const keep = () => { try { localStorage.setItem("folded", JSON.stringify([...folded])); } catch { /* private window: lasts until the page closes */ } };
function fold(btn, shut) { const g = btn.dataset.g; shut ? folded.add(g) : folded.delete(g); btn.setAttribute("aria-expanded", String(!shut)); btn.closest("h2").nextElementSibling.hidden = shut; }
function foldAll() { const bs = [...document.querySelectorAll(".fold")], shut = bs.some(b => b.getAttribute("aria-expanded") === "true"); bs.forEach(b => fold(b, shut)); keep(); foldLabel(); }
function foldLabel() { const b = $("#foldall"), bs = [...document.querySelectorAll(".fold")]; if (!b) return; b.hidden = !bs.length || !!query.trim(); b.textContent = bs.some(x => x.getAttribute("aria-expanded") === "true") ? "Collapse all" : "Expand all"; }
function gallery() {
  const all = S.designs.map(d => [d, design(d)]), typed = query.trim().toLowerCase(), id = typed.match(/print:([\w-]+)(?:\/([0-9a-f]{12}))?/), q = typed;
  const hit = ([d]) => id ? d.id === id[1] || (id[2] && d.pieces.some(p => p.files.includes(id[2]))) : !q || `${d.title} ${d.blurb} ${d.group} ${d.pieces.map(p => p.name + p.files.map(i => F(i).name)).join(" ")}`.toLowerCase().includes(q);
  const test = FILTERS.find(f => f[0] === filter)[2], list = all.filter(x => test(x[1]) && hit(x)), groups = new Map();
  const next = list.filter(([d, s]) => d.mine.plan === "next" && s.state !== "printed"); if (next.length) groups.set("Up next", next);
  for (const x of list) if (!next.includes(x)) groups.set(x[0].group, [...(groups.get(x[0].group) || []), x]);
  const body = h("div", {}, [...groups].map(([g, xs]) => { const t = xs.reduce((a, [d, s]) => { if (!["hold", "retired"].includes(s.state)) { const l = left(d); a.s += l.s; a.g += l.g; } return a; }, { s: 0, g: 0 }), tm = time(t), shut = !q && folded.has(g), n = `${xs.length} ${xs.length === 1 ? "model" : "models"}`;
    return [h("h2", { class: "group" }, h("button", { class: "fold", "data-g": g, "aria-expanded": String(!shut), disabled: !!q, onclick: e => { const b = e.currentTarget; fold(b, b.getAttribute("aria-expanded") === "true"); keep(); foldLabel(); } }, g, h("span", {}, tm ? `${n}, ${tm} left to print` : n))), h("div", { class: "grid", hidden: shut }, xs.map(([d]) => card(d)))]; }),
    !list.length && h("p", { class: "empty" }, q ? `Nothing matches "${query}".` : filter === "ask" ? "Nothing to confirm. Every print has a known result." : "Nothing here."));
  const old = $("#results"); body.id = "results";
  if (old) { old.replaceWith(body); document.querySelectorAll(".chip").forEach(c => { c.setAttribute("aria-pressed", c.dataset.f === filter); c.querySelector("b").textContent = all.filter(x => FILTERS.find(f => f[0] === c.dataset.f)[2](x[1])).length; }); foldLabel(); return; }
  main.replaceChildren(h("div", { class: "wrap" }, h("div", { class: "tools" },
    h("input", { type: "search", placeholder: "Search models", "aria-label": "Search models", value: query, oninput: e => { query = e.target.value; gallery(); } }),
    h("div", { class: "chips", role: "group", "aria-label": "Show" }, FILTERS.map(([k, n, t]) => h("button", { class: "chip", "data-f": k, "aria-pressed": String(filter === k), onclick: () => { filter = k; gallery(); } }, n, h("b", {}, String(all.filter(x => t(x[1])).length))))), h("button", { id: "foldall", class: "btn", onclick: foldAll }, "Collapse all")), body)); foldLabel();
}

/* ---------------------------------------------------------------- one model */
let at = {};                                     // which design / piece / version is open, and its viewer state
function model(id, fid) {
  const d = S.designs.find(x => x.id === id); if (!d) { location.hash = "#/"; return; }
  const p = d.pieces.find(x => x.files.includes(fid)) || needed(d).find(x => ["unsure", "none", "failed", "partly"].includes(piece(x).state)) || d.pieces[0], file = p.files.includes(fid) ? fid : cur(p);
  if (!$(".detail")) {
    main.replaceChildren(h("div", { class: "detail" }, stage(), sheet(h("aside", { class: "side", "aria-label": "Details" }))));
    try { viewer = new Viewer($(".stage canvas"), { onDraw: overlay }); viewer.onTap = tap; } catch (e) { note(e.message); }
  }
  side(d, p, file); if (at.design !== id) at.stop = "peek"; snap();
  if (at.file !== file) open(file);
  at.design = id; document.title = `${d.title}, 3D Printing Gallery`;
}
const note = t => { const m = $(".stage .msg"); if (m) { m.hidden = !t; m.textContent = t || ""; } };
function stage() {
  const views = Object.keys(VIEWS).map(v => h("button", { onclick: () => viewer?.view(v) }, v[0].toUpperCase() + v.slice(1)));
  const tog = (n, on, f, title) => h("button", { "aria-pressed": String(on), title, onclick: e => { const x = e.currentTarget.getAttribute("aria-pressed") !== "true"; e.currentTarget.setAttribute("aria-pressed", x); f(x); } }, n);
  return h("div", { class: "stage" }, h("canvas", { tabindex: "0", "aria-label": "3D model. Drag to turn it, scroll or pinch to zoom, arrow keys also turn it." }), h("svg", { class: "over", "aria-hidden": "true" }), h("p", { class: "msg", hidden: true }),
    h("a", { class: "out", href: "#/", "aria-label": "Back", onclick: e => { if (at.came) { e.preventDefault(); history_back(); } } }, icon("M15 5l-7 7 7 7")),
    h("div", { class: "ctl views", role: "group", "aria-label": "Views" }, views),
    h("div", { class: "ctl cutbox", hidden: true }, ["X", "Y", "Z"].map((n, i) => h("button", { "aria-pressed": String(i === 0), "aria-label": `Cut along ${n}`, onclick: e => { Object.assign(viewer.cut, { axis: i, flip: viewer.axes().e[i] < 0 }); e.currentTarget.parentNode.querySelectorAll("[aria-pressed]").forEach(b => b.setAttribute("aria-pressed", b === e.currentTarget)); viewer.draw(); } }, n)),
      h("input", { type: "range", min: "0", max: "1000", value: "500", "aria-label": "Cut position", oninput: e => { viewer.cut.t = e.target.value/1000; viewer.draw(); } }), h("button", { onclick: () => { viewer.cut.flip = !viewer.cut.flip; viewer.draw(); } }, "Flip")),
    h("div", { class: "ctl modes", role: "group", "aria-label": "Inspect" }, h("button", { class: "vbtn", "aria-expanded": "false", onclick: e => { const x = $(".stage").classList.toggle("showviews"); e.currentTarget.setAttribute("aria-expanded", x); } }, "Views"), tog("Measure", false, x => { at.pts = x ? [] : null; $(".stage").classList.toggle("measuring", x); readout(); viewer?.draw(); }, "Click two points on the part"),
      tog("Cut open", false, x => { $(".cutbox").hidden = !x; const i = [...document.querySelectorAll(".cutbox [aria-pressed]")].findIndex(b => b.getAttribute("aria-pressed") === "true"); if (viewer) { viewer.cut = x ? { axis: Math.max(0, i), t: $(".cutbox input").value/1000, flip: viewer.axes().e[Math.max(0, i)] < 0 } : null; viewer.draw(); } }, "Slice the part to see inside"),
      tog("Plate", true, x => { if (viewer) { viewer.plate = x; viewer.draw(); } }, "Show the printer's build plate"), tog("Edges", true, x => { if (viewer) { viewer.edges = x; viewer.draw(); } }, "Draw the edges")),
    h("div", { class: "readout", hidden: true, "aria-live": "polite" }));
}
async function open(file) {
  at.file = file; if (!viewer) return; note("Loading the model"); const slow = file;
  try {
    const m = await fetchMesh(file); if (at.file !== slow) return;
    const cut = viewer.cut; viewer.load(m); viewer.cut = cut; if (at.pts) at.pts = []; readout(); note(""); parts();
  } catch (e) { if (at.file === slow) note(F(file).error ? "This file couldn't be converted for viewing." : e.message); }
}
function tap(x, y) { if (!at.pts) return false; const k = viewer.pick(x, y, finger.matches ? 22 : 9); if (!k) return true; if (at.pts.length > 1) at.pts = []; at.pts.push(k.p); readout(); viewer.draw(); return true; }
function readout() {
  const r = $(".readout"); if (!r) return; r.hidden = !at.pts; if (!at.pts) return; const [a, b] = at.pts;
  if (!b) { const c = finger.matches ? "tap" : "click"; r.replaceChildren(a ? `Now ${c} the second point.` : `${c[0].toUpperCase()}${c.slice(1)} two points on the part. It snaps to corners.`); return; }
  const v = a.map((x, i) => Math.abs(x - b[i])), l = Math.hypot(...v); r.replaceChildren(h("strong", {}, `${l.toFixed(1)} mm`), `${(l/25.4).toFixed(2)} in`, h("br"), `Across ${v[0].toFixed(1)}, deep ${v[1].toFixed(1)}, up ${v[2].toFixed(1)}`);
}
function overlay(v) {
  const o = $(".over"); if (!o || v !== viewer) return; const q = (at.pts || []).map(p => v.project(p)).filter(Boolean), k = [];
  if (q.length === 2) k.push(h("line", { svg: 1, x1: q[0][0], y1: q[0][1], x2: q[1][0], y2: q[1][1] })); q.forEach(c => k.push(h("circle", { svg: 1, cx: c[0], cy: c[1], r: 5 }))); o.replaceChildren(...k);
}
function parts() {
  const box = $("#parts"), m = viewer?.mesh; if (!box || !m) return; const by = new Map(); m.items.forEach((it, i) => by.set(it.name, [...(by.get(it.name) || []), i]));
  box.hidden = by.size < 2; if (by.size < 2) return;
  box.replaceChildren(h("h2", {}, "Parts on this plate"), h("ul", { class: "rows" }, [...by].map(([n, ids]) => h("li", {}, h("button", { class: "row", "aria-pressed": "true", title: "Hide or show this part", onclick: e => {
    const on = e.currentTarget.getAttribute("aria-pressed") !== "true"; ids.forEach(i => on ? viewer.hidden.delete(i) : viewer.hidden.add(i)); e.currentTarget.setAttribute("aria-pressed", on); e.currentTarget.querySelector(".st").textContent = on ? "Shown" : "Hidden"; viewer.draw(); } },
    h("span", { class: "nm" }, clean(n.replace(/^.*\//, "").replace(/\.stl$/i, "")), h("small", {}, (() => { const a = [0, 1, 2].map(k => Math.max(...ids.map(i => m.items[i].hi[k])) - Math.min(...ids.map(i => m.items[i].lo[k]))); return `${a.map(mm).join(" x ")} mm`; })())), h("span", { class: "st" }, "Shown"))))));
}
/* On a phone the details are a sheet over the viewer: peek (name and status), half, or full. Elsewhere they are a plain column. */
function sheet(aside) {
  const box = h("div", { class: "sheet" }, h("button", { class: "grab", "aria-label": "Details", onclick: () => snap(at.stop === "peek" ? "half" : "peek") }, h("i")), aside); let g = null;
  box.addEventListener("touchstart", e => { const t = e.touches[0]; g = phone.matches && e.touches.length === 1 ? { y: t.clientY, h: box.offsetHeight, top: t.clientY - box.getBoundingClientRect().top, last: [t.clientY, e.timeStamp], v: 0 } : null; }, { passive: true });
  box.addEventListener("touchmove", e => {
    if (!g) return; const y = e.touches[0].clientY, up = g.y - y;
    if (!g.on) {                                     // the first movement decides: drag the sheet, or let its contents scroll
      if (!up) return; if (!(at.stop === "peek" || (aside.scrollTop <= 0 && (up < 0 || g.top < at.peek)))) { g = null; return; }
      if (!e.cancelable) { g = null; return; } e.preventDefault(); if (Math.abs(up) < 5) return; g.on = true; $(".detail").classList.add("drag");
    }
    e.preventDefault(); const s = stops(), dt = e.timeStamp - g.last[1]; if (dt > 0) { g.v = .6*g.v + .4*(g.last[0] - y)/dt; g.last = [y, e.timeStamp]; }
    $(".detail").style.setProperty("--sh", `${Math.max(s.peek*.8, Math.min(s.full, g.h + up))}px`);
  }, { passive: false });
  const end = () => { if (g?.on) { const s = stops(), want = box.offsetHeight + g.v*90; snap(Object.keys(s).reduce((a, k) => Math.abs(s[k] - want) < Math.abs(s[a] - want) ? k : a)); } g = null; };
  box.addEventListener("touchend", end); box.addEventListener("touchcancel", end);
  aside.addEventListener("focusin", e => { if (phone.matches && e.target.id === "note") snap("full"); });
  return box;
}
function stops() { const H = $(".detail").clientHeight, peek = at.peek + Math.max(0, parseFloat(getComputedStyle($(".side")).paddingBottom) - 28 || 0); return { peek, half: Math.max(peek + 140, Math.round(H*.54)), full: H - 64 }; }
function snap(to = at.stop || "peek") {
  const d = $(".detail"); if (!d) return; d.classList.remove("drag"); at.stop = to; if (viewer) viewer.pad = phone.matches ? 66 : 0; if (!phone.matches) return;
  const a = $(".side"), s = $(".side .state"); if (to === "peek") a.scrollTop = 0; at.peek = s.getBoundingClientRect().bottom - $(".sheet").getBoundingClientRect().top + a.scrollTop + 16;
  const px = stops(); d.dataset.stop = to; d.style.setProperty("--sh", `${px[to]}px`); d.style.setProperty("--cv", `${Math.min(px[to], px.half)}px`); $(".grab").setAttribute("aria-expanded", to !== "peek");
}
addEventListener("resize", () => snap());
const history_back = () => window.history.back();
// on a phone, switching piece or version replaces the page, so Back always leaves the model
document.addEventListener("click", e => { const a = e.target.closest?.(".side a.row"); if (a && phone.matches && !e.metaKey && !e.ctrlKey) { e.preventDefault(); location.replace(a.href); } });
function side(d, p, file) {
  const s = design(d), f = F(file), st = f.st, vi = p.files.indexOf(file), many = d.pieces.length > 1, box = $(".side"), top = box.scrollTop;
  const count = n => change("/api/mark", { file, printed: n }, n ? `Counted as printed ${n === 1 ? "once" : `${n} times`}` : "Marked as not printed");
  const fils = (f.filaments || []).map(x => h("div", {}, sw(x.color), `${x.type}, ${Math.round(x.grams)} g`));
  const runs = S.runs.filter(r => r.files?.some(i => p.files.includes(i)));
  const verLabel = i => p.files.length > 1 ? `Version ${i + 1}${i === p.files.length - 1 ? " (current)" : ""}` : "Only version";
  box.replaceChildren(...[
    h("a", { class: "back", href: "#/" }, "Back to all models"), h("h1", {}, d.title), h("span", { class: "state", "data-s": s.state }, h("span", { class: "dot" }), s.label), h("p", { class: "hint" }, d.blurb),
    h("div", { class: "ident" }, h("code", {}, tag(d, file)), h("button", { class: "btn", title: "Copies the model, piece, version and ID, ready to paste into a chat", onclick: () => copy(nameFor(d, p, file)) }, "Copy ID")), d.source && h("p", { class: "hint" }, `${d.source}.`), d.hold && h("p", { class: "hold hint" }, d.hold),
    many && h("h2", {}, "Pieces"), many && h("ul", { class: "rows" }, d.pieces.map(x => { const q = piece(x); return h("li", {}, h("a", { class: "row", href: `#/m/${d.id}/${cur(x)}`, "aria-current": x === p ? "true" : null, "data-s": x.want || q.done || q.state === "printing" ? q.state : "none" }, h("span", { class: "dot" }), h("span", { class: "nm" }, x.name), h("span", { class: "st" }, x.want ? (q.state === "partly" || x.want > 1 ? `${q.done} of ${x.want}` : LABEL[q.state]) : q.state === "printing" ? LABEL.printing : q.done ? "Printed" : "Optional"))); })),
    st.state === "unsure" && h("div", { class: "ask" }, h("p", {}, "This was sent to the printer, but nothing recorded how it ended. Did it print?"), h("div", { class: "count" }, h("button", { class: "btn main", onclick: () => count(1) }, "Yes, it printed"), h("button", { class: "btn", onclick: () => count(0) }, "No"))),
    h("h2", {}, "Times printed"), h("div", { class: "count" }, h("button", { class: "btn sq", "aria-label": "One fewer", disabled: !st.printed, onclick: () => count(st.printed - 1) }, "\u2212"), h("output", {}, String(st.printed)), h("button", { class: "btn sq", "aria-label": "One more", onclick: () => count(st.printed + 1) }, "+"),
      st.by_hand && h("button", { class: "btn", onclick: () => change("/api/mark", { file, printed: null }, "Using the printer's own record") }, "Use the printer's record")),
    h("p", { class: "hint" }, st.by_hand ? "You set this count. New prints still add to it." : st.printed ? `Last finished ${day(st.last, st.day_only)}.${st.note ? ` ${st.note}.` : ""}` : st.failed ? `Last try failed ${day(st.last, st.day_only)}.${st.note ? ` ${st.note}.` : ""}` : "This goes up by itself when the printer finishes this file."),
    h("h2", {}, many ? `${p.name}: this file` : "This file"),
    h("dl", { class: "spec" }, ...[["Size", f.size && [`${f.size.map(mm).join(" x ")} mm`, h("br"), `${f.size.map(x => (x/25.4).toFixed(1)).join(" x ")} in`]], ["Print time", dur(f.seconds) || "Not sliced"], ["Filament", fils.length ? fils : null], ["Supports", f.seconds ? (f.supports ? "Yes" : "None") : null], [f.seconds ? "Sliced" : "Saved", date(f.made)], ["File", f.path]].filter(x => x[1]).flatMap(([a, b]) => [h("dt", {}, a), h("dd", {}, b)])),
    h("div", { id: "parts", hidden: true }),
    p.files.length > 1 && h("details", { open: vi !== p.files.length - 1 || at.vers, ontoggle: e => at.vers = e.currentTarget.open }, h("summary", {}, `${p.files.length} versions, newest first`), h("ul", { class: "rows" }, p.files.map((i, k) => [i, k]).reverse().map(([i, k]) => { const x = F(i); return h("li", {}, h("a", { class: "row", href: `#/m/${d.id}/${i}`, "aria-current": i === file ? "true" : null, "data-s": x.st.state }, h("span", { class: "dot" }), h("span", { class: "nm" }, verLabel(k), h("small", {}, clean(x.name))), h("span", { class: "st" }, x.st.printed > 1 ? `Printed ${x.st.printed} times` : LABEL[x.st.state]))); }))),
    h("h2", {}, "Plan"), h("div", { class: "count" }, h("button", { class: "btn", "aria-pressed": String(d.mine.plan === "next"), onclick: () => change("/api/design", { id: d.id, plan: d.mine.plan === "next" ? "" : "next" }, d.mine.plan === "next" ? "Taken off Up next" : "Added to Up next") }, "Print next"), h("button", { class: "btn", "aria-pressed": String(d.mine.plan === "retired"), onclick: () => change("/api/design", { id: d.id, plan: d.mine.plan === "retired" ? "" : "retired" }, d.mine.plan === "retired" ? "Back in the gallery" : "Retired") }, "Retire")),
    h("h2", {}, h("label", { for: "note" }, "Notes")), h("textarea", { id: "note", placeholder: "Fit, changes to make, where it's installed", onchange: e => change("/api/design", { id: d.id, note: e.target.value }, "Note saved") }, d.mine.note || ""),
    runs.length > 0 && h("h2", {}, "Print history"), runs.length > 0 && h("ul", { class: "rows" }, runs.map(r => h("li", {}, h("div", { class: "row", "data-s": r.result }, h("span", { class: "dot" }), h("span", { class: "nm" }, r.end ? day(r.end, r.day_only) : "Now", r.note && h("small", {}, r.note)), h("span", { class: "st" }, r.result === "failed" ? "Failed" : LABEL[r.result])))))
  ].filter(Boolean)); box.scrollTop = at.design === d.id ? top : 0; parts();
}
const sw = c => { const e = h("span", { class: "sw" }); e.style.background = (c || "#888").slice(0, 7); return e; };

/* ---------------------------------------------------------------- history */
function history() {
  const L = live, busy = ["RUNNING", "PREPARE", "PAUSE", "SLICING"].includes(L.state);
  const now = h("section", { class: "now" }, h("h1", {}, L.problem && !L.state ? "Printer not connected" : busy ? nice(L) : "Printer idle"),
    L.problem && !L.state ? h("p", {}, `${L.problem}. The gallery keeps trying, and fills in what it missed from the print log.`) : busy ? [h("progress", { max: 100, value: L.pct || 0, "aria-label": "Progress" }), h("p", {}, [`${L.pct ?? 0}%`, L.layer && `layer ${L.layer.replace("/", " of ")}`, L.left_min && `${dur(L.left_min*60)} left`, L.nozzle && `nozzle ${Math.round(L.nozzle)}\u00b0`, L.bed && `plate ${Math.round(L.bed)}\u00b0`].filter(Boolean).join(", "))] : h("p", {}, L.file ? `Last job: ${nice(L)}` : ""),
    L.ams?.length && h("div", { class: "trays" }, L.ams.map(t => h("span", {}, sw(t.color), `A${t.slot} ${t.type}`))));
  main.replaceChildren(h("div", { class: "wrap narrow" }, now, h("table", {}, h("thead", {}, h("tr", {}, ["Finished", "Print", "Result", "Took"].map(x => h("th", { scope: "col" }, x)))), h("tbody", {}, S.runs.map(r => { const d = r.files?.length && owner(r.files[0]);
    return h("tr", {}, h("td", {}, r.end ? day(r.end, r.day_only) : "Now"), h("td", {}, d ? h("a", { href: `#/m/${d.id}/${r.files[0]}` }, d.title) : clean(r.name), h("small", {}, d ? clean(r.name) : "Not in the gallery"), r.note && h("small", {}, r.note)),
      h("td", {}, h("span", { class: "state", "data-s": r.result }, h("span", { class: "dot" }), r.result === "failed" ? "Failed" : LABEL[r.result])), h("td", { class: "took" }, r.start && r.end && !(r.seen_late && r.end - r.start < 120) ? dur(r.end - r.start) : "")); })))));
}

/* ---------------------------------------------------------------- pages */
function route(refreshing) {
  if (!S) return; const [, page, a, b] = location.hash.split("/"), kind = page === "m" ? "model" : page === "history" ? "history" : "gallery";
  if (kind === "model" && at.kind !== "model") at = { kind: at.kind }; if (kind !== "model" && viewer) { viewer.destroy(); viewer = null; at = {}; }
  if (kind !== at.kind && !refreshing) { if (at.kind === "gallery") scrollY = window.scrollY; }
  const was = at.kind; if (kind === "model" && was && was !== kind) at.came = true; at.kind = kind; document.body.dataset.page = kind; document.body.classList.toggle("fixed", kind === "model"); document.title = "3D Printing Gallery";
  document.querySelectorAll("nav a").forEach(x => x.dataset.page === kind || (kind === "model" && x.dataset.page === "gallery") ? x.setAttribute("aria-current", "page") : x.removeAttribute("aria-current"));
  if (kind === "model") model(a, b); else if (kind === "history") history(); else gallery();
  if (!refreshing && was !== kind) window.scrollTo(0, kind === "gallery" ? scrollY : 0); strip();
}
function refresh() { if (document.activeElement?.id === "note") { strip(); return; } route(true); }
window.addEventListener("hashchange", () => route());
$("#printer").addEventListener("click", e => { if (live.reload) { e.preventDefault(); location.reload(); } });
async function poll() {
  try {
    if (!document.hidden) { const l = await api("/api/live"), rev = S?.rev; live = l; if (!S || l.rev !== rev) { S = await api("/api/state"); live = S.live; refresh(); } else { strip(); if (at.kind === "history" && l.state === "RUNNING") history(); } }
  } catch (e) { live = { problem: e.out ? "Signed out. Tap to sign in." : "Connection lost. Tap to reload.", reload: true }; strip(); if (!S) main.replaceChildren(h("p", { class: "empty" }, "The gallery server isn't answering. This page tries again every few seconds.")); }
  setTimeout(poll, 5000);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && S) api("/api/live").then(l => { live = l; strip(); }).catch(() => {}); });
poll();
