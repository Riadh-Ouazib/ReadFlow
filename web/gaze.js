// ReadFlow - du point de regard au mot lu (fonctions pures, testées avec Node : tests/test_gaze_js.py)
//
// Deux mises en page :
//   texte : une seule colonne ; la ligne dépend surtout de la hauteur du regard ;
//   diapo : plusieurs colonnes et tailles de texte ; la distance horizontale compte aussi, et la
//           tolérance verticale dépend de la taille de chaque ligne.
(function (root) {
  const H_MARGIN_PX = 40;        // tolérance horizontale autour d'une ligne
  const MIN_SLIDE_SIGMA = 9;     // px : précision minimale supposée du regard sur une petite ligne

  // boxes : [{id, idx, left, right, top, bottom, block, line?}] dans l'ordre de lecture
  function buildLines(boxes, slide) {
    const lines = [], pos = new Map();
    for (const b of boxes) {
      const cy = (b.top + b.bottom) / 2, h = b.bottom - b.top;
      let line = lines[lines.length - 1];
      const same = line && (slide ? line.key === b.line : Math.abs(cy - line.cy) <= h / 2);
      if (!same) {
        line = { key: b.line, words: [], cy, h, left: b.left, right: b.right };
        lines.push(line);
      }
      line.words.push(b);
      line.left = Math.min(line.left, b.left);
      line.right = Math.max(line.right, b.right);
      if (h > line.h) { line.h = h; line.cy = cy; }
    }
    lines.forEach((l, i) => l.words.forEach((w, j) =>
      pos.set(w.id, { line: i, pos: j, n: l.words.length, idx: w.idx, block: w.block })));
    const gaps = lines.slice(1).map((l, i) => l.cy - lines[i].cy).filter(g => g > 0).sort((a, b) => a - b);
    return { lines, pos, pitch: gaps.length ? gaps[Math.floor(gaps.length / 2)] : 43 };
  }

  // A priori de lecture : on reste en général sur la même ligne, ou on passe à la suivante
  // (surtout si on était en fin de ligne). Après un retour en arrière, on revient d'un coup dans la partie
  // déjà lue : toutes les lignes jusqu'à la plus avancée (last.front) sont alors aussi probables.
  function linePrior(i, last) {
    if (!last) return 1;
    const nearEnd = last.pos >= last.n - 3;
    if (i === last.line) return nearEnd ? 0.35 : 0.6;
    if (i === last.line + 1) return nearEnd ? 0.5 : 0.2;
    if (i > last.line && i <= last.front) return 0.2;
    if (i === last.line - 1) return 0.15;   // à 0,1, un regard au centre exact de cette ligne était ignoré
    return 0.06;                     // plus loin, ou autre bloc d'une diapo
  }

  const outside = (x, a, b) => x < a ? a - x : x > b ? x - b : 0;

  // P(ligne | regard) ∝ vraisemblance × a priori ; puis le mot le plus proche sur cette ligne.
  function pickWord(model, x, y, last, slide) {
    const { lines, pitch } = model;
    if (!lines.length) return null;
    const post = lines.map((l, i) => {
      const sigma = slide ? Math.max(MIN_SLIDE_SIGMA, 0.5 * l.h) : 0.45 * pitch;
      let d = ((y - l.cy) / sigma) ** 2;
      if (slide) d += (outside(x, l.left, l.right) / (0.5 * H_MARGIN_PX)) ** 2;
      return Math.exp(-d / 2) * linePrior(i, last);
    });
    const Z = post.reduce((a, b) => a + b, 0);
    let best = 0;
    post.forEach((p, i) => { if (p > post[best]) best = i; });
    const line = lines[best];
    const reach = slide ? Math.max(24, 0.9 * line.h) : pitch;
    if (Z === 0 || Math.abs(y - line.cy) > reach) return null;       // loin de tout texte
    let word = null, dmin = Infinity;
    for (const w of line.words) {
      const d = outside(x, w.left, w.right);
      if (d < dmin) { dmin = d; word = w; }
    }
    return dmin > H_MARGIN_PX ? null : { word, line: best, conf: post[best] / Z };
  }

  // Type de mouvement depuis la fixation précédente.
  //  - "jump"       : d'un bloc à l'autre d'une diapo : ni avance ni retour en arrière
  //  - "sweep"      : retour à la ligne (fin de ligne -> début de la suivante) : PAS une régression
  //  - "corrective" : petit recul juste après un retour à la ligne (on a visé trop à droite)
  //  - "regression" : vrai retour en arrière ; "forward" / "refix" : avance / même mot
  function classifyMove(last, cur, slide) {
    if (!last) return "first";
    if (slide && cur.block !== last.block) return "jump";
    if (cur.line === last.line + 1 && last.pos >= last.n - 3 && cur.pos <= 3) return "sweep";
    if (cur.line > last.line) return "forward";
    if (cur.line < last.line) return "regression";
    const back = last.idx - cur.idx;
    if (back === 0) return "refix";
    if (back < 0) return "forward";
    if (last.move === "sweep" && back <= 3) return "corrective";
    return "regression";
  }

  const api = { buildLines, pickWord, classifyMove };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Gaze = api;
})(this);
