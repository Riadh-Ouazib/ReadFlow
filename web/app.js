// ReadFlow - la séance de lecture (l'accueil, les cours et la révision sont dans home.js)
//  1. affiche le document : un texte, ou une diapo à la fois (chaque mot = <span class="w" data-w="w12">)
//  2. reçoit des points de regard (Tobii via le serveur, ou souris en simulation)
//  3. (option) vérifie la calibration sur 5 points et corrige le décalage moyen
//  4. lisse le signal, détecte les fixations (I-DT)
//  5. attribue chaque fixation à une LIGNE (avec un score de confiance), puis à un mot (gaze.js)
//  6. classe le mouvement (avance, régression, retour à la ligne...) et l'envoie au serveur
//  7. affiche l'indice, l'offre et le contenu des aides ; marques « à revoir » ; profil ouvert
//  8. rythme de la séance : « lue vite, à revoir ? », repère de reprise, pause choisie ; bandeau
//     « état du modèle » (touche M)
//  9. fin : pour un cours, les points à revoir ; pour un texte de démonstration (évaluation),
//     étiquetage des phrases difficiles, quiz, NASA-TLX, SUS

// ---------------------------------------------------------------- réglages
const FIX_DISPERSION_PX = 50;   // dispersion max d'une fixation (x + y)
const FIX_MIN_MS = 100;         // durée min d'une fixation
const FIX_SPLIT_MS = 1200;      // une fixation très longue est envoyée par morceaux
const MAX_FIX_MS = 2500;        // au-delà, regard (ou souris) immobile : ce n'est plus de la lecture
const SMOOTH_N = 4;             // moyenne glissante sur 4 échantillons (réduit le bruit)
const OFFER_TIMEOUT_MS = 12000; // une offre non touchée est considérée "ignorée"
const LINE_CONF_MIN = 0.7;      // en dessous : on ne sait pas quelle ligne est lue -> fixation ignorée
const GAZE_GAP_MS = 500;        // regard absent plus longtemps qu'un clignement : la lecture est interrompue
const OFFER_SEEN_MS = 1000;     // une offre restée moins longtemps à l'écran n'a pas été vue
const PROMPT_MS = { survol: 10000, pause: 20000 };   // question sans réponse : elle s'efface
const MARKER_MS = 5000;         // durée du repère de reprise
const CALIB_POINTS = [[.1, .12], [.9, .12], [.5, .5], [.1, .88], [.9, .88]];
const CALIB_SETTLE_MS = 800, CALIB_COLLECT_MS = 900;

let ws, mode, gazeSource, doc, currentHelpId = null, reading = false;
let slides = false, inCourse = false;     // affichage en diapos ? document d'un cours (et non de démonstration) ?
// Paramètres cachés (tests / démo) : ?demo=1  ?debug=1  ?cooldown=8&warmup=5&pending=2&cost=0.3
const URLP = new URLSearchParams(location.search);
const DEBUG = URLP.get("debug") === "1";
const SETTINGS = {};
for (const k of ["demo", "cooldown", "warmup", "pending", "cost", "min_baseline", "pause"])
  if (URLP.has(k)) SETTINGS[k] = k === "demo" ? 1 : +URLP.get(k);
let currentSent = null;
const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const esc = (s) => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const helps = new Map();   // help_id -> { label, kind, target, content, term }

function toast(msg, ms = 2500) {
  const t = $("toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.hidden = true, ms);
}

// ---------------------------------------------------------------- début de la séance
// opts : {id, mode, gaze, level, calib, prefs, page, seen} (préparé par home.js)
async function begin(opts) {
  const r = await fetch(`/api/documents/${encodeURIComponent(opts.id)}`);
  if (!r.ok) throw new Error("Ce document n'est plus disponible.");
  doc = await r.json();
  mode = opts.mode;
  gazeSource = opts.gaze;
  slides = doc.display === "diapos";
  inCourse = doc.course !== "demo";
  indexDocument(doc);
  $("app").hidden = false;
  $("topbar").hidden = false;
  document.body.classList.toggle("slides", slides);
  document.body.classList.toggle("in-course", inCourse);
  document.title = `${doc.title} · ReadFlow`;
  $("doc-title").textContent = doc.title;
  $("mode-badge").textContent = { adaptatif: "Adaptatif", manuel: "Manuel", controle: "Contrôle" }[mode];
  $("mode-badge").className = `badge ${mode}`;
  $("mark-here").hidden = !inCourse;
  $("sel-bar").querySelector('[data-act="mark"]').hidden = !inCourse;
  if (mode === "controle") {
    for (const t of ["profile", "history", "assistant"]) document.querySelector(`[data-tab="${t}"]`).hidden = true;
    for (const a of ["definition", "explication", "exemple", "ask"])
      $("sel-bar").querySelector(`[data-act="${a}"]`).hidden = true;
    $("help-here").hidden = true;
    $("help-empty").innerHTML = "<p>Lecture sans aide. Lisez à votre rythme, puis cliquez sur « Terminer la lecture ».</p>";
  } else if (mode === "manuel") {
    $("help-empty").querySelector("p").textContent =
      "Aucune aide ne vous sera proposée automatiquement : demandez-la quand vous en avez besoin.";
  }
  if (slides) renderSlide(Math.min(Math.max(1, opts.page || 1), doc.n_pages));
  else { renderText(doc); resumeText(opts.seen); }
  buildLayout();
  document.fonts?.ready.then(buildLayout);

  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onmessage = (e) => onServerMessage(JSON.parse(e.data));
  ws.onclose = () => { if (reading) toast("Connexion au serveur perdue.", 6000); };
  await new Promise((ok, ko) => { ws.onopen = ok; ws.onerror = () => ko(new Error("Le serveur ne répond pas.")); });
  send({ type: "start", user: opts.user, doc: doc.id, mode, gaze: gazeSource, level: opts.level,
         settings: SETTINGS, debug: DEBUG });
  if (slides) send({ type: "page", page, dur_ms: null });
  if (opts.prefs) send({ type: "onboarding", prefs: { ...opts.prefs, level: opts.level } });
  if (Object.keys(SETTINGS).length) toast(`Réglages de test actifs : ${JSON.stringify(SETTINGS)}`, 4000);

  if (gazeSource === "mouse") startMouseGaze(false);
  else if (gazeSource === "mouse_noisy") startMouseGaze(true);
  else if (gazeSource === "relay") startRelayGaze();
  // "tobii" : les points arrivent du serveur (messages "gaze")

  if (opts.calib) await runCalibration();
  reading = true;
  send({ type: "reading_start" });
}

// Retour au cours : on recharge la page, la séance suivante repart de zéro.
function backToCourse() {
  location.hash = `cours=${encodeURIComponent(doc.course)}`;
  location.reload();
}
$("leave").onclick = () => {
  if (reading && !inCourse && !confirm("Quitter sans répondre aux questions de fin ? Cette lecture sera incomplète.")) return;
  backToCourse();
};

function send(msg) { if (ws?.readyState === 1) ws.send(JSON.stringify(msg)); }

// Textes du document : une aide peut porter sur une diapo qui n'est plus affichée.
const sents = new Map(), paras = new Map(), words = new Map();
function indexDocument(d) {
  for (const b of d.blocks) {
    if (!b.sentences) continue;
    const page = b.page ?? null, texts = [];
    for (const s of b.sentences) {
      const text = s.words.map(w => w.text).join(" ");
      texts.push(text);
      sents.set(s.id, { text, page, para: b.id });
      for (const w of s.words) words.set(w.id, { text: w.text, sent: s.id });
    }
    paras.set(b.id, { text: texts.join(slides ? "\n" : " "), page });
  }
}

const marked = new Set();     // phrases et diapos marquées « à revoir »
const sentClass = (id) => `sent${marked.has(id) ? " marked" : ""}`;

function renderText(d) {
  const parts = [`<h1>${esc(d.title)}</h1>`];
  for (const b of d.blocks) {
    if (b.type === "heading") { parts.push(`<h${Math.min(4, b.level)}>${esc(b.text)}</h${Math.min(4, b.level)}>`); continue; }
    const html = b.sentences.map(s =>
      `<span class="${sentClass(s.id)}" data-s="${s.id}" data-p="${b.id}">` +
      s.words.map(w => `<span class="w" data-w="${w.id}">${esc(w.text)}</span>`).join(" ") +
      `</span>`).join(" ");
    parts.push(`<p data-p="${b.id}">${html}</p>`);
  }
  $("reader").innerHTML = parts.join("\n");
}

// Reprise d'un texte là où la lecture s'était arrêtée (sauf s'il était presque fini).
function resumeText(seen) {
  if (!seen || seen < 60 || seen > 0.95 * doc.n_words) return;
  const el = document.querySelector(`[data-w="w${seen - 1}"]`);
  if (!el) return;
  el.scrollIntoView({ block: "center" });
  toast("Reprise là où vous vous étiez arrêté(e).");
}

// ---------------------------------------------------------------- diapos
// La vraie page du PDF en image ; par-dessus, chaque bloc (.sent) et chaque mot (.w) à sa place,
// transparents : on peut les regarder, les sélectionner, double-cliquer dessus.
let page = 0, pageSince = 0;

function renderSlide(n) {
  page = n; pageSince = performance.now();
  const b = doc.blocks[n - 1];
  const html = b.sentences.map(s => {
    const x0 = Math.min(...s.words.map(w => w.box[0])), y0 = Math.min(...s.words.map(w => w.box[1]));
    const W = Math.max(...s.words.map(w => w.box[0] + w.box[2])) - x0;
    const H = Math.max(...s.words.map(w => w.box[1] + w.box[3])) - y0;
    const inner = s.words.map(w => {
      const [x, y, dx, dy] = w.box;
      return `<span class="w" data-w="${w.id}" data-l="${w.line}" style="left:${(100 * (x - x0) / W).toFixed(2)}%;` +
        `top:${(100 * (y - y0) / H).toFixed(2)}%;width:${(100 * dx / W).toFixed(2)}%;` +
        `height:${(100 * dy / H).toFixed(2)}%;font-size:${(dy * .8).toFixed(2)}cqh">${esc(w.text)} </span>`;
    }).join("");
    return `<span class="${sentClass(s.id)}" data-s="${s.id}" data-p="${b.id}" style="left:${x0}%;top:${y0}%;` +
      `width:${W.toFixed(2)}%;height:${H.toFixed(2)}%">${inner}</span>`;
  }).join("");
  $("reader").innerHTML = `
    <div class="stage" id="stage" style="--ratio:${b.ratio}">
      <div class="slide ${marked.has(b.id) ? "marked" : ""}" data-p="${b.id}">
        <img src="/api/slides/${encodeURIComponent(doc.id)}/${n}" alt="${esc(`Diapo ${n}${b.title ? " : " + b.title : ""}`)}" draggable="false">
        ${html}
      </div>
    </div>
    <nav class="slide-nav" aria-label="Diapos">
      <button class="icon-btn" id="slide-prev" title="Diapo précédente (←)" aria-label="Diapo précédente" ${n === 1 ? "disabled" : ""}>
        <svg viewBox="0 0 24 24"><path d="M15 5l-7 7 7 7"/></svg></button>
      <label><input id="slide-n" type="number" min="1" max="${doc.n_pages}" value="${n}" aria-label="Numéro de diapo"> / ${doc.n_pages}</label>
      <button class="icon-btn" id="slide-next" title="Diapo suivante (→)" aria-label="Diapo suivante" ${n === doc.n_pages ? "disabled" : ""}>
        <svg viewBox="0 0 24 24"><path d="M9 5l7 7-7 7"/></svg></button>
      ${b.sentences.length ? "" : `<span class="muted small">Pas de texte sur cette diapo : ReadFlow ne peut pas y proposer d'aide.</span>`}
    </nav>`;
  $("slide-prev").onclick = () => goPage(page - 1);
  $("slide-next").onclick = () => goPage(page + 1);
  $("slide-n").onchange = (e) => goPage(Math.round(+e.target.value));
  $("progress-bar").style.width = `${100 * n / doc.n_pages}%`;
  if (n < doc.n_pages) new Image().src = `/api/slides/${encodeURIComponent(doc.id)}/${n + 1}`;
}

function goPage(n) {
  if (!slides || !reading) return;
  if (!(n >= 1 && n <= doc.n_pages) || n === page) { $("slide-n").value = page; return; }
  flushFixation();
  document.querySelectorAll(".offer").forEach(o => o._close?.("ignore"));
  hideSelBar();
  const spent = Math.round(performance.now() - pageSince);
  renderSlide(n);
  win = []; recent = []; lastFix = null; contNext = false; runMs = 0;
  currentSent = null;
  $("chat-focus-text").textContent = "—";
  send({ type: "page", page: n, dur_ms: spent });
  buildLayout();
  highlightTarget();
  window.scrollTo(0, 0);
}

// ---------------------------------------------------------------- points à revoir
function markHere(sid) {
  if (reading && inCourse) send({ type: "mark", ...(sid ? { sent_id: sid } : {}) });
}
$("mark-here").onclick = () => markHere();
function onMarked(m) {
  const id = m.sent_id ?? m.para_id;
  if (m.on) marked.add(id); else marked.delete(id);
  const el = m.sent_id ? document.querySelector(`[data-s="${id}"]`) : document.querySelector(`.slide[data-p="${id}"], p[data-p="${id}"]`);
  el?.classList.toggle("marked", m.on);
  toast(!m.on ? "Retiré des points à revoir." : m.sent_id ? "Passage gardé pour la prochaine séance."
                                             : `${slides ? "Diapo gardée" : "Paragraphe gardé"} pour la prochaine séance.`);
}

// ---------------------------------------------------------------- rythme de la séance (server/pacing.py)
// Une seule question à la fois, en bas de l'écran ; elle ne bloque pas la lecture et s'efface seule.
let promptTimer = null, pausedAt = 0;
function showPrompt(m) {
  if (!reading) return;
  const buttons = m.kind === "survol" ? [["accept", "À revoir"], ["reject", "Non"]]
    : [["accept", "Faire une pause"], ["reject", "Plus tard"], ...(m.suggest ? [["longer", `Toutes les ${m.suggest} min`]] : [])];
  $("prompt").innerHTML = `<span>${esc(m.kind === "survol" ? `${m.page ? `Diapo ${m.page} lue` : "Paragraphe précédent lu"} vite. À revoir la prochaine fois ?`
    : `${m.minutes < 1 ? "Moins d'une minute" : `${Math.round(m.minutes)} min`} de lecture. Faire une pause ?`)}</span>` +
    buttons.map(([a, t], i) => `<button class="btn small ${i ? "" : "primary"}" data-a="${a}">${esc(t)}</button>`).join("");
  $("prompt").hidden = false;
  const answer = (action) => {
    closePrompt();
    send({ type: "prompt_response", kind: m.kind, action });
    if (m.kind === "pause" && action === "accept") startPause();
  };
  $("prompt").onclick = (e) => { const b = e.target.closest("button"); if (b) answer(b.dataset.a); };
  promptTimer = setTimeout(() => answer("ignore"), PROMPT_MS[m.kind]);
}
function closePrompt() { clearTimeout(promptTimer); $("prompt").hidden = true; }

function startPause() {
  onGazeLost();
  reading = false; pausedAt = Date.now();
  $("pause").hidden = false;
  $("pause-end").focus();
}
$("pause-end").onclick = () => {
  $("pause").hidden = true;
  lastFix = null; lastSampleAt = 0; pageSince += Date.now() - pausedAt;
  reading = true;
  send({ type: "resume" });
};

// Repère de reprise : le dernier mot lu, montré quelques secondes après une longue absence du regard.
function showMarker(m) {
  const word = document.querySelector(`[data-w="${m.word_id}"]`), sent = word?.closest(".sent");
  if (!sent || !reading) return;
  document.querySelectorAll(".resume-here").forEach(e => e.classList.remove("resume-here"));
  for (const el of [sent, word]) el.classList.add("resume-here");
  const r = word.getBoundingClientRect();
  if (r.top < 60 || r.bottom > innerHeight) word.scrollIntoView({ block: "center" });
  setTimeout(() => { for (const el of [sent, word]) el.classList.remove("resume-here"); }, MARKER_MS);
}

// Bandeau « état du modèle » (touche M) : les nombres de la règle P × B ≥ C, phrase par phrase.
const SITUATION_SHORT = { terme: "Terme", phrase: "Phrase", lien: "Lien", idee: "Idée", passage: "Passage" };
const fr = (x) => x.toFixed(2).replace(".", ",");
function toggleModel() {
  $("model").hidden = !$("model").hidden;
  send({ type: "watch_model", on: !$("model").hidden });
  $("model").innerHTML = `<p class="muted">Regardez une phrase : ses indices s'affichent ici.</p>`;
}
function renderModel(m) {
  const need = m.benefit ? Math.min(1, m.cost / m.benefit) : 1;
  $("model").innerHTML = `
    <div class="m-row"><b>Bloqué ici ?</b>
      <div class="m-bar"><i style="width:${100 * m.p}%"></i><em style="left:${100 * need}%" title="P nécessaire"></em></div>
      <span>P = ${fr(m.p)} <small>(texte seul : ${fr(m.start)})</small></span></div>
    <div class="m-row"><b>Pourquoi ?</b><div class="m-points">${Object.entries(m.points).map(([k, v]) =>
      `<span class="${k === m.situation ? "on" : ""}">${SITUATION_SHORT[k]} ${v}</span>`).join("")}</div>
      <span>${esc(m.kind ?? "aucune aide")}, B = ${fr(m.benefit)}</span></div>
    <div class="m-row"><b>On propose ?</b><span class="m-rule">P × B = ${fr(m.score)} ${m.score >= m.cost ? "≥" : "&lt;"} C = ${fr(m.cost)}</span>
      <span class="m-decision">${esc(m.decision)}</span></div>`;
}

// ---------------------------------------------------------------- onglets du panneau
document.querySelectorAll(".tab").forEach(t => t.onclick = () => showTab(t.dataset.tab));
function showTab(name) {
  document.querySelectorAll(".tab").forEach(t => t.classList.toggle("active", t.dataset.tab === name));
  document.querySelectorAll(".pane").forEach(p => p.classList.toggle("active", p.id === `pane-${name}`));
}

// ---------------------------------------------------------------- sources de regard
const gauss = () => Math.sqrt(-2 * Math.log(1 - Math.random())) * Math.cos(2 * Math.PI * Math.random());

function startMouseGaze(noisy) {
  // "mouse"       : la souris = le regard.
  // "mouse_noisy" : imite un eye tracker : bruit plus fort + décalage constant
  //                 (pour tester l'attribution de ligne et la correction de calibration).
  let mx = -1, my = -1, inside = false;
  document.addEventListener("mousemove", e => { mx = e.clientX; my = e.clientY; inside = true; });
  document.documentElement.addEventListener("mouseleave", () => { inside = false; onGazeLost(); });
  const off = noisy ? { x: (Math.random() - .5) * 16, y: 10 + Math.random() * 8 } : { x: 0, y: 0 };
  const sd = noisy ? 8 : 0.5;
  setInterval(() => {
    if (!inside || document.hidden) return;
    onGazeSample(mx + off.x + gauss() * sd, my + off.y + gauss() * sd, performance.now());
  }, 16);
}

function startRelayGaze() {
  // Teste le chemin du Tobii sans le Tobii : la position de la souris (en coordonnées
  // écran normalisées, comme le SDK Tobii) part au serveur, qui la renvoie comme un
  // échantillon "gaze". On passe donc par la même conversion que le vrai Tobii.
  let sx = -1, sy = -1;
  document.addEventListener("mousemove", e => { sx = e.screenX / screen.width; sy = e.screenY / screen.height; });
  setInterval(() => { if (sx >= 0) send({ type: "mouse_sample", x: sx, y: sy }); }, 16);
}

function tobiiToViewport(gx, gy) {
  // Tobii donne des coordonnées normalisées sur tout l'écran.
  // En plein écran (F11), les décalages de la fenêtre valent 0.
  const borderX = (window.outerWidth - window.innerWidth) / 2;
  const borderTop = window.outerHeight - window.innerHeight;
  return [gx * screen.width - window.screenX - borderX,
          gy * screen.height - window.screenY - borderTop];
}

// ---------------------------------------------------------------- calibration (vérification)
let calibSamples = null;          // non null pendant la collecte d'un point
let gazeOffset = { x: 0, y: 0 };  // décalage moyen mesuré, soustrait ensuite

async function runCalibration() {
  const ov = $("calib"), target = $("calib-target"), msg = $("calib-msg");
  ov.hidden = false;
  for (;;) {
    gazeOffset = { x: 0, y: 0 };
    $("calib-result").hidden = true;
    target.hidden = false;
    msg.textContent = "Regardez le point rouge jusqu'à ce qu'il se déplace.";
    const pts = [];
    for (const [fx, fy] of CALIB_POINTS) {
      const tx = fx * innerWidth, ty = fy * innerHeight;
      target.style.left = tx + "px"; target.style.top = ty + "px";
      await sleep(CALIB_SETTLE_MS);
      calibSamples = [];
      await sleep(CALIB_COLLECT_MS);
      const s = calibSamples; calibSamples = null;
      if (s.length < 5) continue;
      const mx = s.reduce((a, p) => a + p.x, 0) / s.length;
      const my = s.reduce((a, p) => a + p.y, 0) / s.length;
      pts.push({ tx, ty, dx: mx - tx, dy: my - ty, n: s.length });
    }
    target.hidden = true;
    const r = summarizeCalibration(pts);
    send({ type: "calibration", ...r });
    msg.innerHTML = r.text;
    $("calib-result").hidden = false;
    const choice = await new Promise(res => {
      $("calib-retry").onclick = () => res("retry");
      $("calib-ok").onclick = () => res("ok");
    });
    if (choice === "ok") {
      if (r.valid && $("calib-correct").checked) gazeOffset = r.offset;
      break;
    }
  }
  ov.hidden = true;
}

function summarizeCalibration(pts) {
  if (pts.length < 3) return { valid: false, n_points: pts.length,
    text: "Pas assez de points de regard reçus. Vérifiez la source du regard puis recommencez." };
  const ox = pts.reduce((a, p) => a + p.dx, 0) / pts.length;
  const oy = pts.reduce((a, p) => a + p.dy, 0) / pts.length;
  const err = pts.reduce((a, p) => a + Math.hypot(p.dx, p.dy), 0) / pts.length;
  const resid = pts.reduce((a, p) => a + Math.hypot(p.dx - ox, p.dy - oy), 0) / pts.length;
  const ratio = resid / layout.pitch;   // erreur exprimée en interlignes
  const verdict = ratio <= 0.5 ? "bonne" : ratio <= 1 ? "moyenne (risque de confusion entre lignes)"
                                         : "mauvaise : recalibrez avec Tobii Eye Tracker Manager";
  return { valid: true, n_points: pts.length, error_px: Math.round(err), residual_px: Math.round(resid),
           offset: { x: Math.round(ox), y: Math.round(oy) }, line_pitch_px: Math.round(layout.pitch),
           text: `Erreur moyenne : <b>${Math.round(err)} px</b> ; après correction du décalage
                  (${Math.round(ox)}, ${Math.round(oy)}) : <b>${Math.round(resid)} px</b>,
                  soit ${ratio.toFixed(2)} interligne. Calibration <b>${verdict}</b>.` };
}

// ---------------------------------------------------------------- modèle des lignes (voir gaze.js)
let layout = { lines: [], pos: new Map(), pitch: 43 };
let lastFix = null;   // dernière fixation attribuée { line, pos, n, idx, block, move }

function buildLayout() {
  const boxes = [];
  for (const el of document.querySelectorAll("#reader .w")) {
    const r = el.getBoundingClientRect();
    if (!r.height) continue;
    boxes.push({ id: el.dataset.w, idx: +el.dataset.w.slice(1), block: el.parentElement.dataset.s, line: `${el.parentElement.dataset.s}/${el.dataset.l}`,
                 left: r.left + scrollX, right: r.right + scrollX, top: r.top + scrollY, bottom: r.bottom + scrollY });
  }
  layout = Gaze.buildLines(boxes, slides);
}
let resizeTimer;
window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(buildLayout, 200); });

// ---------------------------------------------------------------- lissage + fixations (I-DT)
let win = [];      // échantillons de la fixation en cours
let recent = [];   // derniers échantillons bruts (lissage)
let contNext = false, runMs = 0;   // fixation envoyée par morceaux : suite ? durée cumulée
let maxIdx = -1;
let lastSampleAt = 0, fixSentAt = 0;

function onGazeSample(x, y, t) {
  x -= gazeOffset.x; y -= gazeOffset.y;
  if (calibSamples) { calibSamples.push({ x, y }); return; }
  if (!reading) return;
  const now = performance.now(), gap = lastSampleAt ? now - lastSampleAt : 0;
  lastSampleAt = now;
  if (gap > GAZE_GAP_MS) {       // regard perdu, ou appareil qui n'envoyait plus rien
    onGazeLost(); lastFix = null;
    send({ type: "gaze_gap", dur_ms: Math.round(gap) });
  }
  recent.push({ x, y });
  if (recent.length > SMOOTH_N) recent.shift();
  x = recent.reduce((a, s) => a + s.x, 0) / recent.length;
  y = recent.reduce((a, s) => a + s.y, 0) / recent.length;
  moveDot(x, y);   // point affiché = position lissée (ne tremble pas)

  win.push({ x, y, t });
  const xs = win.map(s => s.x), ys = win.map(s => s.y);
  const dispersion = (Math.max(...xs) - Math.min(...xs)) + (Math.max(...ys) - Math.min(...ys));
  if (dispersion > FIX_DISPERSION_PX) {
    const last = win.pop();
    flushFixation();
    win = [last]; contNext = false; runMs = 0;
  } else if (t - win[0].t > FIX_SPLIT_MS) {
    flushFixation();
    win = []; contNext = true;
  }
}

// Regard perdu. Un clignement (quelques dixièmes de seconde) ne casse pas le suivi de la ligne lue.
function onGazeLost() {
  flushFixation();
  win = []; recent = []; contNext = false; runMs = 0;
}

function flushFixation() {
  if (win.length < 2) return;
  const dur = win[win.length - 1].t - win[0].t;
  if (dur < FIX_MIN_MS) return;
  runMs += dur;
  if (contNext && runMs > MAX_FIX_MS) return;   // pointeur posé et oublié : on ignore
  const cx = win.reduce((a, s) => a + s.x, 0) / win.length;
  const cy = win.reduce((a, s) => a + s.y, 0) / win.length;
  const a = Gaze.pickWord(layout, cx + scrollX, cy + scrollY, lastFix, slides);
  document.querySelector(".w.current")?.classList.remove("current");
  document.querySelector(".w.uncertain")?.classList.remove("uncertain");
  const base = { type: "fixation", dur: Math.round(dur), x: Math.round(cx), y: Math.round(cy), cont: contNext };
  if (!a) return send({ ...base, word_id: null });
  const el = document.querySelector(`[data-w="${a.word.id}"]`);
  if (a.conf < LINE_CONF_MIN) {
    el.classList.add("uncertain");
    return send({ ...base, word_id: null, line: a.line, conf: +a.conf.toFixed(2) });
  }
  const cur = layout.pos.get(a.word.id);
  const move = Gaze.classifyMove(lastFix, cur, slides);
  lastFix = { ...cur, move, front: Math.max(lastFix?.front ?? 0, cur.line) };
  el.classList.add("current");
  const sid = words.get(a.word.id).sent;
  if (sid !== currentSent) {
    currentSent = sid;
    $("chat-focus-text").textContent = sents.get(sid).text;
  }
  if (!slides && a.word.idx > maxIdx) {
    maxIdx = a.word.idx;
    $("progress-bar").style.width = `${Math.min(100, 100 * (maxIdx + 1) / doc.n_words)}%`;
  }
  fixSentAt = performance.now();
  send({ ...base, word_id: a.word.id, line: a.line, conf: +a.conf.toFixed(2), move });
}

const dot = $("gaze-dot");
function moveDot(x, y) { dot.style.left = x + "px"; dot.style.top = y + "px"; }
function toggleGaze() {
  dot.hidden = !dot.hidden;
  document.body.classList.toggle("debug", !dot.hidden);
  $("toggle-gaze").classList.toggle("on", !dot.hidden);
}
$("toggle-gaze").onclick = toggleGaze;

// ---------------------------------------------------------------- messages du serveur
function onServerMessage(m) {
  switch (m.type) {
    case "gaze": {
      if (!m.valid) return onGazeLost();
      const [x, y] = tobiiToViewport(m.x, m.y);
      return onGazeSample(x, y, m.t);
    }
    case "help_hint": return showHint(m.sent_id);
    case "hint_clear": return clearHint(m.sent_id);
    case "help_offer": clearHint(m.target.sent_id); return showOffer(m);
    case "help_loading": return showHelp(m, null);
    case "help_content": return showHelp(m, m.content);
    case "help_error": return showHelpError(m);
    case "prompt": return showPrompt(m);
    case "prompt_close": return closePrompt();
    case "resume_marker": return showMarker(m);
    case "model": return renderModel(m);
    case "marked": return onMarked(m);
    case "points_saved": return backToCourse();
    case "profile": return renderProfile(m);
    case "summary": return m.points ? showEndOfCourse(m) : showSummary(m);
    case "answer": return showAnswer(m);
    case "notice": return toast(m.text, 3500);
    case "settings": return fillDebug(m.settings);
  }
}

// ---------------------------------------------------------------- étape 1 : indice discret
// La marge des indices et des offres : celle du texte, ou le côté de la diapo.
const margin = () => $("stage") ?? $("reader");
function placeInMargin(item, sent) {
  const box = margin();
  const top = sent.getBoundingClientRect().top - box.getBoundingClientRect().top;
  box.appendChild(item);
  item.style.top = Math.max(0, slides ? Math.min(top, box.clientHeight - item.offsetHeight) : top) + "px";
}
function showHint(sid) {
  const sent = document.querySelector(`.sent[data-s="${sid}"]`);
  if (!sent || !reading) return;
  sent.classList.add("hinted");
  const d = document.createElement("button");
  d.className = "hint-dot"; d.dataset.hint = sid;
  d.title = "Ce passage semble difficile : cliquer pour obtenir une aide";
  d.onclick = () => { send({ type: "hint_click", sent_id: sid }); clearHint(sid); };
  placeInMargin(d, sent);
  const from = fixSentAt;
  requestAnimationFrame(() => send({ type: "hint_shown", sent_id: sid, latency_ms: Math.round(performance.now() - from) }));
}
function clearHint(sid) {
  document.querySelector(`[data-s="${sid}"]`)?.classList.remove("hinted");
  document.querySelector(`.hint-dot[data-hint="${sid}"]`)?.remove();
}

// ---------------------------------------------------------------- étape 2 : offre dans la marge
const BULB = `<svg viewBox="0 0 24 24"><path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.4 1 1.1 1 1.8V16h5v-.3c0-.7.4-1.4 1-1.8A6 6 0 0 0 12 3z"/></svg>`;

// Ce sur quoi porte une aide : le terme, la phrase ou tout le passage.
const nbsp = (s) => s.replace(/« /g, "«\u00a0").replace(/ »/g, "\u00a0»");      // « mot » jamais coupé en fin de ligne
const aboutText = (o) => o.term ? `« ${o.term} »` : o.target.level === "paragraph" ? (slides ? "cette diapo" : "ce paragraphe")
                                                                                   : slides ? "ce passage" : "cette phrase";

function showOffer(m) {
  const sent = document.querySelector(`.sent[data-s="${m.target.sent_id}"]`);
  if (!sent || !reading) return send({ type: "help_response", help_id: m.help_id, action: "ignore", seen: false });
  sent.classList.add("offered");
  const el = document.createElement("div");
  el.className = "offer";
  // Deux causes possibles : un bouton pour chacune, et c'est le lecteur qui dit laquelle est la bonne.
  const two = m.other && [m, m.other].map((o, i) =>
    `<button class="yes" data-a="accept"${i ? " data-other" : ""}><b>${esc(o.label)}</b><span>${esc(aboutText(o))}</span></button>`);
  el.innerHTML = (two
    ? `<div class="o-head">${BULB}<span>Besoin d'aide ?</span></div>
       <div class="o-actions two">${two.join("")}<button data-a="reject">Non</button></div>`
    : `<div class="o-head">${BULB}<span>${esc(m.label)} ?</span></div>
       <div class="o-sub" title="${esc(aboutText(m))}">pour ${esc(aboutText(m))}</div>
       <div class="o-actions"><button class="yes" data-a="accept">Voir</button><button data-a="reject">Non</button></div>`)
    + `<button class="o-why" aria-expanded="false">Pourquoi ?</button>
       <p class="o-reason" hidden>${esc(nbsp([m, ...(m.other ? [m.other] : [])].map(o => o.why).join(" ")))}</p>
       <div class="o-timer" style="animation-duration:${OFFER_TIMEOUT_MS}ms"></div>`;
  placeInMargin(el, sent);

  // Une offre restée hors de l'écran ne dit rien sur les goûts du lecteur : on mesure si elle a été visible.
  let shownMs = 0, shownSince = null;
  const count = (on) => {
    if (shownSince !== null) shownMs += performance.now() - shownSince;
    shownSince = on && !document.hidden ? performance.now() : null;
  };
  const watch = new IntersectionObserver(es => count(es[es.length - 1].isIntersecting), { threshold: .5 });
  watch.observe(el);

  const close = (action, other = false) => {
    if (el.dataset.done) return;
    el.dataset.done = "1";
    clearTimeout(timer);
    watch.disconnect(); count(false);
    send({ type: "help_response", help_id: m.help_id, action, other, seen: action !== "ignore" || shownMs >= OFFER_SEEN_MS });
    sent.classList.remove("offered");
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 400);
  };
  el.querySelectorAll("[data-a]").forEach(b => b.onclick = () => close(b.dataset.a, "other" in b.dataset));
  let timer = setTimeout(() => close("ignore"), OFFER_TIMEOUT_MS);
  el.querySelector(".o-why").onclick = (e) => {       // lire la raison prend du temps : le délai repart
    e.target.setAttribute("aria-expanded", "true"); e.target.hidden = true;
    el.querySelector(".o-reason").hidden = false;
    clearTimeout(timer); timer = setTimeout(() => close("ignore"), OFFER_TIMEOUT_MS);
    const bar = el.querySelector(".o-timer"); bar.replaceWith(bar.cloneNode());
  };
  el._close = close;
}

// ---------------------------------------------------------------- étape 3 : contenu de l'aide
let shownTarget = null;     // cible de l'aide affichée (sa diapo peut ne plus être à l'écran)

const targetText = (t) => t.level === "paragraph" ? paras.get(t.para_id).text : sents.get(t.sent_id).text;
const targetPage = (t) => sents.get(t.sent_id)?.page ?? paras.get(t.para_id)?.page ?? null;
function targetSents(t) {
  return t.level === "paragraph" ? [...document.querySelectorAll(`.sent[data-p="${t.para_id}"]`)]
                                 : [...document.querySelectorAll(`.sent[data-s="${t.sent_id}"]`)];
}
function highlightTarget() {
  document.querySelectorAll(".focus, .helped").forEach(e => e.classList.remove("focus", "helped"));
  if (!shownTarget) return;
  targetSents(shownTarget).forEach(s => s.classList.add("helped"));
  if (shownTarget.word_id) document.querySelector(`[data-w="${shownTarget.word_id}"]`)?.classList.add("focus");
}

function showHelp(m, content) {
  currentHelpId = m.help_id;
  showTab("help");
  $("help-empty").hidden = true;
  $("help-card").hidden = false;
  $("help-kind").textContent = m.label;
  const t = m.target, text = targetText(t);
  const word = t.word_id && words.get(t.word_id)?.text.replace(/^[«("'’]+|[.,;:!?)»"]+$/g, "");
  $("help-target").textContent = word ? `« ${word} » — ${text.slice(0, 160)}${text.length > 160 ? "…" : ""}` : text.slice(0, 260);
  $("help-why").hidden = !m.why;
  $("help-why-text").textContent = nbsp(m.why ?? "");
  shownTarget = t;
  highlightTarget();

  const box = $("help-content");
  box.classList.remove("error");
  $("help-feedback").hidden = content === null;
  if (content === null) { box.textContent = "…"; box.classList.add("loading"); }
  else {
    box.classList.remove("loading");
    box.textContent = content;
    if (m.kind === "mots_cles") highlightKeywords(targetSents(t), content.split("\n")[0]);
    addHistory(m, content);
  }
  $("help-feedback").querySelectorAll("button").forEach(b => b.classList.remove("done"));
}

function showHelpError(m) {
  if (currentHelpId !== m.help_id) return;       // une autre aide a été demandée entre-temps
  const box = $("help-content");
  box.classList.remove("loading"); box.classList.add("error");
  box.textContent = m.text;
}

function highlightKeywords(scopes, line) {
  const norm = s => s.toLowerCase().replace(/[.,;:!?()«»"'’]/g, "").trim();
  const keys = line.split(",").map(k => norm(k.trim())).filter(Boolean);
  const words = scopes.flatMap(s => [...s.querySelectorAll(".w")]);
  for (const key of keys) {
    const parts = key.split(/\s+/);
    for (let i = 0; i + parts.length <= words.length; i++) {
      if (parts.every((p, j) => norm(words[i + j].textContent) === p))
        for (let j = 0; j < parts.length; j++) words[i + j].classList.add("key");
    }
  }
}

function closeHelp() {
  $("help-card").hidden = true;
  $("help-empty").hidden = false;
  document.querySelectorAll(".helped, .focus, .key").forEach(e => e.classList.remove("helped", "focus", "key"));
  currentHelpId = null; shownTarget = null;
}
$("help-close").onclick = closeHelp;

// ---------------------------------------------------------------- historique
function addHistory(m, content) {
  if (helps.has(m.help_id)) return;
  helps.set(m.help_id, { ...m, content });
  $("history-empty").hidden = true;
  $("history-count").textContent = helps.size;
  const t = m.target, where = targetPage(t);
  const li = document.createElement("li");
  const time = new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  li.innerHTML = `<div class="h-top"><span class="chip">${esc(m.label)}</span><span class="muted small">${where ? `diapo ${where} · ` : ""}${time}</span></div>
    <div class="h-text">${esc(m.term ? "« " + m.term + " »" : targetText(t).slice(0, 140))}</div>`;
  li.onclick = () => {
    if (where) goPage(where);
    showHelp(helps.get(m.help_id), content);
    if (!slides) targetSents(t)[0]?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  $("history").prepend(li);
}

// ---------------------------------------------------------------- retours sur l'aide (boucle longue)
$("help-feedback").addEventListener("click", e => {
  const b = e.target.closest("button");
  if (!b || !currentHelpId) return;
  b.classList.add("done");
  send({ type: "help_rating", help_id: currentHelpId,
         useful: b.dataset.useful ? b.dataset.useful === "true" : null,
         length: b.dataset.length ?? null });
  if (b.dataset.length) toast(b.dataset.length === "plus_court" ? "Les prochaines aides seront plus courtes."
                                                                : "Les prochaines aides seront plus détaillées.");
});

// ---------------------------------------------------------------- profil ouvert
const LEVEL_TXT = { debutant: "Débutant", intermediaire: "Intermédiaire", avance: "Avancé" };
let profile = null;

function renderProfile(p) {
  profile = p;
  const f = $("p-frequency");
  if (document.activeElement !== f) f.value = p.frequency;
  $("freq-label").textContent = `seuil de difficulté ≈ ${Math.round(Math.min(1, p.threshold) * 100)} %`;
  document.querySelectorAll("#p-detail button").forEach(b => b.classList.toggle("on", +b.dataset.v === p.detail));
  document.querySelectorAll("#p-level button").forEach(b => b.classList.toggle("on", b.dataset.v === p.level));
  $("p-situations").innerHTML = p.situations.map(s => `<li><b>${esc(s.label)}</b>${Object.entries(s.helps).map(([k, v]) =>
    `<div class="p-help ${k === s.best ? "best" : ""} ${p.disabled.includes(k) ? "off" : ""}"><span>${esc(p.labels[k])}</span>
      <div class="bar"><i style="width:${Math.round(v * 100)}%"></i></div><span class="muted">${Math.round(v * 100)}%</span></div>`).join("")}</li>`).join("");
  $("p-kinds").innerHTML = Object.entries(p.labels).map(([k, name]) =>
    `<label><input type="checkbox" data-k="${k}" ${p.disabled.includes(k) ? "" : "checked"}>${esc(name)}</label>`).join("");
  $("p-terms").innerHTML = p.known_terms.length
    ? p.known_terms.map(t => `<span class="term">${esc(t)}<button data-t="${esc(t)}" title="Oublier ce terme">×</button></span>`).join("")
    : `<span class="muted small">Aucun pour l'instant.</span>`;
  const c = p.counts;
  $("p-stats").innerHTML = [["Proposées", c.offers], ["Acceptées", c.accepted], ["Demandées", c.manual],
    ["Refusées", c.rejected], ["Efficaces", c.resolved], ["Séances", p.sessions]]
    .map(([l, v]) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`).join("");
  const r = p.requests;
  $("p-tech").textContent =
    `coût d'interruption C = ${p.interrupt_cost}\nrègle : P × B(situation, aide) ≥ C, avec P = (1−α)·P(difficulté) + α·P(demande)\n` +
    `délai min. entre aides = ${p.cooldown_s} s\n` +
    `signal « lue vite » : B = ${p.skim_benefit} ; repère de reprise après ${p.marker_after_s} s d'absence\n` +
    `détecteur = ${JSON.stringify(p.detector)}\n` +
    `prédicteur de demandes : modèle commun « ${r.source} »${r.auc ? ` (AUC ${r.auc})` : ""}, ` +
    `${r.n_pos} demandes apprises, α = ${r.alpha}\n` +
    `quiz (dernières séances) = ${JSON.stringify(p.quiz_history)}` +
    (Object.keys(p.settings || {}).length ? `\nréglages de test = ${JSON.stringify(p.settings)}` : "");
  renderDeclared(p);
  if (p.debug) fillDebug(p.settings);
}

function editProfile(changes) { send({ type: "profile_edit", changes }); }
$("p-frequency").onchange = (e) => editProfile({ frequency: +e.target.value });
$("p-detail").onclick = (e) => { const b = e.target.closest("button"); if (b) editProfile({ detail: +b.dataset.v }); };
$("p-level").onclick = (e) => { const b = e.target.closest("button"); if (b) editProfile({ level: b.dataset.v }); };
$("p-kinds").onchange = () => editProfile({
  disabled: [...document.querySelectorAll("#p-kinds input")].filter(i => !i.checked).map(i => i.dataset.k) });
$("p-terms").onclick = (e) => { const b = e.target.closest("button"); if (b) editProfile({ forget_term: b.dataset.t }); };
$("p-reset").onclick = () => { if (confirm("Effacer ce que ReadFlow a appris sur vous (préférences, termes acquis, vitesse) ? Vos points à revoir sont gardés.")) editProfile({ reset: true }); };

// ---------------------------------------------------------------- aides à la demande
document.addEventListener("dblclick", e => {
  const w = e.target.closest?.(".w");
  if (!w || !reading || mode === "controle") return;
  window.getSelection().removeAllRanges();
  send({ type: "manual_help", word_id: w.dataset.w, kind: "definition" });
});

document.addEventListener("keydown", e => {
  if (!ws || e.ctrlKey || e.metaKey || e.altKey || e.target.matches?.("input, select, textarea")) return;
  if (slides && reading) {
    const step = { ArrowRight: 1, PageDown: 1, ArrowLeft: -1, PageUp: -1 }[e.key];
    if (step) { e.preventDefault(); return goPage(page + step); }
  }
  if (e.key.toLowerCase() === "r" && reading) return markHere(selectedSent());
  if (e.key === "Escape") { hideSelBar(); return closeHelp(); }
  if (e.key === " " && reading && mode !== "controle") { e.preventDefault(); return helpHere(); }
  if (DEBUG && e.key.toLowerCase() === "d") { $("debug-panel").hidden = !$("debug-panel").hidden; return; }
  if (DEBUG && e.key.toLowerCase() === "w") return send({ type: "force_difficulty" });
  if (e.key.toLowerCase() === "g") return toggleGaze();
  if (e.key.toLowerCase() === "m" && reading) return toggleModel();
  if (e.key.toLowerCase() === "h" && reading && mode !== "controle") {
    const sid = selectedSent();
    if (sid) send({ type: "manual_help", sent_id: sid, kind: "explication" });
    window.getSelection().removeAllRanges();
  }
});

function selectedSent() {
  const sel = window.getSelection();
  if (!sel.rangeCount || sel.isCollapsed) return null;
  const node = sel.anchorNode.nodeType === 3 ? sel.anchorNode.parentElement : sel.anchorNode;
  return node.closest?.(".sent")?.dataset.s ?? null;
}

// ================================================================ fin de lecture
const TLX = [
  ["mental", "Exigence mentale", "Quelle activité mentale la lecture a-t-elle demandée ?", "Très faible", "Très élevée"],
  ["temporal", "Pression temporelle", "Vous êtes-vous senti(e) pressé(e) ?", "Très faible", "Très élevée"],
  ["performance", "Réussite", "Dans quelle mesure pensez-vous avoir compris le texte ?", "Parfaitement", "Pas du tout"],
  ["effort", "Effort", "Quel effort avez-vous dû fournir pour comprendre ?", "Très faible", "Très élevé"],
  ["frustration", "Frustration", "Vous êtes-vous senti(e) agacé(e), découragé(e), stressé(e) ?", "Très faible", "Très élevée"],
  ["interruption", "Gêne due au système", "Les aides ou indices vous ont-ils dérangé(e) ?", "Pas du tout", "Beaucoup"],
];
// SUS, version française (Gronier & Baudet 2021)
const SUS = [
  "Je pense que j'aimerais utiliser ce système fréquemment.",
  "J'ai trouvé ce système inutilement complexe.",
  "J'ai trouvé ce système facile à utiliser.",
  "Je pense que j'aurais besoin de l'aide d'un technicien pour pouvoir utiliser ce système.",
  "J'ai trouvé que les différentes fonctions de ce système étaient bien intégrées.",
  "J'ai trouvé qu'il y avait trop d'incohérences dans ce système.",
  "J'imagine que la plupart des gens pourraient apprendre à utiliser ce système très rapidement.",
  "J'ai trouvé ce système très lourd à utiliser.",
  "Je me suis senti(e) très confiant(e) en utilisant ce système.",
  "J'ai eu besoin d'apprendre beaucoup de choses avant de pouvoir utiliser ce système.",
];
const answers = { difficult_sentences: [], quiz: [], tlx: {}, sus: [] };

$("finish").onclick = () => {
  if (!reading) return;
  reading = false;
  onGazeLost();
  document.querySelectorAll(".offer").forEach(o => o._close?.("ignore"));
  document.querySelectorAll(".hint-dot").forEach(d => d.remove());
  document.querySelectorAll(".hinted").forEach(s => s.classList.remove("hinted"));
  closeHelp(); closePrompt(); hideSelBar(); $("toast").hidden = true; $("model").hidden = true;
  $("finish").disabled = true;
  if (inCourse) {
    $("app").hidden = true; $("topbar").hidden = true;
    $("finish-flow").hidden = false; $("flow-next").hidden = true;
    $("flow-body").innerHTML = "<h2>Fin de la séance…</h2>";
    return send({ type: "finish", ...answers });
  }
  send({ type: "reading_end" });
  // étiquetage a posteriori : vérité terrain pour mesurer la détection
  document.body.classList.add("labelling");
  $("label-banner").hidden = false;
  window.scrollTo({ top: 0, behavior: "smooth" });
};
$("reader").addEventListener("click", e => {
  if (!document.body.classList.contains("labelling")) return;
  e.target.closest(".sent")?.classList.toggle("labelled");
});
$("label-done").onclick = () => {
  answers.difficult_sentences = [...document.querySelectorAll(".sent.labelled")].map(s => s.dataset.s);
  document.body.classList.remove("labelling");
  $("label-banner").hidden = true;
  $("app").hidden = true; $("topbar").hidden = true;
  startFlow();
};

let steps = [], stepIdx = 0;
function startFlow() {
  steps = [];
  if (doc.quiz.length) steps.push(renderQuiz);
  steps.push(renderTLX);
  if (mode !== "controle") steps.push(renderSUS);
  $("finish-flow").hidden = false;
  stepIdx = 0;
  renderStep();
}
function renderStep() {
  $("steps").innerHTML = steps.map((_, i) => `<span class="${i <= stepIdx ? "on" : ""}"></span>`).join("");
  $("flow-next").textContent = stepIdx === steps.length - 1 ? "Envoyer" : "Suivant";
  $("flow-next").hidden = false;
  steps[stepIdx]();
  window.scrollTo(0, 0);
}
// Une réponse oubliée fait perdre tout le score SUS : on prévient une fois par écran, sans bloquer.
let warned = -1;
const missing = () => [[renderQuiz, answers.quiz], [renderSUS, answers.sus]]
  .filter(([step]) => step === steps[stepIdx]).flatMap(([, given]) => given).filter(v => v === null).length;
$("flow-next").onclick = () => {
  collectStep();
  const n = missing();
  if (n && warned !== stepIdx) {
    warned = stepIdx;
    return toast(`Il reste ${n} question${n > 1 ? "s" : ""} sans réponse. Vous pouvez les compléter, ou cliquer encore pour continuer.`, 7000);
  }
  $("toast").hidden = true;
  if (stepIdx < steps.length - 1) { stepIdx++; renderStep(); return; }
  $("flow-next").hidden = true;
  $("flow-body").innerHTML = `<h2>Envoi…</h2>`;
  send({ type: "finish", ...answers });
};

function renderQuiz() {
  $("flow-body").innerHTML = `<h2>Compréhension</h2>
    <p class="lead">Répondez sans revenir au texte. Ce n'est pas une évaluation de vous, mais du système.</p>` +
    doc.quiz.map((q, i) => `<div class="q"><div class="q-title">${i + 1}. ${esc(q.q)}</div>` +
      q.choices.map((c, j) => `<label><input type="radio" name="q${i}" value="${j}"><span>${esc(c)}</span></label>`).join("") +
      `</div>`).join("");
}
function renderTLX() {
  $("flow-body").innerHTML = `<h2>Charge de travail</h2>
    <p class="lead">Placez chaque curseur selon votre ressenti pendant la lecture (NASA-TLX).</p>` +
    TLX.filter(t => mode !== "controle" || t[0] !== "interruption").map(([k, title, desc, lo, hi]) =>
      `<div class="tlx"><div class="t-head"><span>${title}</span></div><div class="t-desc">${desc}</div>
       <input type="range" min="0" max="100" step="5" value="50" data-tlx="${k}">
       <div class="range-ends"><span>${lo}</span><span>${hi}</span></div></div>`).join("");
}
function renderSUS() {
  $("flow-body").innerHTML = `<h2>Votre avis sur ReadFlow</h2>
    <p class="lead">1 = pas du tout d'accord, 5 = tout à fait d'accord.</p>
    <div class="likert head"><span></span><span>1</span><span>2</span><span>3</span><span>4</span><span>5</span></div>` +
    SUS.map((s, i) => `<div class="likert"><span>${esc(s)}</span>` +
      [1, 2, 3, 4, 5].map(v => `<input type="radio" name="sus${i}" value="${v}" aria-label="${v}">`).join("") +
      `</div>`).join("");
}
function collectStep() {
  const step = steps[stepIdx];
  if (step === renderQuiz)
    answers.quiz = doc.quiz.map((_, i) => { const r = document.querySelector(`input[name="q${i}"]:checked`); return r ? +r.value : null; });
  if (step === renderTLX)
    document.querySelectorAll("[data-tlx]").forEach(s => answers.tlx[s.dataset.tlx] = +s.value);
  if (step === renderSUS)
    answers.sus = SUS.map((_, i) => { const r = document.querySelector(`input[name="sus${i}"]:checked`); return r ? +r.value : null; });
}

// Fin d'une séance de cours : pas de questionnaire, seulement les points à garder pour la suivante.
const SOURCES = { marque: "marqué", demande: "aide demandée", aide: "aide proposée", survol: "lu vite" };
function showEndOfCourse(m) {
  const mins = Math.max(1, Math.round(m.duration_s / 60)), n = m.accepted + m.manual;
  const facts = [`${mins} min`, `${n} aide${n > 1 ? "s" : ""} reçue${n > 1 ? "s" : ""}`].join(" · ");
  $("steps").innerHTML = "";
  $("flow-body").innerHTML = m.points.length
    ? `<h2>À revoir la prochaine fois ?</h2>
       <p class="lead">Votre prochaine séance commencera par une à trois questions sur ces points. Décochez ce qui est déjà clair.</p>
       <div class="keep">${m.points.map(p => `<label><input type="checkbox" value="${esc(p.key)}" ${p.checked ? "checked" : ""}>
         <span><b>${esc(p.label)}</b><small>${esc([p.page ? `diapo ${p.page}` : p.title, SOURCES[p.source]].filter(Boolean).join(" · "))}</small></span></label>`).join("")}</div>
       <p class="muted small">Séance : ${facts}.</p>`
    : `<h2>Séance terminée</h2>
       <p class="lead">Vous n'avez rien marqué et demandé aucune aide : rien à revoir la prochaine fois.</p>
       <p class="muted small">Séance : ${facts}.</p>`;
  const next = $("flow-next");
  next.hidden = false;
  next.textContent = "Terminer";
  next.onclick = () => {
    next.disabled = true;
    send({ type: "save_points", keep: [...document.querySelectorAll(".keep input:checked")].map(i => i.value) });
    setTimeout(backToCourse, 3000);          // si la réponse du serveur ne vient pas
  };
}

const stat = (v, l) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`;
function showSummary(m) {
  $("steps").innerHTML = "";
  const mins = Math.floor(m.duration_s / 60), secs = m.duration_s % 60;
  let html = `<h2>Merci !</h2><p class="lead">Lecture terminée. Les données sont enregistrées dans <code>logs/</code>.</p>
    <div class="summary-grid">
      ${stat(m.quiz_score === null ? "–" : `${m.quiz_correct}/${m.quiz_total}`, "Quiz")}
      ${stat(`${mins}:${String(secs).padStart(2, "0")}`, "Durée")}
      ${stat(mode === "controle" ? "–" : m.accepted + m.manual, "Aides reçues")}
    </div>`;
  if (mode === "adaptatif" && m.labelled)
    html += `<p class="muted small">Le système a proposé une aide sur ${m.hits} des ${m.labelled} phrases que vous avez marquées comme difficiles.</p>`;
  if (doc.quiz.length) {
    html += `<h3>Correction</h3>` + doc.quiz.map((q, i) => `<div class="q correct"><div class="q-title">${i + 1}. ${esc(q.q)}</div>` +
      q.choices.map((c, j) => {
        const cls = j === m.corrections[i] ? "right" : (answers.quiz[i] === j ? "wrong" : "");
        return `<label class="${cls}"><input type="radio" disabled ${answers.quiz[i] === j ? "checked" : ""}><span>${esc(c)}${j === m.corrections[i] ? " ✓" : ""}</span></label>`;
      }).join("") + `</div>`).join("");
  }
  html += `<p><button class="btn" id="flow-back">Retour aux textes</button></p>`;
  $("flow-body").innerHTML = html;
  $("flow-back").onclick = backToCourse;
  ws?.close();
}


// ================================================================ aide ici (bouton, Espace)
function helpHere() {
  if (!reading || mode === "controle") return;
  send({ type: "manual_help", here: true });
}
$("help-here").onclick = helpHere;

// ================================================================ barre d'actions sur une sélection
let selInfo = null;
function hideSelBar() { $("sel-bar").hidden = true; selInfo = null; }
document.addEventListener("mouseup", (e) => {
  if (!reading || (mode === "controle" && !inCourse) || e.target.closest?.("#sel-bar")) return;
  setTimeout(() => {
    const sel = window.getSelection();
    const text = sel.toString().replace(/\s+/g, " ").trim();
    if (!text || !sel.rangeCount) return hideSelBar();
    const range = sel.getRangeAt(0);
    const node = range.startContainer.nodeType === 3 ? range.startContainer.parentElement : range.startContainer;
    const sent = node.closest?.(".sent");
    if (!sent || !$("reader").contains(sent)) return hideSelBar();
    const word = node.closest?.(".w");
    const single = !/\s/.test(text);
    selInfo = { text: text.slice(0, 600), sent_id: sent.dataset.s, word_id: single && word ? word.dataset.w : null };
    const r = range.getBoundingClientRect();
    const bar = $("sel-bar");
    bar.querySelector('[data-act="definition"]').hidden = !selInfo.word_id || mode === "controle";
    bar.style.left = (r.left + r.width / 2 + scrollX) + "px";
    bar.style.top = (r.top + scrollY - 8) + "px";
    bar.hidden = false;
  }, 0);
});
$("sel-bar").onclick = (e) => {
  const b = e.target.closest("button");
  if (!b || !selInfo) return;
  const act = b.dataset.act, info = selInfo;
  window.getSelection().removeAllRanges();
  hideSelBar();
  if (act === "mark") return markHere(info.sent_id);
  if (act === "ask") return openAssistant(info);
  if (act === "definition") return send({ type: "manual_help", word_id: info.word_id, kind: "definition" });
  send({ type: "manual_help", sent_id: info.sent_id, kind: act });
};

// ================================================================ assistant
let chatSelection = null, pendingQ = 0;
function openAssistant(sel) {
  showTab("assistant");
  if (sel) {
    chatSelection = sel;
    $("chat-selection-text").textContent = `« ${sel.text} »`;
    $("chat-selection").hidden = false;
  }
  $("chat-input").focus();
}
$("chat-selection-clear").onclick = () => { chatSelection = null; $("chat-selection").hidden = true; };

function addMsg(cls, text, about) {
  $("chat-empty").hidden = true;
  const d = document.createElement("div");
  d.className = `msg ${cls}`;
  if (about) { const a = document.createElement("span"); a.className = "about"; a.textContent = about; d.appendChild(a); }
  d.appendChild(document.createTextNode(text));
  $("chat-log").appendChild(d);
  $("chat-log").scrollTop = $("chat-log").scrollHeight;
  return d;
}
function ask(question) {
  question = question.trim();
  if (!question || !ws) return;
  const about = chatSelection ? `à propos de « ${chatSelection.text.slice(0, 60)}… »`
              : currentSent ? `à propos de : « ${sents.get(currentSent).text.slice(0, 60)}… »` : null;
  addMsg("user", question, about);
  addMsg("bot loading", "Réflexion…").dataset.pending = "1";
  pendingQ++;
  send({ type: "ask", question, sent_id: chatSelection?.sent_id ?? currentSent, selection: chatSelection?.text ?? "" });
  chatSelection = null; $("chat-selection").hidden = true;
}
function showAnswer(m) {
  const wait = $("chat-log").querySelector('.msg[data-pending="1"]');
  if (wait) wait.remove();
  pendingQ = Math.max(0, pendingQ - 1);
  addMsg(m.error ? "bot error" : "bot", m.answer);
  if (!document.querySelector('[data-tab="assistant"]').classList.contains("active")) toast("L'assistant a répondu.");
}
$("chat-form").onsubmit = (e) => { e.preventDefault(); ask($("chat-input").value); $("chat-input").value = ""; };
$("chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("chat-form").requestSubmit(); }
});
$("chat-suggest").onclick = (e) => { const b = e.target.closest("button"); if (b) ask(b.textContent); };

// ================================================================ accueil facultatif
const KIND_NAMES = { definition: "Définitions", reformulation: "Reformulations", explication: "Explications",
                     exemple: "Exemples", rappel: "Rappels du lien", resume: "Résumés", mots_cles: "Mots-clés" };
// Paires statiques (aucun appel au LLM) : deux façons d'aider sur le même passage.
const AB_PAIRS = [
  { ctx: "« Le taux d'apprentissage est un hyperparamètre. »",
    a: ["definition", "Un hyperparamètre est un réglage choisi avant l'entraînement, qui n'est pas appris par le modèle."],
    b: ["exemple", "Par exemple, on fixe le taux d'apprentissage à 0,01 avant d'entraîner : le modèle ne le modifie jamais lui-même."] },
  { ctx: "« La normalisation stabilise l'apprentissage sans modifier l'ordre relatif des positions. »",
    a: ["reformulation", "Diviser les scores rend l'entraînement plus stable, mais le classement des positions reste le même."],
    b: ["explication", "Sans cette division, les scores deviennent très grands et la softmax ne laisse presque plus passer de gradient ; on la fait donc pour que le modèle continue d'apprendre."] },
  { ctx: "Un paragraphe entier vous a posé problème.",
    a: ["resume", "En bref : on ajuste les paramètres petit à petit dans la direction qui fait baisser l'erreur."],
    b: ["mots_cles", "gradient, taux d'apprentissage, minimum — le gradient indique la direction, le taux fixe la taille du pas vers le minimum."] },
];
const ob = { like: new Set(), avoid: new Set(), frequency: "normal", detail: 1, ab: [] };

function showOnboarding() {
  const chips = (id, set, other) => {
    $(id).innerHTML = Object.entries(KIND_NAMES).map(([k, n]) => `<button data-k="${k}">${n}</button>`).join("");
    $(id).onclick = (e) => {
      const b = e.target.closest("button"); if (!b) return;
      const k = b.dataset.k;
      if (set.has(k)) set.delete(k); else { set.add(k); other.delete(k); }
      document.querySelectorAll("#ob-like button, #ob-avoid button").forEach(x =>
        x.classList.toggle("on", (x.parentElement.id === "ob-like" ? ob.like : ob.avoid).has(x.dataset.k)));
    };
  };
  chips("ob-like", ob.like, ob.avoid);
  chips("ob-avoid", ob.avoid, ob.like);
  const seg = (id, key, num) => $(id).onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    ob[key] = num ? +b.dataset.v : b.dataset.v;
    $(id).querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
  };
  seg("ob-frequency", "frequency", false);
  seg("ob-detail", "detail", true);
  $("ob-ab").innerHTML = AB_PAIRS.map((p, i) => `<div class="ab-pair"><div class="ab-ctx">${esc(p.ctx)}</div>
    <div class="ab-options">${[p.a, p.b].map(([k, t]) =>
      `<button data-pair="${i}" data-k="${k}"><b>${KIND_NAMES[k]}</b>${esc(t)}</button>`).join("")}</div></div>`).join("");
  $("ob-ab").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    ob.ab[+b.dataset.pair] = b.dataset.k;
    $("ob-ab").querySelectorAll(`[data-pair="${b.dataset.pair}"]`).forEach(x => x.classList.toggle("on", x === b));
  };
}
const collectPrefs = () => ({ kinds: [...ob.like], avoid: [...ob.avoid], frequency: ob.frequency,
                              detail: ob.detail, ab: ob.ab.filter(Boolean) });
$("ob-reset").onclick = () => {
  Object.assign(ob, { like: new Set(), avoid: new Set(), frequency: "normal", detail: 1, ab: [] });
  showOnboarding();
  $("ob-frequency").querySelectorAll("button").forEach(x => x.classList.toggle("on", x.dataset.v === "normal"));
  $("ob-detail").querySelectorAll("button").forEach(x => x.classList.toggle("on", x.dataset.v === "1"));
};

// profil ouvert : préférences déclarées vs comportement observé
function renderDeclared(p) {
  if (!p.declared) { $("p-declared-wrap").hidden = true; return; }
  $("p-declared-wrap").hidden = false;
  const liked = p.declared.kinds.concat(p.declared.ab || []);
  const obs = Object.entries(p.observed).filter(([, v]) => v.n >= 2).sort((a, b) => b[1].rate - a[1].rate);
  let html = `<p>Vous aviez dit préférer : <b>${[...new Set(liked)].map(k => p.labels[k]).join(", ") || "rien de particulier"}</b>.</p>`;
  if (obs.length) {
    html += `<p>En pratique, vous acceptez ou demandez surtout : <b>${obs.slice(0, 2).map(([k, v]) =>
      `${p.labels[k]} (${Math.round(v.rate * 100)} %)`).join(", ")}</b>.</p>`;
    const top = obs[0][0];
    if (liked.length && !liked.includes(top))
      html += `<p class="muted">Votre comportement diffère de ce que vous aviez déclaré : ReadFlow s'adapte à ce que vous faites.</p>`;
  } else html += `<p class="muted">Pas encore assez d'aides pour comparer.</p>`;
  $("p-declared").innerHTML = html;
}

// ================================================================ panneau caché de réglages
function fillDebug(st) {
  if (!DEBUG) return;
  const cur = { cooldown: profile?.cooldown_s, cost: profile?.interrupt_cost, warmup: 20, pending: 5, ...st };
  document.querySelectorAll("#debug-panel [data-set]").forEach(i => {
    if (document.activeElement !== i && cur[i.dataset.set] !== undefined) i.value = cur[i.dataset.set];
  });
  $("dp-info").textContent = Object.keys(st || {}).length ? `actifs : ${JSON.stringify(st)}` : "valeurs du profil";
}
$("dp-apply").onclick = () => {
  const st = {};
  document.querySelectorAll("#debug-panel [data-set]").forEach(i => { if (i.value !== "") st[i.dataset.set] = +i.value; });
  send({ type: "settings", settings: st });
  toast("Réglages appliqués.");
};
$("dp-wizard").onclick = () => send({ type: "force_difficulty" });
