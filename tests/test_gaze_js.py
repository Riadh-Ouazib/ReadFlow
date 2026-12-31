"""Attribution du regard (web/gaze.js), exécutée avec Node : texte suivi et diapos."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

GAZE = Path(__file__).resolve().parent.parent / "web" / "gaze.js"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node n'est pas installé")


def js(code: str):
    r = subprocess.run(["node", "-e", f"const G = require({json.dumps(str(GAZE))});\n{code}"],
                       capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# deux colonnes à la même hauteur, puis un gros titre au-dessus
SLIDE = """
const w = (id, left, right, top, bottom, line, block) => ({id: 'w' + id, idx: id, left, right, top, bottom, line, block});
const boxes = [w(0, 100, 500, 40, 90, 0, 's0'),
  w(1, 100, 180, 200, 224, 1, 's1'), w(2, 190, 300, 200, 224, 1, 's1'), w(3, 100, 220, 230, 254, 2, 's1'),
  w(4, 600, 700, 200, 224, 3, 's2'), w(5, 710, 800, 200, 224, 3, 's2'), w(6, 600, 690, 230, 254, 4, 's2')];
const m = G.buildLines(boxes, true);
const pick = (x, y, last = null) => { const a = G.pickWord(m, x, y, last, true); return a && a.word.id; };
"""


def test_two_columns_use_the_horizontal_position():
    assert js(SLIDE + "console.log(JSON.stringify([pick(150, 212), pick(650, 212), pick(750, 214), pick(640, 243)]))") \
        == ["w1", "w4", "w5", "w6"]


def test_reading_the_left_column_does_not_attract_a_look_at_the_right_one():
    assert js(SLIDE + "const last = {line: 1, pos: 1, n: 2, idx: 2, block: 's1'};"
                      "console.log(JSON.stringify(pick(655, 212, last)))") == "w4"


def test_big_title_accepts_a_look_far_from_its_middle_line():
    assert js(SLIDE + "console.log(JSON.stringify([pick(300, 45), pick(300, 88), pick(400, 330), pick(450, 212)]))") \
        == ["w0", "w0", None, None]


def test_moves_between_blocks_are_jumps_and_only_going_back_inside_one_is_a_regression():
    out = js(SLIDE + """
const at = (line, pos, idx, block, move) => ({line, pos, n: 2, idx, block, move});
console.log(JSON.stringify([
  G.classifyMove(at(3, 0, 4, 's2'), at(1, 0, 1, 's1'), true),
  G.classifyMove(at(1, 1, 2, 's1'), at(3, 0, 4, 's2'), true),
  G.classifyMove(at(1, 1, 2, 's1'), at(1, 0, 1, 's1'), true),
  G.classifyMove(at(1, 1, 2, 's1'), at(2, 0, 3, 's1'), true),
  G.classifyMove(null, at(1, 0, 1, 's1'), true)]))""")
    assert out == ["jump", "jump", "regression", "sweep", "first"]


TEXT = """
const boxes = []; let id = 0;
for (let l = 0; l < 4; l++) for (let k = 0; k < 8; k++)
  boxes.push({id: 'w' + id, idx: id++, left: 100 + 80 * k, right: 170 + 80 * k, top: 100 + 43 * l, bottom: 124 + 43 * l, block: 's' + l});
const m = G.buildLines(boxes, false);
"""


def test_plain_text_keeps_its_behaviour():
    out = js(TEXT + """
const p = (x, y, last) => { const a = G.pickWord(m, x, y, last, false); return a && [a.word.id, a.line, +a.conf.toFixed(2)]; };
const at = (line, pos, idx, move) => ({line, pos, n: 8, idx, move});
console.log(JSON.stringify({lines: m.lines.length, pitch: m.pitch, mid: p(130, 112, null), far: p(130, 400, null),
  between: G.pickWord(m, 130, 133, null, false).conf < 0.7,
  moves: [G.classifyMove(at(0, 7, 7), at(1, 0, 8)), G.classifyMove(at(1, 2, 10, 'sweep'), at(1, 0, 8)),
          G.classifyMove(at(1, 5, 13), at(1, 1, 9)), G.classifyMove(at(2, 1, 17), at(0, 1, 1)),
          G.classifyMove(at(1, 1, 9), at(1, 1, 9)), G.classifyMove(at(1, 1, 9), at(1, 3, 11))]}))""")
    assert out["lines"] == 4 and out["pitch"] == 43
    assert out["mid"][:2] == ["w0", 0] and out["mid"][2] > 0.9 and out["far"] is None and out["between"] is True
    assert out["moves"] == ["sweep", "corrective", "regression", "regression", "refix", "forward"]


def test_coming_back_two_lines_lower_is_accepted_when_the_gaze_is_clearly_on_the_line():
    """Après un retour en arrière, on revient d'un coup là où on en était (souvent plus de deux lignes plus
    bas) : une fixation posée au milieu de la ligne ne doit pas être jetée. Entre deux lignes, le doute reste."""
    out = js(TEXT + """
const last = {line: 0, pos: 2, n: 8, idx: 2, move: 'regression', front: 3};
const c = (y) => { const a = G.pickWord(m, 290, y, last, false); return [a.line, a.conf >= 0.7]; };
console.log(JSON.stringify([c(198), c(192), c(176)]))""")
    assert out[0] == [2, True] and out[1] == [2, True] and out[2][1] is False


def test_a_gaze_centred_on_a_nearby_line_is_never_doubtful():
    """Retour à la ligne d'avant depuis le milieu d'une ligne : c'est le signal du « rappel du lien ». Un regard posé
    au centre exact de cette ligne était ignoré (confiance 0,64)."""
    out = js(TEXT + """
const last = {line: 2, pos: 3, n: 8, idx: 19, move: 'forward', front: 2};
console.log(JSON.stringify([1, 2, 3].map(l => { const a = G.pickWord(m, 290, 112 + 43 * l, last, false); return [a.line, a.conf >= 0.7]; })))""")
    assert out == [[1, True], [2, True], [3, True]]
