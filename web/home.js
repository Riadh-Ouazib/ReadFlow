// ReadFlow - tout ce qui entoure la lecture
//  1. mes cours : la liste, un cours, ses PDF, ses points à revoir, les réglages de la séance
//  2. ajout d'un PDF (diapos : la vraie page ; texte : aperçu modifiable)
//  3. révision : quelques questions sur les points difficiles des séances précédentes (boucle longue)
// La séance de lecture elle-même est dans app.js (fonction begin).

const DEMO = "demo", UNSORTED = "sans-cours";
const saved = {     // choix gardés dans ce navigateur
  get(key, def) { try { return JSON.parse(localStorage.getItem(`readflow.${key}`)) ?? def; } catch { return def; } },
  set(key, v) { try { localStorage.setItem(`readflow.${key}`, JSON.stringify(v)); } catch { /* navigation privée */ } },
};
const plural = (n, word) => `${n} ${n > 1 ? word.split(" ").map(w => w + "s").join(" ") : word}`;

async function api(path, method = "GET", body) {
  let r;
  try {
    r = await fetch(path, { method, ...(body ? { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}) });
  } catch { throw new Error("Le serveur ne répond pas."); }
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Cette action a échoué.");
  return data;
}
// Exécute une action de l'interface ; en cas d'échec, dit pourquoi.
const guard = (fn) => async (...args) => { try { return await fn(...args); } catch (e) { toast(e.message, 4000); } };

// ---------------------------------------------------------------- lecteur
const user = () => $("user").value.trim();
$("user").value = saved.get("user", "");
$("user").onchange = () => { saved.set("user", user()); route(); };
function needUser() {
  if (user()) return false;
  $("user").focus();
  toast("Indiquez d'abord votre prénom, en haut à droite : vos points à revoir y sont rattachés.", 4500);
  return true;
}

// ---------------------------------------------------------------- navigation : #cours=<id>
let cur = null;       // cours affiché
const courseInHash = () => decodeURIComponent((location.hash.match(/^#cours=([^&]+)/) || [])[1] || "");
const goTo = (cid) => { if (courseInHash() === cid) return route(); location.hash = cid ? `cours=${encodeURIComponent(cid)}` : ""; };
window.addEventListener("hashchange", () => { if (!ws) route(); });

const route = guard(async () => {
  const cid = courseInHash();
  if (cid && user()) {
    try { return showCourse(await api(`/api/courses/${encodeURIComponent(cid)}?user=${encodeURIComponent(user())}`)); }
    catch (e) { toast(e.message); history.replaceState(null, "", location.pathname + location.search); }
  }
  showCourses(await api(`/api/courses?user=${encodeURIComponent(user())}`));
});

// ---------------------------------------------------------------- mes cours
function showCourses(list) {
  cur = null;
  $("view-course").hidden = true;
  $("view-courses").hidden = false;
  document.title = "ReadFlow";
  const describe = c => c.id === DEMO ? `${plural(c.documents, "texte")} avec quiz, pour l'évaluation`
    : [c.documents ? `${c.documents} PDF` : "Aucun PDF", c.points ? `${plural(c.points, "point")} à revoir` : ""].filter(Boolean).join(" · ");
  const card = c => `<button type="button" class="card ${c.own ? "" : "quiet"}" data-c="${esc(c.id)}">
    <b>${esc(c.id === DEMO ? "Textes de démonstration" : c.name)}</b><span>${esc(describe(c))}</span></button>`;
  const own = list.filter(c => c.own), other = list.filter(c => !c.own);
  $("course-cards").innerHTML = (own.length ? "" : `<p class="empty first">Créez un cours, puis ajoutez-y vos PDF : diapos, polycopiés, articles.</p>`)
    + [...own, ...other].map(card).join("");
}
$("course-cards").onclick = (e) => {
  const b = e.target.closest("[data-c]");
  if (b && !needUser()) goTo(b.dataset.c);
};
$("new-course").onsubmit = (e) => { e.preventDefault(); createCourse(); };
const createCourse = guard(async () => {
  if (!$("new-course-name").value.trim()) return $("new-course-name").focus();
  if (needUser()) return;
  const c = await api("/api/courses", "POST", { name: $("new-course-name").value });
  $("new-course-name").value = "";
  goTo(c.id);
});

// ---------------------------------------------------------------- un cours
const ICON = {
  diapos: `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="13" rx="2"/><path d="M7 9.5h6M7 13h10"/></svg>`,
  texte: `<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 3h9l4 4v14H6zM9 11h7M9 15h7"/></svg>`,
};
const partName = (p) => (p.title.match(/\(partie (\d+)\/\d+\)$/) || [])[1];

function placeText(display, p) {
  if (!p.progress) return "";
  if (display === "diapos") return p.progress.seen >= p.progress.total ? "vu en entier" : `vu jusqu'à la diapo ${p.progress.seen}`;
  const pct = Math.round(100 * p.progress.seen / p.progress.total);
  return pct >= 97 ? "lu en entier" : pct ? `lu à ${pct} %` : "";
}
const readButton = (d, p) => `<button type="button" class="btn small" data-read="${esc(p.id)}">${p.progress?.seen ? "Reprendre" : "Lire"}</button>`;

function documentRow(d) {
  const single = d.parts.length === 1, first = d.parts[0];
  const size = d.display === "diapos" ? plural(d.pages, "diapo")
             : `${d.parts.reduce((n, p) => n + p.words, 0).toLocaleString("fr-FR")} mots`;
  const meta = [size, single ? placeText(d.display, first) : plural(d.parts.length, "partie")].filter(Boolean).join(" · ");
  const others = (cur.courses || []).filter(c => c.own && c.id !== cur.id);
  const menu = !d.imported ? "" : `<details class="menu"><summary aria-label="Actions sur ce document" title="Actions sur ce document">⋯</summary>
    <div class="menu-pop">
      <button type="button" data-display="${d.display === "diapos" ? "texte" : "diapos"}">${d.display === "diapos" ? "Afficher en texte" : "Afficher en diapos"}</button>
      ${others.map(c => `<button type="button" data-move="${esc(c.id)}">Déplacer vers « ${esc(c.name)} »</button>`).join("")}
      <button type="button" class="danger" data-delete>Supprimer</button>
    </div></details>`;
  const parts = single ? "" : `<ul class="parts">${d.parts.map(p => `<li><span>Partie ${partName(p) ?? ""}</span>
    <span class="muted small">${[`${p.words} mots`, placeText(d.display, p)].filter(Boolean).join(" · ")}</span>${readButton(d, p)}</li>`).join("")}</ul>`;
  return `<li data-doc="${esc(d.id)}"><div class="doc-line">${ICON[d.display]}
    <div class="doc-text"><b>${esc(d.title)}</b><span class="muted small">${esc(meta)}</span></div>
    ${single ? readButton(d, first) : ""}${menu}</div>${parts}</li>`;
}

function showCourse(c) {
  cur = c;
  const demo = c.id === DEMO;
  $("view-courses").hidden = true;
  $("view-course").hidden = false;
  document.title = `${c.name} · ReadFlow`;
  $("course-name").textContent = demo ? "Textes de démonstration" : c.name;
  $("course-menu").hidden = !c.own;
  $("import-btn").hidden = !c.own;
  $("docs-title").textContent = demo ? "Textes" : "Documents";

  const part = c.documents.flatMap(d => d.parts.map(p => ({ ...p, doc: d }))).find(p => p.id === c.last && p.progress?.seen);
  $("resume-btn").hidden = !part || demo;
  if (part) {
    $("resume-btn").textContent = part.doc.display === "diapos" ? `Reprendre à la diapo ${part.progress.page}`
      : partName(part) ? `Reprendre la partie ${partName(part)}` : "Reprendre la lecture";
    $("resume-btn").title = part.doc.title;
    $("resume-btn").onclick = () => startReading(part.id);
  }
  $("review-btn").hidden = demo || !c.points.length;
  $("review-btn").textContent = `Réviser maintenant (${plural(c.points.length, "point")})`;
  $("course-actions").hidden = $("resume-btn").hidden && $("review-btn").hidden;

  $("docs").innerHTML = c.documents.map(documentRow).join("")
    || `<li class="empty">Aucun document. Ajoutez le PDF d'un cours : les diapos sont affichées telles quelles, un polycopié est remis en texte.</li>`;

  $("points-block").hidden = demo;
  $("points").innerHTML = c.points.map(p => `<li data-point="${esc(p.id)}">
      <div class="doc-text"><b>${esc(p.label)}</b><span class="muted small">${esc([p.title, p.page ? `diapo ${p.page}` : "",
        p.n ? `${plural(p.right, "bonne réponse")} sur ${p.n}` : "nouveau"].filter(Boolean).join(" · "))}</span></div>
      <button type="button" class="icon-btn small" data-forget title="Retirer ce point" aria-label="Retirer ce point">
        <svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button></li>`).join("")
    || `<li class="empty">Rien pour l'instant. Pendant la lecture, la touche <kbd>R</kbd> garde un passage difficile ; il revient sous forme de question au début de la séance suivante.</li>`;

  $("level").value = c.level;
  setPause(c.pause_min);
  document.querySelector(`input[name="mode"][value="${saved.get(demo ? "mode.demo" : "mode", "adaptatif")}"]`).checked = true;
  $("session-settings").open = demo;
  settingsLine();
  if (c.own && !c.courses)
    api(`/api/courses?user=${encodeURIComponent(user())}`).then(list => {
      if (cur !== c) return;
      c.courses = list;
      if (list.filter(x => x.own).length > 1) $("docs").innerHTML = c.documents.map(documentRow).join("") || $("docs").innerHTML;
    }).catch(() => {});
}
const refresh = () => route();

$("course-back").onclick = () => goTo("");
$("course-rename").onclick = guard(async () => {
  const name = prompt("Nouveau nom du cours", cur.name);
  if (name === null || !name.trim() || name.trim() === cur.name) return;
  await api(`/api/courses/${encodeURIComponent(cur.id)}`, "PATCH", { name });
  await refresh();
});
$("course-delete").onclick = guard(async () => {
  const what = [cur.documents.length ? `${cur.documents.length} PDF` : "", cur.points.length ? `${plural(cur.points.length, "point")} à revoir` : ""]
    .filter(Boolean).join(" et ");
  if (!confirm(`Supprimer le cours « ${cur.name} » ?${what ? ` ${what} seront effacés, pour tous les lecteurs.` : ""}`)) return;
  await api(`/api/courses/${encodeURIComponent(cur.id)}`, "DELETE");
  toast("Cours supprimé.");
  goTo("");
});

$("docs").onclick = guard(async (e) => {
  const b = e.target.closest("button"), row = e.target.closest("[data-doc]");
  if (!b || !row) return;
  if (b.dataset.read) return startReading(b.dataset.read);
  const d = cur.documents.find(x => x.id === row.dataset.doc), path = `/api/documents/${encodeURIComponent(d.id)}`;
  if (b.dataset.display) {
    b.textContent = "Conversion…";
    await api(`${path}/display`, "POST", { display: b.dataset.display });
  } else if (b.dataset.move) {
    await api(`${path}/course`, "POST", { course: b.dataset.move });
    toast("Document déplacé.");
  } else if ("delete" in b.dataset) {
    if (!confirm(`Supprimer « ${d.title} » ? Le PDF importé sera effacé.`)) return;
    await api(path, "DELETE");
    toast("Document supprimé.");
  }
  await refresh();
});
$("points").onclick = guard(async (e) => {
  const row = e.target.closest("[data-point]");
  if (!row || !e.target.closest("[data-forget]")) return;
  await api(`/api/points/${row.dataset.point}?user=${encodeURIComponent(user())}&course=${encodeURIComponent(cur.id)}`, "DELETE");
  await refresh();
});
// un seul menu ouvert à la fois
document.addEventListener("click", (e) => document.querySelectorAll("details.menu[open]").forEach(m => {
  if (!m.contains(e.target) || e.target.closest(".menu-pop")) m.open = false;
}));

// ---------------------------------------------------------------- réglages de la séance
const selectedMode = () => document.querySelector('input[name="mode"]:checked').value;
const MODES = { adaptatif: "Adaptatif", manuel: "Manuel", controle: "Contrôle" };
function settingsLine() {
  $("settings-line").textContent = `${MODES[selectedMode()]} · ${$("gaze").selectedOptions[0].textContent}`
    + ($("calib-check").checked ? " · calibration vérifiée" : "");
}
$("gaze").value = saved.get("gaze", "mouse");
$("calib-check").checked = saved.get("calib", false);
$("mode").onchange = () => { saved.set(cur?.id === DEMO ? "mode.demo" : "mode", selectedMode()); settingsLine(); };
$("gaze").onchange = () => {
  $("calib-check").checked = $("gaze").value !== "mouse";
  saved.set("gaze", $("gaze").value); saved.set("calib", $("calib-check").checked);
  settingsLine();
};
$("calib-check").onchange = () => { saved.set("calib", $("calib-check").checked); settingsLine(); };
// Le rythme peut avoir été allongé pendant une séance : on ajoute la durée à la liste si elle n'y est pas.
function setPause(min) {
  const s = $("pause-min");
  if (![...s.options].some(o => +o.value === min)) s.add(new Option(`Toutes les ${min} minutes`, min));
  s.value = min;
}
$("pause-min").onchange = guard(() => api("/api/pause", "POST", { user: user(), minutes: +$("pause-min").value }));
$("level").onchange = guard(() => api(`/api/courses/${encodeURIComponent(cur.id)}/level`, "POST", { user: user(), level: $("level").value }));

api("/api/config").then(cfg => {
  if (!cfg.tobii) $("gaze").querySelector('[value="tobii"]').textContent = "Tobii (non activé sur le serveur)";
  settingsLine();
  $("llm-info").textContent = cfg.llm === "mock"
    ? "Aides : mode hors ligne (réponses factices). Ajoutez une clé API dans .env."
    : `Aides générées par ${cfg.llm} · ${cfg.model}`;
}).catch(() => {});

// Préférences déclarées (facultatif) : envoyées seulement si le bloc est ouvert.
let prefsOpen = false, prefsBuilt = false;
$("personalize").onclick = () => {
  prefsOpen = !prefsOpen;
  if (prefsOpen && !prefsBuilt) { showOnboarding(); prefsBuilt = true; }
  $("onboarding").hidden = !prefsOpen;
  $("personalize").setAttribute("aria-expanded", prefsOpen);
  $("personalize").textContent = prefsOpen ? "Ne pas indiquer de préférences" : "Indiquer mes préférences (facultatif, 1 min)";
};

// ---------------------------------------------------------------- lancer une séance
let starting = false;
async function startReading(id) {
  if (starting || needUser()) return;
  starting = true;
  const progress = cur.documents.flatMap(d => d.parts).find(p => p.id === id)?.progress;
  const opts = { id, user: user(), mode: selectedMode(), gaze: $("gaze").value, level: $("level").value,
                 calib: $("calib-check").checked, prefs: prefsOpen ? collectPrefs() : null,
                 page: progress?.page, seen: progress?.seen };
  try {
    if (cur.id !== DEMO && cur.points.length) await review(false);
    $("home").hidden = true; $("review").hidden = true;
    window.scrollTo(0, 0);
    await begin(opts);
  } catch (e) {
    for (const id of ["app", "topbar", "review"]) $(id).hidden = true;
    $("home").hidden = false;
    toast(e.message, 4000);
  }
  starting = false;
}

// ================================================================ révision
// Une question à la fois. Une bonne réponse passe vite ; après une erreur, on revoit le passage
// et une explication, tout de suite.
$("review-btn").onclick = guard(async () => {
  await review(true);
  $("review").hidden = true; $("home").hidden = false;
  await refresh();
});

function review(manual) {
  const who = { user: user(), course: cur.id }, body = $("review-body");
  let left = false;
  $("home").hidden = true; $("review").hidden = false;
  $("review-count").textContent = "";
  $("review-leave").textContent = manual ? "Fermer" : "Aller à la lecture";
  body.innerHTML = `<div class="import-loading"><span class="spinner" aria-hidden="true"></span> Préparation des questions…</div>`;

  return new Promise(resolve => {
    const done = () => { if (!left) { left = true; resolve(); } };
    $("review-leave").onclick = done;
    api(`/api/courses/${encodeURIComponent(cur.id)}/review`, "POST", { user: who.user, manual }).then(async ({ questions }) => {
      if (!questions.length && manual && !left) toast("Aucune question à poser pour l'instant.");
      for (let i = 0; i < questions.length && !left; i++) {
        $("review-count").textContent = `${manual ? "Révision" : "Avant de commencer"} · ${i + 1} sur ${questions.length}`;
        await askOne(questions[i], who, body, i === questions.length - 1);
      }
      done();
    }).catch(e => { if (!left) toast(e.message, 4000); done(); });
  });
}

function askOne(q, who, body, last) {
  const post = (what, data = {}) => api(`/api/points/${q.id}/${what}`, "POST", { ...who, ...data });
  return new Promise(next => {
    let since = 0;
    const draw = () => {
      since = performance.now();
      body.innerHTML = `<p class="review-from">${esc([q.title, q.page ? `diapo ${q.page}` : ""].filter(Boolean).join(" · "))}</p>
        <h2>${esc(q.q)}</h2>
        <div class="answers">${q.choices.map((c, i) => `<button type="button" data-i="${i}">${esc(c)}</button>`).join("")}</div>
        <div class="review-foot"><button type="button" class="link" data-redo>Question mal posée</button>
          <button type="button" class="link" data-forget>Supprimer ce point</button>
          <button type="button" class="btn small" data-skip>Passer</button></div>`;
      body.querySelector(".answers").onclick = (e) => { const b = e.target.closest("button"); if (b) answer(+b.dataset.i); };
      body.querySelector("[data-skip]").onclick = () => { post("answer", { choice: null }).catch(() => {}); next(); };
      body.querySelector("[data-forget]").onclick = guard(async () => {
        await api(`/api/points/${q.id}?user=${encodeURIComponent(who.user)}&course=${encodeURIComponent(who.course)}`, "DELETE");
        toast("Point supprimé."); next();
      });
      body.querySelector("[data-redo]").onclick = guard(async (e) => {
        const b = e.target;
        b.disabled = true; b.textContent = "Nouvelle question…";
        try { Object.assign(q, await post("question")); draw(); }
        finally { b.disabled = false; b.textContent = "Question mal posée"; }
      });
    };
    const answer = guard(async (i) => {
      const buttons = [...body.querySelectorAll(".answers button")];
      buttons.forEach(b => b.disabled = true);
      let r;
      try { r = await post("answer", { choice: i, time_ms: Math.round(performance.now() - since) }); }
      catch (e) { buttons.forEach(b => b.disabled = false); throw e; }
      buttons[r.answer].classList.add("right");
      if (!r.correct) buttons[i].classList.add("wrong");
      const foot = body.querySelector(".review-foot");
      foot.innerHTML = `<button type="button" class="btn primary">${last ? "Continuer" : "Question suivante"}</button>`;
      foot.firstChild.onclick = next;
      const box = document.createElement("div");
      box.className = "review-result";
      box.innerHTML = r.correct
        ? `<p><b class="good">Juste.</b> ${r.known ? "Ce point est maintenant considéré comme su : il ne reviendra plus."
            : "Encore une bonne réponse à la suite et ce point sera considéré comme su."}</p>`
        : `<p><b class="bad">Ce n'est pas ça.</b> Ce point reviendra à la prochaine séance.</p>
           <div class="review-help loading" aria-live="polite">Explication en préparation…</div>
           ${r.image ? `<img src="${esc(r.image)}" alt="${esc(`Diapo ${r.page}`)}">` : `<blockquote>${esc(r.text)}</blockquote>`}`;
      foot.before(box);
      foot.firstChild.focus({ preventScroll: true });
      if (!r.correct) {
        const help = box.querySelector(".review-help");
        post("help").then(h => { help.textContent = h.content; }).catch(e => { help.textContent = e.message; })
          .finally(() => help.classList.remove("loading"));
      }
    });
    draw();
  });
}

// ================================================================ ajout d'un PDF
// Des diapos sont affichées telles quelles ; un document écrit est converti UNE fois en texte (vérifié
// dans l'aperçu). Le PDF est gardé sur le serveur : le même fichier est reconnu s'il est ajouté à nouveau.
const MAX_PDF_MB = 25;
let importFile = null, importDraft = null, importDisplay = "texte";
const dlg = $("import-dialog");

function importView(view, meta = "") {
  for (const id of ["import-loading", "import-error", "import-existing", "import-form", "import-close-row"]) $(id).hidden = true;
  $(`import-${view}`).hidden = false;
  if (view === "error") $("import-close-row").hidden = false;
  $("import-meta").textContent = meta;
  if (!dlg.open) dlg.showModal();
}
function countImport() {
  if (importDisplay === "diapos") return $("import-count").textContent = "";
  const blocks = $("import-text").value.split(/\n\s*\n/).map(b => b.trim()).filter(Boolean);
  const n = blocks.filter(b => !b.startsWith("#")).reduce((n, b) => n + b.split(/\s+/).length, 0);
  $("import-count").textContent = `${n} mots · environ ${Math.max(1, Math.round(n / 200))} min de lecture`
    + (n > 1500 ? " · sera découpé en parties d'environ 1200 mots" : "");
}
$("import-text").addEventListener("input", countImport);

async function sendPdf({ force = false, display = "" } = {}) {
  importView("loading", importFile.name);
  const params = new URLSearchParams({ name: importFile.name, ...(force ? { force: 1 } : {}), ...(display ? { display } : {}) });
  let r, data;
  try {
    r = await fetch(`/api/import/pdf?${params}`, { method: "POST", headers: { "Content-Type": "application/pdf" }, body: importFile });
    data = await r.json();
  } catch {
    $("import-error").textContent = "Le serveur ne répond pas.";
    return importView("error", importFile.name);
  }
  if (!r.ok) {
    $("import-error").textContent = data.detail || "Import impossible.";
    return importView("error", importFile.name);
  }
  if (data.existing) {
    const m = data.existing, here = m.course === cur.id;
    $("import-existing-text").textContent = `Ce PDF a déjà été ajouté le ${m.created} : « ${m.title} », `
      + (here ? "dans ce cours." : `dans « ${m.course_name} ».`);
    $("import-use").textContent = here ? "Garder celui-là" : "Le déplacer dans ce cours";
    $("import-use").onclick = guard(async () => {
      if (!here) await api(`/api/documents/${encodeURIComponent(m.id)}/course`, "POST", { course: cur.id });
      dlg.close(); await refresh();
    });
    return importView("existing", importFile.name);
  }
  importDraft = data.draft;
  importDisplay = data.display;
  const isSlides = data.display === "diapos";
  $("import-title").value = data.title;
  $("import-as-slides").hidden = !isSlides;
  $("import-as-text").hidden = isSlides;
  if (isSlides) {
    $("import-slides-info").textContent = `Ce PDF ressemble à des diapos : ${data.pages > 1 ? `les ${data.pages} pages seront affichées` : "la page sera affichée"} telles quelles, une par une.`
      + (data.empty_pages ? ` ${data.empty_pages > 1 ? `${data.empty_pages} n'ont` : "Une n'a"} pas de texte lisible (images) : pas d'aide possible dessus.` : "");
    $("import-warnings").innerHTML = "";
  } else {
    $("import-text").value = data.markdown.replace(/^# .*\n+/, "");   // le titre a son propre champ
    $("import-warnings").innerHTML = data.warnings.map(w => `<li>${esc(w)}</li>`).join("");
  }
  countImport();
  importView("form", `${importFile.name} · ${plural(data.pages, "page")}`);
  $("import-text").scrollTop = 0;
}

$("import-btn").onclick = () => $("pdf-input").click();
$("pdf-input").onchange = () => {
  const f = $("pdf-input").files[0];
  $("pdf-input").value = "";                    // permet de rechoisir le même fichier
  if (!f) return;
  if (f.size > MAX_PDF_MB * 1024 * 1024) return toast(`PDF trop volumineux (${MAX_PDF_MB} Mo maximum).`, 4000);
  importFile = f;
  sendPdf();
};
$("import-redo").onclick = () => sendPdf({ force: true });
$("import-to-text").onclick = () => sendPdf({ force: true, display: "texte" });
$("import-to-slides").onclick = () => sendPdf({ force: true, display: "diapos" });
$("import-cancel").onclick = () => dlg.close();
$("import-close").onclick = () => dlg.close();
$("import-form").onsubmit = async (e) => {
  e.preventDefault();
  $("import-save").disabled = true;
  try {
    await api("/api/import/save", "POST", { draft: importDraft, title: $("import-title").value, course: cur.id,
                                            markdown: importDisplay === "texte" ? $("import-text").value : "" });
    dlg.close();
    toast("Document ajouté.");
    await refresh();
  } catch (err) {
    $("import-warnings").innerHTML = `<li>${esc(err.message)}</li>`;
  } finally { $("import-save").disabled = false; }
};

route();
