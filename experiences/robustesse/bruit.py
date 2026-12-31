"""Robustesse : une erreur connue est ajoutée au regard de vraies lectures, puis on regarde ce que ReadFlow en fait.

    .venv/bin/python -m experiences.robustesse.bruit            # moins d'une minute ; écrit resultats.md

Protocole : README.md de ce dossier. Données : data/potec/ (voir experiences/hmm/README.md). Il faut Node.
"""
import argparse
import json
import math
import random
import subprocess
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

from experiences.hmm.potec import by_reader, load_texts, moves, read_trial, trials_of
from tools.metrics import rates

HERE = Path(__file__).resolve().parent
DATA = HERE.parent.parent / "data" / "potec"
PITCH, CHAR, HEIGHT = 43, 10, 28        # px : interligne, largeur d'une lettre, hauteur d'un mot (web/style.css, #reader)
MIN_CONF = 0.7                          # LINE_CONF_MIN dans web/app.js
THRESHOLD = 0.70                        # P qu'il faut au départ pour proposer l'aide conseillée
GOAL = 0.80
WORKERS = 8
# (tremblement, décalage) en interlignes
LEVELS = [(0, 0), (0.1, 0), (0.2, 0), (0.3, 0), (0.4, 0), (0.5, 0), (0.2, 0.2), (0.2, 0.3), (0.2, 0.4), (0.2, 0.5), (0.2, 0.7)]


def lay_out(doc: dict) -> list[dict]:
    """Les mots placés comme dans une page de ReadFlow, avec les lignes du texte d'origine."""
    boxes, x = [], 0.0
    for wid, w in doc["words"].items():
        x = 0.0 if w["pos"] == 0 else x + CHAR
        top = w["line"] * PITCH - HEIGHT / 2
        boxes.append({"id": wid, "idx": w["idx"], "block": w["para"], "left": x, "right": x + CHAR * len(w["text"]),
                      "top": top, "bottom": top + HEIGHT})
        x = boxes[-1]["right"]
    return boxes


def points(doc: dict, reading: list[int], tremor: float, shift: float, seed) -> list[tuple[float, float]]:
    """Un point par fixation : quelque part dans le mot regardé, plus l'erreur."""
    boxes, r = lay_out(doc), random.Random(f"{seed}")
    inside = [r.random() for _ in reading]                      # les mêmes à tous les niveaux d'erreur
    angle = r.uniform(0, 2 * math.pi)                           # direction du décalage, la même pendant toute la lecture
    dx, dy = shift * PITCH * math.cos(angle), shift * PITCH * math.sin(angle)
    out = []
    for i, k in zip(reading, inside):
        b = boxes[i]
        out.append((b["left"] + k * (b["right"] - b["left"]) + dx + r.gauss(0, 1) * tremor * PITCH,
                    (b["top"] + b["bottom"]) / 2 + dy + r.gauss(0, 1) * tremor * PITCH))
    return out


def _node(jobs: list[dict]) -> list:
    r = subprocess.run(["node", str(HERE / "attribuer.js")], input=json.dumps(jobs), capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def attribute(doc: dict, runs: list[list], min_conf: float) -> list[list]:
    """Rang du mot trouvé pour chaque point, None si la fixation est ignorée."""
    return _node([{"boxes": lay_out(doc), "runs": [{"points": p, "minConf": min_conf} for p in runs]}])[0]


def summary(trials: list[tuple[dict, dict, dict]]) -> dict:
    """trials : [(lecture sans erreur, lecture obtenue, {mot: ligne})]"""
    n = kept = line = word = back = back_ref = 0
    pairs = []
    for ref, got, lines in trials:
        n += len(ref["words"])
        both = [(a, b) for a, b in zip(ref["words"], got["words"]) if b is not None]
        kept += len(both)
        word += sum(a == b for a, b in both)
        line += sum(lines[a] == lines[b] for a, b in both)
        back += got["moves"].count("regression")
        back_ref += ref["moves"].count("regression")
        pairs += [(got["peak"].get(s, 0.0), int(ref["peak"].get(s, 0.0) >= THRESHOLD)) for s in {**ref["peak"], **got["peak"]}]
    r = rates(pairs, THRESHOLD)
    return {"kept": kept / n, "line": line / kept, "word": word / kept, "back": back / back_ref if back_ref else None,
            "found": r["recall"], "right": r["precision"], "alerts": (r["tp"] + r["fp"]) / len(pairs)}


def _play(doc, words, durations, reading):
    """Les mots trouvés passent dans le vrai ReaderState."""
    seen = [(i, ms) for i, ms in zip(words, durations) if i is not None]
    trial = read_trial(doc, seen, reading)
    return {"words": words, "moves": moves(doc, [i for i, _ in seen]), "peak": trial["peak"]}, trial["speed"]


def one_reader(texts: dict, paths: list[Path]) -> dict:
    """Toutes les lectures d'une personne, à chaque niveau d'erreur, avec et sans le filtre."""
    trials = trials_of(paths)
    settings = [(level, conf) for level in LEVELS for conf in (MIN_CONF, 0.0)]
    jobs = [{"boxes": lay_out(texts[t["text"]]),
             "runs": [{"points": points(texts[t["text"]], [i for i, _ in t["fix"]], *level, seed=f"{t['reader']}-{t['text']}"),
                       "minConf": conf} for level, conf in settings]} for t in trials]
    found = _node(jobs)
    out: dict = {s: [] for s in settings}
    speeds: dict = {s: [] for s in [None, *settings]}         # la vitesse passe d'un texte au suivant, comme dans le profil

    def play(key, doc, words, durations):
        known = speeds[key]
        reading = {k: sum(s[k] for s in known) / len(known) for k in ("ms_per_unit", "fix_ms")} if known else None
        played, speed = _play(doc, words, durations, reading)
        if speed:
            known.append(speed)
        return played

    for t, runs in zip(trials, found):
        doc, durations = texts[t["text"]], [ms for _, ms in t["fix"]]
        lines = {w["idx"]: w["line"] for w in doc["words"].values()}
        ref = play(None, doc, [i for i, _ in t["fix"]], durations)
        for s, words in zip(settings, runs):
            out[s].append((ref, play(s, doc, words, durations), lines))
    return out


def report(results: dict, n: int) -> str:
    pc = lambda v: "-" if v is None else f"{100 * v:.0f} %"  # noqa: E731
    num = lambda v: f"{v:g}".replace(".", ",")  # noqa: E731
    rows = ["# Résultats (écrits par bruit.py, ne pas modifier à la main)", "",
            f"{n} lectures. Erreurs en interlignes ({PITCH} px).", ""]
    for conf, title in ((MIN_CONF, "Avec le filtre (ce que fait ReadFlow)"), (0.0, "Sans le filtre (toutes les fixations gardées)")):
        rows += [f"## {title}", "", "| Tremblement | Décalage | Fixations gardées | Bonne ligne | Bon mot | Retours en arrière | "
                 "Alertes retrouvées | Alertes justes | Fiable ? |", "|---|---|---|---|---|---|---|---|---|"]
        for level in LEVELS:
            m = results[level, conf]
            ok = "oui" if min(m["found"], m["right"]) >= GOAL else "non"
            rows.append(f"| {num(level[0])} | {num(level[1])} | " + " | ".join(
                pc(m[k]) for k in ("kept", "line", "word", "back", "found", "right")) + f" | {ok} |")
        rows.append("")
    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--readers", type=int, default=25)
    a = ap.parse_args()
    texts = load_texts(DATA)
    readers = by_reader(DATA)
    readers = readers[::math.ceil(len(readers) / a.readers)][:a.readers]
    with ProcessPoolExecutor(WORKERS) as pool:
        parts = list(pool.map(partial(one_reader, texts), readers))
    merged = {k: [t for p in parts for t in p[k]] for k in parts[0]}
    text = report({k: summary(v) for k, v in merged.items()}, len(next(iter(merged.values()))))
    (HERE / "resultats.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
