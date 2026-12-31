// Point de regard -> mot, avec le vrai code du navigateur (web/gaze.js). Appelé par bruit.py.
// Entrée (stdin) : [{boxes, runs: [{points: [[x, y], …], minConf}]}]   Sortie : pour chaque point, le rang du mot ou null.
const path = require("path");
const Gaze = require(path.join(__dirname, "../../web/gaze.js"));
const jobs = JSON.parse(require("fs").readFileSync(0, "utf8"));

const out = jobs.map(({ boxes, runs }) => {
  const layout = Gaze.buildLines(boxes, false);
  return runs.map(({ points, minConf }) => {
    let last = null;                                         // même suivi que flushFixation dans web/app.js
    return points.map(([x, y]) => {
      const a = Gaze.pickWord(layout, x, y, last, false);
      if (!a || a.conf < minConf) return null;
      const cur = layout.pos.get(a.word.id);
      last = { ...cur, move: Gaze.classifyMove(last, cur, false), front: Math.max(last ? last.front : 0, cur.line) };
      return cur.idx;
    });
  });
});
process.stdout.write(JSON.stringify(out));
