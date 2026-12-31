"""Détecteur de ReadFlow contre HMM, sur les vrais regards de PoTeC (protocole : README.md de ce dossier).

    .venv/bin/python -m experiences.hmm.comparer            # environ 1 minute ; écrit resultats.md

Données à placer dans data/potec/ (voir README.md). Rien d'autre à installer.
"""
import argparse
import math
import random
from bisect import bisect_left, bisect_right
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

from tools.metrics import brier, calibration_error

from .hmm import HMM
from .potec import SHAPE, by_reader, load_texts, read_reader

HERE = Path(__file__).resolve().parent
DATA = HERE.parent.parent / "data" / "potec"
FOLDS, DRAWS, STEPS, WORKERS = 10, 500, 15, 8
MIN_GAIN = 0.02

# Points de départ de Baum-Welch : avancée (nulle…rapide), retours en arrière (aucun, peu, beaucoup), fixation longue
FLUENT = [[0.05, 0.25, 0.4, 0.3], [0.8, 0.15, 0.05], [0.8, 0.2]]
HARD = [[0.4, 0.35, 0.15, 0.1], [0.3, 0.3, 0.4], [0.5, 0.5]]
STILL = [[0.6, 0.3, 0.05, 0.05], [0.9, 0.08, 0.02], [0.3, 0.7]]       # le regard n'avance plus, sans retour
MODELS = {
    "HMM 2 états": HMM([0.8, 0.2], [[0.85, 0.15], [0.3, 0.7]], [FLUENT, HARD]),
    "HMM 3 états": HMM([0.7, 0.2, 0.1], [[0.8, 0.12, 0.08], [0.25, 0.65, 0.1], [0.25, 0.15, 0.6]], [FLUENT, HARD, STILL]),
}
assert all(tuple(len(c) for c in e) == SHAPE for m in MODELS.values() for e in m.emit)


# ---------------------------------------------------------------- outils
def logit(p: float) -> float:
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


def predict(w: list[float], x: list[float]) -> float:
    z = w[0] + sum(a * b for a, b in zip(w[1:], x))
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


def logistic(xs: list[list[float]], ys: list[int], ridge: float = 1e-3, steps: int = 12) -> list[float]:
    """Régression logistique (méthode de Newton) : [constante, poids…]."""
    k = len(xs[0]) + 1
    w = [0.0] * k
    for _ in range(steps):
        g = [-ridge * v for v in w]
        h = [[ridge * (i == j) for j in range(k)] for i in range(k)]
        for x, y in zip(xs, ys):
            p, v = predict(w, x), [1.0, *x]
            for i in range(k):
                g[i] += (y - p) * v[i]
                for j in range(k):
                    h[i][j] += p * (1 - p) * v[i] * v[j]
        w = [a + b for a, b in zip(w, _solve(h, g))]
    return w


def _solve(a, b):
    n = len(b)
    m = [row[:] + [v] for row, v in zip(a, b)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        for r in range(n):
            if r != i:
                f = m[r][i] / m[i][i]
                m[r] = [x - f * y for x, y in zip(m[r], m[i])]
    return [m[i][n] / m[i][i] for i in range(n)]


def folds(readers: list[str], k: int, seed: int = 0) -> list[list[str]]:
    readers = sorted(readers)
    random.Random(seed).shuffle(readers)
    return [readers[i::k] for i in range(k)]


class Pairs:
    """AUC comptée lecteur contre lecteur, ce qui permet de retirer des lecteurs au hasard très vite.
    rows : [(groupe, lecteur, score, 0 ou 1)] ; seules les paires d'un même groupe sont comparées."""

    def __init__(self, rows):
        by = defaultdict(lambda: ([], []))
        for group, reader, score, y in rows:
            by[group, reader][y].append(score)
        groups = defaultdict(dict)
        for (group, reader), v in by.items():
            groups[group][reader] = v
        self.wins, self.total = defaultdict(float), defaultdict(float)
        for members in groups.values():
            easy = {r: sorted(v[0]) for r, v in members.items() if v[0]}
            for i, (_, hard) in members.items():
                for j, low in easy.items():
                    for s in hard:
                        self.wins[i, j] += (bisect_left(low, s) + bisect_right(low, s)) / 2
                    self.total[i, j] += len(hard) * len(low)

    def auc(self, times: dict | None = None) -> float:
        n = (lambda ij: 1) if times is None else (lambda ij: times.get(ij[0], 0) * times.get(ij[1], 0))
        total = sum(n(ij) * t for ij, t in self.total.items())
        return sum(n(ij) * w for ij, w in self.wins.items()) / total if total else float("nan")


def draws(readers: list[str], seed: int = 1) -> list[dict]:
    rng, out = random.Random(seed), []
    for _ in range(DRAWS):
        times = defaultdict(int)
        for r in rng.choices(readers, k=len(readers)):
            times[r] += 1
        out.append(times)
    return out


def interval(values: list[float]) -> tuple[float, float]:
    v = sorted(values)
    return v[int(0.025 * len(v))], v[int(0.975 * len(v)) - 1]


# ---------------------------------------------------------------- modèles
def difficulty_state(model: HMM) -> int:
    """L'état « difficulté » : celui qui a le plus de retours en arrière."""
    return max(range(len(model.start)), key=lambda i: sum(v * p for v, p in enumerate(model.emit[i][1])))


def hmm_scores(model: HMM, trial: dict) -> list[float]:
    d = difficulty_state(model)
    return [p[d] for p in model.filter([w["obs"] for w in trial["windows"]])]


def exit_scores(trial: dict, scores: list[float]) -> list[float]:
    """Pour chaque phrase quittée : plus haute P(difficulté) pendant son premier passage."""
    out = []
    for e in trial["exits"]:
        own = [s for w, s in zip(trial["windows"][:e["window"]], scores) if w["sid"] == e["sid"]]
        out.append(max(own, default=0.0))
    return out


def one_fold(trials: list[dict], texts: dict, held_out: list[str]) -> dict:
    """Apprend sur les autres lecteurs, prédit pour ceux-ci."""
    test = [t for t in trials if t["reader"] in held_out]
    train = [t for t in trials if t["reader"] not in held_out]
    seqs = [[w["obs"] for w in t["windows"]] for t in train if t["windows"]]
    fitted = {name: m.fit(seqs, STEPS) for name, m in MODELS.items()}
    sets = {"train": _exit_rows(train, texts, fitted), "test": _exit_rows(test, texts, fitted)}
    inputs = {
        "détecteur": lambda r: [r["détecteur"]],
        **{name: (lambda r, name=name: [r[name]]) for name in MODELS},
        **{f"détecteur + {name}": (lambda r, name=name: [r["détecteur"], r[name]]) for name in MODELS},
        "détecteur, poids réappris": lambda r: r["gaze"],
        "détecteur + termes inconnus": lambda r: [r["détecteur"], r["unknown"]],
        "détecteur + termes (tous lecteurs)": lambda r: [r["détecteur"], r["terms"]],
    }
    ys = [r["y"] for r in sets["train"]]
    weights = {name: logistic([f(r) for r in sets["train"]], ys) for name, f in inputs.items()}
    exits = [{"reader": r["reader"], "y": r["y"], **{n: predict(weights[n], f(r)) for n, f in inputs.items()}}
             for r in sets["test"]]
    peaks = []
    for t in test:
        best = {"détecteur": t["peak"]}
        for name, m in fitted.items():
            own = defaultdict(float)
            for w, s in zip(t["windows"], hmm_scores(m, t)):
                own[w["sid"]] = max(own[w["sid"]], s)
            best[name] = {sid: own.get(sid, 0.0) for sid in t["peak"]}
        for name in MODELS:
            both = f"détecteur + {name}"
            best[both] = {sid: predict(weights[both], [logit(t["peak"][sid]), logit(best[name][sid])]) for sid in t["peak"]}
        peaks.append({"reader": t["reader"], "text": t["text"], "kind": t["kind"], "correct": t["correct"], "best": best})
    return {"exits": exits, "peaks": peaks, "fitted": fitted, "relearned": weights["détecteur, poids réappris"]}


def _exit_rows(trials, texts, fitted) -> list[dict]:
    rows = []
    for t in trials:
        scores = {name: exit_scores(t, hmm_scores(m, t)) for name, m in fitted.items()}
        for k, e in enumerate(t["exits"]):
            terms = texts[t["text"]]["sentences"][e["sid"]]["expert_terms"]
            rows.append({"reader": t["reader"], "y": int(e["returned"]), "détecteur": logit(e["p"]), "terms": terms,
                         "gaze": [e["features"][k] for k in ("f_time", "f_reg", "f_long")],
                         "unknown": terms * (t["kind"] != "expert"), **{n: logit(s[k]) for n, s in scores.items()}})
    return rows


# ---------------------------------------------------------------- termes inconnus
def term_table(trials: list[dict], texts: dict) -> dict:
    """Temps passé / temps attendu (longueur, fréquence, vitesse du lecteur), par lecteur et type de mot."""
    out = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    for t in trials:
        for wid, w in texts[t["text"]]["words"].items():
            cell = out[t["kind"], w["expert_term"]][t["reader"]]
            cell[0] += t["dwell"].get(wid, 0.0)
            cell[1] += t["unit"] * w["cost"]
    return {k: {r: a / b for r, (a, b) in v.items()} for k, v in out.items()}


def term_effect(terms: dict) -> tuple[float, float, float]:
    """De combien un terme de spécialiste ralentit-il EN PLUS les lecteurs d'une autre discipline ?
    (autre - expert) sur les termes, moins (autre - expert) sur les mots ordinaires."""
    readers = sorted(set(terms["autre", True]) | set(terms["expert", True]))

    def mean(cell, times):
        rs = [r for r in terms[cell] if times[r]]
        return sum(times[r] * terms[cell][r] for r in rs) / max(1, sum(times[r] for r in rs))

    def effect(times):
        return (mean(("autre", True), times) - mean(("expert", True), times)) \
            - (mean(("autre", False), times) - mean(("expert", False), times))
    return effect(dict.fromkeys(readers, 1)), *interval([effect(t) for t in draws(readers)])


def mean_with_interval(by_reader_: dict) -> tuple[float, float, float]:
    readers = sorted(by_reader_)
    mean = lambda times: sum(times[r] * by_reader_[r] for r in readers) / max(1, sum(times[r] for r in readers))  # noqa: E731
    return mean(dict.fromkeys(readers, 1)), *interval([mean(t) for t in draws(readers)])


# ---------------------------------------------------------------- rapport
def measure(rows_by_model: dict, readers: list[str]) -> dict:
    """AUC de chaque modèle et écart avec le détecteur, sur les mêmes tirages de lecteurs."""
    samples = draws(readers)
    pairs = {name: Pairs(rows) for name, rows in rows_by_model.items()}
    values = {name: [p.auc(t) for t in samples] for name, p in pairs.items()}
    ref = pairs["détecteur"].auc()
    return {name: {"auc": p.auc(), "ci": interval(values[name]), "gain": p.auc() - ref,
                   "gain_ci": interval([a - b for a, b in zip(values[name], values["détecteur"])])}
            for name, p in pairs.items()}


def table(m: dict, extra: dict | None = None) -> list[str]:
    head = ["Modèle", "AUC", "Écart avec le détecteur", *(["Brier", "Écart de calibration"] if extra else [])]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    f = lambda v: f"{v:.3f}".replace(".", ",")  # noqa: E731
    s = lambda v: f"{v:+.3f}".replace(".", ",")  # noqa: E731
    for name, r in m.items():
        row = [name, f"{f(r['auc'])} [{f(r['ci'][0])} ; {f(r['ci'][1])}]",
               "-" if name == "détecteur" else f"{s(r['gain'])} [{s(r['gain_ci'][0])} ; {s(r['gain_ci'][1])}]"]
        if extra:
            row += [f"{extra[name][0]:.4f}".replace(".", ","), f(extra[name][1])]
        out.append("| " + " | ".join(row) + " |")
    return out


def raw_probability(pairs: list[tuple[float, bool]]) -> list[str]:
    """P telle que ReadFlow l'utilise (sans recalibration), en quittant la phrase pour la première fois."""
    out = ["| P annoncée | Phrases | Relues dans les 10 s |", "|---|---|---|"]
    for lo, hi in ((0, 0.1), (0.1, 0.3), (0.3, 0.5), (0.5, 0.7), (0.7, 0.9), (0.9, 1.01)):
        group = [y for p, y in pairs if lo <= p < hi]
        out.append(f"| {lo} à {min(hi, 1)} | {100 * len(group) / len(pairs):.0f} % | {100 * sum(group) / len(group):.1f} % |"
                   .replace(".", ","))
    high = sum(p >= 0.7 for p, _ in pairs) / len(pairs)
    return [*out, "", f"Seuil d'une première aide (P ≥ 0,70) dépassé par {100 * high:.0f} % des phrases."]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--out", type=Path, default=HERE / "resultats.md")
    a = ap.parse_args()
    texts = load_texts(a.data)
    with ProcessPoolExecutor(WORKERS) as pool:
        trials = [t for ts in pool.map(partial(read_reader, texts), by_reader(a.data)) for t in ts]
        readers = sorted({t["reader"] for t in trials})
        results = list(pool.map(partial(one_fold, trials, texts), folds(readers, FOLDS)))
    exits = [e for r in results for e in r["exits"]]
    peaks = [p for r in results for p in r["peaks"]]
    names = ["détecteur", *MODELS, *(f"détecteur + {n}" for n in MODELS)]
    texted = [n for n in exits[0] if n.startswith("détecteur + termes")]
    free = "détecteur, poids réappris"

    one = measure({n: [("tout", e["reader"], e[n], e["y"]) for e in exits] for n in [*names, *texted, free]}, readers)
    quality = {n: (brier([(e[n], e["y"]) for e in exits]), calibration_error([(e[n], e["y"]) for e in exits]))
               for n in [*names, *texted, free]}
    two = measure({n: [((p["text"], sid), p["reader"], score, int(p["kind"] == "autre"))
                       for p in peaks if p["kind"] != "débutant" for sid, score in p["best"][n].items()
                       if texts[p["text"]]["sentences"][sid]["expert_terms"]] for n in names}, readers)
    three = measure({n: [(p["text"], p["reader"], sum(p["best"][n].values()) / len(p["best"][n]), int(p["correct"] <= 1))
                         for p in peaks if p["correct"] in (0, 1, 3) and p["best"][n]] for n in names}, readers)
    both = names[3:]
    wins = [n for n in both if all(m[n]["gain"] >= MIN_GAIN and m[n]["gain_ci"][0] > 0 for m in (one, two))]
    rate = sum(e["y"] for e in exits) / len(exits)
    by_kind = term_table(trials, texts)
    terms = {k: mean_with_interval(v) for k, v in by_kind.items()}
    extra, low, high = term_effect(by_kind)
    learned = [sum(r["relearned"][i] for r in results) / len(results) for i in range(4)]

    f = lambda v: f"{v:.2f}".replace(".", ",")  # noqa: E731
    lines = ["# Résultats (écrits par comparer.py, ne pas modifier à la main)", "",
             f"{len(trials)} lectures, {len(readers)} lecteurs, {sum(len(t['windows']) for t in trials)} fenêtres, "
             f"{len(exits)} phrases quittées dont {100 * rate:.0f} % relues dans les 10 s.", "",
             "## Cible 1 : le lecteur va-t-il revenir sur la phrase ?", "", *table({n: one[n] for n in names}, quality), "",
             f"Brier de référence (toujours annoncer la fréquence moyenne) : {rate * (1 - rate):.4f}".replace(".", ",") + ".", "",
             "## Cible 2 : même phrase, lecteur d'une autre discipline ou expert ?", "", *table(two), "",
             "## Cible 3 : même texte, mal compris ou bien compris ?", "", *table(three), "",
             "## Décision", "",
             f"Règle fixée avant : au moins {f(MIN_GAIN)} d'AUC en plus, intervalle au-dessus de 0, sur les cibles 1 et 2. "
             + (f"**Remplie par : {', '.join(wins)}.**" if wins else "**Non remplie : le HMM n'entre pas dans ReadFlow.**"), "",
             "## Un terme de spécialiste ralentit-il plus que prévu ?", "",
             "Temps passé sur le mot divisé par le temps attendu (longueur, fréquence, vitesse du lecteur) :", "",
             "| Lecteur | Mots ordinaires | Termes de spécialiste |", "|---|---|---|"]
    for kind in ("expert", "débutant", "autre"):
        cells = [f"{f(m)} [{f(lo)} ; {f(hi)}]" for m, lo, hi in (terms[kind, False], terms[kind, True])]
        lines.append(f"| {kind} | " + " | ".join(cells) + " |")
    lines += ["", f"Ralentissement propre aux termes chez les lecteurs d'une autre discipline : +{f(extra)} [{f(low)} ; {f(high)}] "
              "(écart autre - expert sur les termes, moins le même écart sur les mots ordinaires).",
              "", "Ajouter le nombre de termes au détecteur, pour la cible 1 :", "",
              *table({n: one[n] for n in ["détecteur", *texted]}, quality), "",
              "## Exploratoire (hors protocole) : nos poids de départ sont-ils bons ?", "",
              *table({n: one[n] for n in ["détecteur", free]}, quality), "",
              f"Poids réappris sur la cible 1 (temps, retours, fixations longues) : {', '.join(f(v) for v in learned[1:])} "
              "(ReadFlow : 1,50, 0,90, 0,60).", "",
              "## Exploratoire : que vaut la probabilité P de ReadFlow sur de vrais regards ?", "",
              *raw_probability([(e["p"], e["returned"]) for t in trials for e in t["exits"]]), "",
              "## Ce que les HMM ont appris (1er groupe)", ""]
    for name, m in results[0]["fitted"].items():
        d = difficulty_state(m)
        for i in range(len(m.start)):
            e = m.emit[i]
            lines.append(f"- {name}, état {i}{' (difficulté)' if i == d else ''} : reste {f(m.trans[i][i])} ; avancée "
                         f"{'/'.join(f(x) for x in e[0])} ; retours {'/'.join(f(x) for x in e[1])} ; fixation longue {f(e[2][1])}")
    a.out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
