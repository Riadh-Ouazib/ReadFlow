// ReadFlow - côté navigateur
//  1. affiche le document (chaque mot = <span class="w" data-w="w12">)
//  2. reçoit des points de regard (Tobii via le serveur, ou souris en simulation)
//  3. (option) vérifie la calibration sur 5 points et corrige le décalage moyen
//  4. lisse le signal, détecte les fixations (I-DT)
//  5. attribue chaque fixation à une LIGNE (avec un score de confiance), puis à un mot
//  6. classe le mouvement (avance, régression, retour à la ligne...) et l'envoie au serveur
//  7. affiche l'indice, l'offre et le contenu des aides ; historique ; profil ouvert
//  8. fin de lecture : étiquetage des phrases difficiles, quiz, NASA-TLX, SUS

// ---------------------------------------------------------------- réglages
const FIX_DISPERSION_PX = 50;   // dispersion max d'une fixation (x + y)
const FIX_MIN_MS = 100;         // durée min d'une fixation
const FIX_SPLIT_MS = 1200;      // une fixation très longue est envoyée par morceaux
const MAX_FIX_MS = 2500;        // au-delà, regard (ou souris) immobile : ce n'est plus de la lecture
const SMOOTH_N = 4;             // moyenne glissante sur 4 échantillons (réduit le bruit)
const OFFER_TIMEOUT_MS = 12000; // une offre non touchée est considérée "ignorée"
const LINE_CONF_MIN = 0.7;      // en dessous : on ne sait pas quelle ligne est lue -> fixation ignorée
const H_MARGIN_PX = 40;         // tolérance horizontale autour d'une ligne
const CALIB_POINTS = [[.1, .12], [.9, .12], [.5, .5], [.1, .88], [.9, .88]];
const CALIB_SETTLE_MS = 800, CALIB_COLLECT_MS = 900;

let ws, mode, gazeSource, doc, currentHelpId = null, reading = false;
// Paramètres cachés (tests / démo) : ?demo=1  ?debug=1  ?cooldown=8&warmup=5&pending=2&cost=0.3
const URLP = new URLSearchParams(location.search);
const DEBUG = URLP.get("debug") === "1";
const SETTINGS = {};
for (const k of ["demo", "cooldown", "warmup", "pending", "cost", "min_baseline"])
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

// ---------------------------------------------------------------- écran de départ
fetch("/api/documents").then(r => r.json()).then(docs => {
  $("doc").innerHTML = docs.map(d =>
    `<option value="${d.id}">${esc(d.title)} · ${d.words} mots${d.quiz ? "" : " · sans quiz"}</option>`).join("");
});
fetch("/api/config").then(r => r.json()).then(cfg => {
  if (!cfg.tobii) $("gaze").querySelector('[value="tobii"]').textContent = "Tobii (non activé sur le serveur)";
  $("llm-info").textContent = cfg.llm === "mock"
    ? "Aides : mode hors ligne (réponses factices). Ajoutez une clé API dans .env."
    : `Aides générées par ${cfg.llm} · ${cfg.model}`;
});
$("gaze").onchange = () => { $("calib-check").checked = $("gaze").value !== "mouse"; };
const selectedMode = () => document.querySelector('input[name="mode"]:checked').value;

// Préférences facultatives : elles s'ouvrent à côté du formulaire (même page), on peut
// encore changer la condition, le document, etc. Elles ne sont envoyées que si le panneau est ouvert.
let prefsOpen = false, prefsBuilt = false;
$("personalize").onclick = () => {
  prefsOpen = !prefsOpen;
  if (prefsOpen && !prefsBuilt) { showOnboarding(); prefsBuilt = true; }
  $("onboarding").hidden = !prefsOpen;
  $("setup-card").classList.toggle("with-prefs", prefsOpen);
  $("personalize").setAttribute("aria-expanded", prefsOpen);
  $("personalize").textContent = prefsOpen ? "Ne pas indiquer de préférences (réglages par défaut)"
                                           : "Indiquer mes préférences (facultatif, 1 min)";
  $("start").textContent = prefsOpen ? "Commencer avec ces préférences" : "Commencer la lecture";
};
$("start").onclick = () => begin(prefsOpen ? collectPrefs() : null);

async function begin(prefs) {
  mode = selectedMode();
  gazeSource = $("gaze").value;
  $("start").disabled = true;
  doc = await (await fetch(`/api/documents/${$("doc").value}`)).json();
  renderDocument(doc);
  $("setup").hidden = true;
  $("onboarding").hidden = true;
  $("app").hidden = false;
  $("topbar").hidden = false;
  $("doc-title").textContent = doc.title;
  $("mode-badge").textContent = mode;
  $("mode-badge").className = `badge ${mode}`;
  if (mode === "controle") {
    document.querySelector('[data-tab="profile"]').hidden = true;
    document.querySelector('[data-tab="history"]').hidden = true;
    document.querySelector('[data-tab="assistant"]').hidden = true;
    $("help-here").hidden = true;
    $("help-empty").innerHTML = "<p>Lecture sans aide. Lisez le texte à votre rythme, puis cliquez sur « Terminer la lecture ».</p>";
  } else if (mode === "manuel") {
    $("help-empty").querySelector("p").textContent =
      "Aucune aide ne vous sera proposée automatiquement : demandez-la quand vous en avez besoin.";
  }
  buildLayout();
  document.fonts?.ready.then(buildLayout);

  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws`);
  ws.onmessage = (e) => onServerMessage(JSON.parse(e.data));
  ws.onclose = () => { if (reading) toast("Connexion au serveur perdue.", 6000); };
  await new Promise(r => ws.onopen = r);
  send({ type: "start", user: $("user").value, doc: doc.id, mode, gaze: gazeSource, level: $("level").value,
         settings: SETTINGS, debug: DEBUG });
  if (prefs) send({ type: "onboarding", prefs: { ...prefs, level: $("level").value } });
  if (Object.keys(SETTINGS).length) toast(`Réglages de test actifs : ${JSON.stringify(SETTINGS)}`, 4000);

  if (gazeSource === "mouse") startMouseGaze(false);
  else if (gazeSource === "mouse_noisy") startMouseGaze(true);
  else if (gazeSource === "relay") startRelayGaze();
  // "tobii" : les points arrivent du serveur (messages "gaze")

  if ($("calib-check").checked) await runCalibration();
  reading = true;
}

function send(msg) { if (ws?.readyState === 1) ws.send(JSON.stringify(msg)); }

function renderDocument(d) {
  const parts = [`<h1>${esc(d.title)}</h1>`];
  for (const b of d.blocks) {
    if (b.type === "heading") { parts.push(`<h${Math.min(4, b.level)}>${esc(b.text)}</h${Math.min(4, b.level)}>`); continue; }
    const sents = b.sentences.map(s =>
      `<span class="sent" data-s="${s.id}" data-p="${b.id}">` +
      s.words.map(w => `<span class="w" data-w="${w.id}">${esc(w.text)}</span>`).join(" ") +
      `</span>`).join(" ");
    parts.push(`<p data-p="${b.id}">${sents}</p>`);
  }
  $("reader").innerHTML = parts.join("\n");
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
    if (!inside) return;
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
  const ratio = resid / linePitch;   // erreur exprimée en interlignes
  const verdict = ratio <= 0.5 ? "bonne" : ratio <= 1 ? "moyenne (risque de confusion entre lignes)"
                                         : "mauvaise : recalibrez avec Tobii Eye Tracker Manager";
  return { valid: true, n_points: pts.length, error_px: Math.round(err), residual_px: Math.round(resid),
           offset: { x: Math.round(ox), y: Math.round(oy) }, line_pitch_px: Math.round(linePitch),
           text: `Erreur moyenne : <b>${Math.round(err)} px</b> ; après correction du décalage
                  (${Math.round(ox)}, ${Math.round(oy)}) : <b>${Math.round(resid)} px</b>,
                  soit ${ratio.toFixed(2)} interligne. Calibration <b>${verdict}</b>.` };
}

// ---------------------------------------------------------------- modèle des lignes du texte
// Chaque ligne affichée = liste de mots avec leurs boîtes (coordonnées de la page).
let lines = [], linePitch = 43;
const wordPos = new Map();   // id du mot -> { line, pos, n }

function buildLayout() {
  lines = []; wordPos.clear();
  for (const el of document.querySelectorAll("#reader .w")) {
    const r = el.getBoundingClientRect();
    if (!r.height) continue;
    const b = { el, id: el.dataset.w, idx: +el.dataset.w.slice(1),
                left: r.left + scrollX, right: r.right + scrollX, cy: (r.top + r.bottom) / 2 + scrollY };
    let line = lines[lines.length - 1];
    if (!line || Math.abs(b.cy - line.cy) > r.height / 2) {
      line = { words: [], cy: b.cy, left: b.left, right: b.right };
      lines.push(line);
    }
    line.words.push(b);
    line.left = Math.min(line.left, b.left);
    line.right = Math.max(line.right, b.right);
  }
  lines.forEach((l, i) => l.words.forEach((w, j) => wordPos.set(w.id, { line: i, pos: j, n: l.words.length })));
  const gaps = lines.slice(1).map((l, i) => l.cy - lines[i].cy).filter(g => g > 0).sort((a, b) => a - b);
  if (gaps.length) linePitch = gaps[Math.floor(gaps.length / 2)];
}
let resizeTimer;
window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(buildLayout, 200); });

// Attribution de ligne : P(ligne | y) ∝ vraisemblance(y | ligne) × a priori(ligne).
// L'a priori vient de la lecture : on reste en général sur la même ligne, ou on passe
// à la suivante (surtout si on était en fin de ligne).
let lastFix = null;   // dernière fixation attribuée { line, pos, n, idx, move }

function linePrior(i) {
  if (!lastFix) return 1;
  const L = lastFix.line, nearEnd = lastFix.pos >= lastFix.n - 3;
  if (i === L) return nearEnd ? 0.35 : 0.6;
  if (i === L + 1) return nearEnd ? 0.5 : 0.2;
  if (i === L - 1) return 0.1;
  return 0.03;
}

function assignFixation(vx, vy) {
  const x = vx + scrollX, y = vy + scrollY;
  if (!lines.length) return null;
  const sigma = 0.45 * linePitch;
  const post = lines.map((l, i) => Math.exp(-((y - l.cy) ** 2) / (2 * sigma * sigma)) * linePrior(i));
  const Z = post.reduce((a, b) => a + b, 0);
  let best = 0;
  post.forEach((p, i) => { if (p > post[best]) best = i; });
  const line = lines[best];
  if (Z === 0 || Math.abs(y - line.cy) > linePitch) return null;   // loin de toute ligne (marge, titre)
  const conf = post[best] / Z;
  let word = null, dmin = Infinity;
  for (const w of line.words) {
    const d = x < w.left ? w.left - x : x > w.right ? x - w.right : 0;
    if (d < dmin) { dmin = d; word = w; }
  }
  if (dmin > H_MARGIN_PX) return null;
  return { word, line: best, conf };
}

// Type de mouvement depuis la fixation précédente.
//  - "sweep"      : retour à la ligne (fin de ligne -> début de la suivante) : PAS une régression
//  - "corrective" : petit recul juste après un retour à la ligne (on a visé trop à droite)
//  - "regression" : vrai retour en arrière ; "forward" / "refix" : avance / même mot
function classifyMove(line, pos, idx) {
  if (!lastFix) return "first";
  if (line === lastFix.line + 1 && lastFix.pos >= lastFix.n - 3 && pos <= 3) return "sweep";
  if (line > lastFix.line) return "forward";
  if (line < lastFix.line) return "regression";
  const back = lastFix.idx - idx;
  if (back === 0) return "refix";
  if (back < 0) return "forward";
  if (lastFix.move === "sweep" && back <= 3) return "corrective";
  return "regression";
}

// ---------------------------------------------------------------- lissage + fixations (I-DT)
let win = [];      // échantillons de la fixation en cours
let recent = [];   // derniers échantillons bruts (lissage)
let contNext = false, runMs = 0;   // fixation envoyée par morceaux : suite ? durée cumulée
let maxIdx = -1;

function onGazeSample(x, y, t) {
  x -= gazeOffset.x; y -= gazeOffset.y;
  if (calibSamples) { calibSamples.push({ x, y }); return; }
  if (!reading) return;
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

function onGazeLost() { flushFixation(); win = []; recent = []; lastFix = null; contNext = false; runMs = 0; }

function flushFixation() {
  if (win.length < 2) return;
  const dur = win[win.length - 1].t - win[0].t;
  if (dur < FIX_MIN_MS) return;
  runMs += dur;
  if (contNext && runMs > MAX_FIX_MS) return;   // pointeur posé et oublié : on ignore
  const cx = win.reduce((a, s) => a + s.x, 0) / win.length;
  const cy = win.reduce((a, s) => a + s.y, 0) / win.length;
  const a = assignFixation(cx, cy);
  document.querySelector(".w.current")?.classList.remove("current");
  document.querySelector(".w.uncertain")?.classList.remove("uncertain");
  const base = { type: "fixation", dur: Math.round(dur), x: Math.round(cx), y: Math.round(cy), cont: contNext };
  if (!a) return send({ ...base, word_id: null });
  if (a.conf < LINE_CONF_MIN) {
    a.word.el.classList.add("uncertain");
    return send({ ...base, word_id: null, line: a.line, conf: +a.conf.toFixed(2) });
  }
  const pos = wordPos.get(a.word.id);
  const move = classifyMove(a.line, pos.pos, a.word.idx);
  lastFix = { ...pos, idx: a.word.idx, move };
  a.word.el.classList.add("current");
  const sentEl = a.word.el.closest(".sent");
  if (sentEl && sentEl.dataset.s !== currentSent) {
    currentSent = sentEl.dataset.s;
    $("chat-focus-text").textContent = sentEl.textContent;
  }
  if (a.word.idx > maxIdx) {
    maxIdx = a.word.idx;
    $("progress-bar").style.width = `${Math.min(100, 100 * (maxIdx + 1) / doc.n_words)}%`;
  }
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
    case "profile": return renderProfile(m);
    case "summary": return showSummary(m);
    case "answer": return showAnswer(m);
    case "notice": return toast(m.text, 3500);
    case "settings": return fillDebug(m.settings);
  }
}

// ---------------------------------------------------------------- étape 1 : indice discret
function marginTop(el) {
  return el.getBoundingClientRect().top - $("reader").getBoundingClientRect().top;
}
function showHint(sid) {
  const sent = document.querySelector(`[data-s="${sid}"]`);
  if (!sent || !reading) return;
  sent.classList.add("hinted");
  const d = document.createElement("button");
  d.className = "hint-dot"; d.dataset.hint = sid;
  d.title = "Ce passage semble difficile : cliquer pour obtenir une aide";
  d.style.top = marginTop(sent) + "px";
  d.onclick = () => { send({ type: "hint_click", sent_id: sid }); clearHint(sid); };
  $("reader").appendChild(d);
}
function clearHint(sid) {
  document.querySelector(`[data-s="${sid}"]`)?.classList.remove("hinted");
  document.querySelector(`.hint-dot[data-hint="${sid}"]`)?.remove();
}

// ---------------------------------------------------------------- étape 2 : offre dans la marge
const BULB = `<svg viewBox="0 0 24 24"><path d="M9 18h6M10 21h4M12 3a6 6 0 0 0-3.5 10.9c.6.4 1 1.1 1 1.8V16h5v-.3c0-.7.4-1.4 1-1.8A6 6 0 0 0 12 3z"/></svg>`;

function showOffer(m) {
  const sent = document.querySelector(`[data-s="${m.target.sent_id}"]`);
  if (!sent || !reading) return send({ type: "help_response", help_id: m.help_id, action: "ignore" });
  sent.classList.add("offered");
  const what = m.term ? `« ${m.term} »` : m.target.level === "paragraph" ? "ce paragraphe" : "cette phrase";
  const el = document.createElement("div");
  el.className = "offer";
  el.style.top = marginTop(sent) + "px";
  el.innerHTML = `<div class="o-head">${BULB}<span>${esc(m.label)} ?</span></div>
    <div class="o-sub" title="${esc(what)}">pour ${esc(what)}</div>
    <div class="o-actions"><button class="yes" data-a="accept">Voir</button>
    <button data-a="reject">Non</button></div>
    <div class="o-timer" style="animation-duration:${OFFER_TIMEOUT_MS}ms"></div>`;
  $("reader").appendChild(el);

  const close = (action) => {
    if (el.dataset.done) return;
    el.dataset.done = "1";
    clearTimeout(timer);
    send({ type: "help_response", help_id: m.help_id, action });
    sent.classList.remove("offered");
    el.classList.add("leaving");
    setTimeout(() => el.remove(), 400);
  };
  el.querySelectorAll("button").forEach(b => b.onclick = () => close(b.dataset.a));
  const timer = setTimeout(() => close("ignore"), OFFER_TIMEOUT_MS);
  el._close = close;
}

// ---------------------------------------------------------------- étape 3 : contenu de l'aide
function targetElement(t) {
  return t.level === "paragraph" ? document.querySelector(`p[data-p="${t.para_id}"]`)
                                 : document.querySelector(`[data-s="${t.sent_id}"]`);
}

function showHelp(m, content) {
  currentHelpId = m.help_id;
  showTab("help");
  $("help-empty").hidden = true;
  $("help-card").hidden = false;
  $("help-kind").textContent = m.label;
  const t = m.target, targetEl = targetElement(t);
  const wordEl = t.word_id && document.querySelector(`[data-w="${t.word_id}"]`);
  $("help-target").textContent = wordEl ? `« ${wordEl.textContent.replace(/[.,;:!?]+$/, "")} » — ${targetEl.textContent.slice(0, 160)}…`
                                        : targetEl.textContent.slice(0, 260);
  document.querySelectorAll(".focus, .helped").forEach(e => e.classList.remove("focus", "helped"));
  wordEl?.classList.add("focus");
  (targetEl.classList.contains("sent") ? [targetEl] : targetEl.querySelectorAll(".sent"))
    .forEach(s => s.classList.add("helped"));

  const box = $("help-content");
  if (content === null) { box.textContent = "…"; box.classList.add("loading"); }
  else {
    box.classList.remove("loading");
    box.textContent = content;
    if (m.kind === "mots_cles") highlightKeywords(targetEl, content.split("\n")[0]);
    addHistory(m, content);
  }
  $("help-feedback").querySelectorAll("button").forEach(b => b.classList.remove("done"));
}

function highlightKeywords(scope, line) {
  const norm = s => s.toLowerCase().replace(/[.,;:!?()«»"'’]/g, "");
  const keys = line.split(",").map(k => norm(k.trim())).filter(Boolean);
  const words = [...scope.querySelectorAll(".w")];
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
  currentHelpId = null;
}
$("help-close").onclick = closeHelp;

// ---------------------------------------------------------------- historique
function addHistory(m, content) {
  if (helps.has(m.help_id)) return;
  helps.set(m.help_id, { ...m, content });
  $("history-empty").hidden = true;
  $("history-count").textContent = helps.size;
  const t = m.target, el = targetElement(t);
  const li = document.createElement("li");
  const time = new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });
  li.innerHTML = `<div class="h-top"><span class="chip">${esc(m.label)}</span><span class="muted small">${time}</span></div>
    <div class="h-text">${esc(m.term ? "« " + m.term + " »" : el.textContent.slice(0, 140))}</div>`;
  li.onclick = () => { showHelp(helps.get(m.help_id), content); el.scrollIntoView({ behavior: "smooth", block: "center" }); };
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
  $("p-kinds").innerHTML = Object.entries(p.prefs).map(([k, v]) => {
    const off = p.disabled.includes(k);
    return `<li class="${off ? "off" : ""}"><input type="checkbox" data-k="${k}" ${off ? "" : "checked"}
      title="Activer / désactiver"><span>${esc(p.labels[k])}</span>
      <div class="bar"><i style="width:${Math.round(v * 100)}%"></i></div><span class="muted">${Math.round(v * 100)}%</span></li>`;
  }).join("");
  $("p-terms").innerHTML = p.known_terms.length
    ? p.known_terms.map(t => `<span class="term">${esc(t)}<button data-t="${esc(t)}" title="Oublier ce terme">×</button></span>`).join("")
    : `<span class="muted small">Aucun pour l'instant.</span>`;
  const c = p.counts;
  $("p-stats").innerHTML = [["Proposées", c.offers], ["Acceptées", c.accepted], ["Demandées", c.manual],
    ["Refusées", c.rejected], ["Efficaces", c.resolved], ["Séances", p.sessions]]
    .map(([l, v]) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`).join("");
  const r = p.requests;
  $("p-tech").textContent =
    `coût d'interruption C = ${p.interrupt_cost}\nrègle : P × B(type) ≥ C, avec P = (1−α)·P(difficulté) + α·P(demande)\n` +
    `délai min. entre aides = ${p.cooldown_s} s\ndétecteur = ${JSON.stringify(p.detector)}\n` +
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
$("p-reset").onclick = () => { if (confirm("Effacer tout ce que ReadFlow a appris sur vous ?")) editProfile({ reset: true }); };

// ---------------------------------------------------------------- aides à la demande
document.addEventListener("dblclick", e => {
  const w = e.target.closest?.(".w");
  if (!w || !reading || mode === "controle") return;
  window.getSelection().removeAllRanges();
  send({ type: "manual_help", word_id: w.dataset.w, kind: "definition" });
});

document.addEventListener("keydown", e => {
  if (!ws || e.target.matches?.("input, select, textarea")) return;
  if (e.key === "Escape") { hideSelBar(); return closeHelp(); }
  if (e.key === " " && reading && mode !== "controle") { e.preventDefault(); return helpHere(); }
  if (DEBUG && e.key.toLowerCase() === "d") { $("debug-panel").hidden = !$("debug-panel").hidden; return; }
  if (DEBUG && e.key.toLowerCase() === "w") return send({ type: "force_difficulty" });
  if (e.key.toLowerCase() === "g") return toggleGaze();
  if (e.key.toLowerCase() === "h" && reading && mode !== "controle") {
    const sel = window.getSelection();
    if (!sel.rangeCount || sel.isCollapsed) return;
    const node = sel.anchorNode.nodeType === 3 ? sel.anchorNode.parentElement : sel.anchorNode;
    const sent = node.closest?.(".sent");
    if (sent) send({ type: "manual_help", sent_id: sent.dataset.s, kind: "explication" });
    sel.removeAllRanges();
  }
});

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
  closeHelp();
  $("finish").disabled = true;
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
$("flow-next").onclick = () => {
  collectStep();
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

function showSummary(m) {
  $("steps").innerHTML = "";
  const mins = Math.floor(m.duration_s / 60), secs = m.duration_s % 60;
  const stat = (v, l) => `<div class="stat"><b>${v}</b><span>${l}</span></div>`;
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
  html += `<p><button class="btn" onclick="location.reload()">Nouvelle lecture</button></p>`;
  $("flow-body").innerHTML = html;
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
  if (!reading || mode === "controle" || e.target.closest?.("#sel-bar")) return;
  setTimeout(() => {
    const sel = window.getSelection();
    const text = sel.toString().trim();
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
    bar.querySelector('[data-act="definition"]').hidden = !selInfo.word_id;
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
              : currentSent ? `à propos de : « ${document.querySelector(`[data-s="${currentSent}"]`).textContent.slice(0, 60)}… »` : null;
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
  addMsg("bot", m.answer);
  if (!document.querySelector('[data-tab="assistant"]').classList.contains("active")) toast("L'assistant a répondu.");
}
$("chat-form").onsubmit = (e) => { e.preventDefault(); ask($("chat-input").value); $("chat-input").value = ""; };
$("chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("chat-form").requestSubmit(); }
});
$("chat-suggest").onclick = (e) => { const b = e.target.closest("button"); if (b) ask(b.textContent); };

// ================================================================ accueil facultatif
const KIND_NAMES = { definition: "Définitions", reformulation: "Reformulations", explication: "Explications",
                     exemple: "Exemples", resume: "Résumés", mots_cles: "Mots-clés" };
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
  $("onboarding").hidden = false;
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
