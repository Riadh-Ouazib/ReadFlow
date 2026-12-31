"""PoTeC -> format de ReadFlow : textes, mouvements du regard, fenêtres et cibles.

    data/potec/scanpaths/        une lecture par fichier : les fixations dans l'ordre
    data/potec/word_features/    un texte par fichier : mots, phrases, termes de spécialiste

Une lecture devient :
    windows : [{sid, obs}]        une observation du HMM par fenêtre
    exits   : [{sid, …}]          état des modèles quand le lecteur quitte la phrase pour la 1re fois (cible 1)
    peak    : {sid: P la plus haute sur toute la lecture}                                    (cibles 2 et 3)
"""
import csv
import math
from collections import Counter, defaultdict
from pathlib import Path

from server.difficulty import ReaderState
from server.document import word_cost
from server.profile import default_detector

WINDOW_MS = 2500                 # comme server/request_model.py
MIN_WINDOW_FIX = 2
LEFT_AFTER = 3                   # fixations de suite ailleurs : la phrase est quittée
RETURN_MS, RETURN_FIX = 10_000, 3
MIN_FIX, MIN_SEEN = 3, 1 / 3     # phrase vraiment lue
SHAPE = (4, 3, 2)                # valeurs possibles de chaque indice du HMM


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def load_texts(folder: Path) -> dict[str, dict]:
    """Chaque texte au format des documents ReadFlow. La ligne d'un mot vient des fixations (la plus fréquente)."""
    lines: dict = defaultdict(Counter)
    for path in sorted((folder / "scanpaths").glob("*.tsv")):
        for r in _rows(path):
            if r["word_index_in_text"].isdigit() and r["line"].isdigit():
                lines[r["text_id"], int(r["word_index_in_text"])][int(r["line"])] += 1
    docs = {}
    for path in sorted((folder / "word_features").glob("word_features_*.tsv")):
        tid = path.stem.rsplit("_", 1)[1]
        doc = {"id": tid, "display": "texte", "words": {}, "sentences": {}, "paragraphs": {"p0": {"sentences": []}}}
        line = 1
        for i, r in enumerate(_rows(path)):
            sid = f"s{int(r['sent_index_in_text']) - 1}"
            n, zipf, cost = word_cost(r["word_with_punct"], "de")
            seen = lines.get((tid, i + 1))
            line = max(line, seen.most_common(1)[0][0]) if seen else line
            term = r["is_expert_technical_term"] == "1"
            doc["words"][f"w{i}"] = {"text": r["word_with_punct"], "sent": sid, "para": "p0", "idx": i, "len": n,
                                     "zipf": zipf, "cost": cost, "line": line, "expert_term": term}
            s = doc["sentences"].setdefault(sid, {"text": "", "para": "p0", "words": [], "expert_terms": 0,
                                                  "idx": len(doc["sentences"])})
            s["words"].append(f"w{i}")
            s["expert_terms"] += term
        doc["paragraphs"]["p0"]["sentences"] = list(doc["sentences"])
        by_line = defaultdict(list)
        for w in doc["words"].values():
            by_line[w["line"]].append(w)
        for ws in by_line.values():
            for pos, w in enumerate(ws):
                w.update(pos=pos, n=len(ws))
        docs[tid] = doc
    return docs


def moves(doc: dict, idxs: list[int]) -> list[str]:
    """Type de chaque mouvement : traduction de classifyMove (web/gaze.js)."""
    out, last = [], None
    for i in idxs:
        w = doc["words"][f"w{i}"]
        if last is None:
            move = "first"
        elif w["line"] == last["line"] + 1 and last["pos"] >= last["n"] - 3 and w["pos"] <= 3:
            move = "sweep"
        elif w["line"] != last["line"]:
            move = "forward" if w["line"] > last["line"] else "regression"
        elif w["idx"] == last["idx"]:
            move = "refix"
        elif w["idx"] > last["idx"]:
            move = "forward"
        else:
            move = "corrective" if out[-1] == "sweep" and last["idx"] - w["idx"] <= 3 else "regression"
        out.append(move)
        last = w
    return out


def observe(w: dict, unit: float) -> tuple[int, int, int]:
    """Une fenêtre -> trois valeurs : avancée (0 nulle … 3 rapide), retours en arrière (0 à 2), fixation longue."""
    ahead = w["new_cost"] * unit / w["ms"]
    back = w["reg"] / w["fix"]
    return (0 if ahead < 0.15 else 1 if ahead < 0.6 else 2 if ahead < 1.2 else 3,
            0 if not back else 1 if back <= 0.2 else 2, int(w["long"] > 0))


def read_trial(doc: dict, fixations: list[tuple[int, float]], reading: dict | None = None) -> dict:
    """Une lecture, passée dans le vrai ReaderState. fixations : [(rang du mot, durée en ms)]"""
    detector = {**default_detector(), "w_term": 0.0, "w_complex": 0.0}          # le regard seul
    state = ReaderState(doc, reading=reading)
    windows, exits, peak = [], [], defaultdict(float)
    current, seen, left = None, set(), set()
    away = Counter()
    clock, visits = 0.0, []                                   # (heure, phrase) de chaque fixation

    def close():
        nonlocal current
        if current and current["fix"] >= MIN_WINDOW_FIX:
            windows.append({"sid": current["sid"], "obs": observe(current, state.baseline_ms_per_unit)})
        current = None

    for (i, ms), move in zip(fixations, moves(doc, [i for i, _ in fixations])):
        wid, word = f"w{i}", doc["words"][f"w{i}"]
        sid = word["sent"]
        long_ms = max(400, 2 * state.median_fix)
        state.on_fixation(wid, ms, move)
        p = state.score(sid, detector)[0]
        peak[sid] = max(peak[sid], p)
        clock += ms
        visits.append((clock, sid))
        if current and (current["sid"] != sid or current["ms"] >= WINDOW_MS):
            close()
        current = current or {"sid": sid, "ms": 0.0, "fix": 0, "reg": 0, "long": 0, "new_cost": 0.0}
        current["ms"] += ms
        current["fix"] += 1
        current["reg"] += move == "regression"
        current["long"] += ms > long_ms
        if wid not in seen:
            seen.add(wid)
            current["new_cost"] += word["cost"]
        # Phrases que le regard vient de quitter vers l'avant
        for other in list(state.stats):
            if other == sid:
                away[other] = 0
                continue
            away[other] += 1
            st = state.stats[other]
            if away[other] != LEFT_AFTER or other in left or doc["sentences"][other]["idx"] > doc["sentences"][sid]["idx"]:
                continue
            if st.n_fix >= MIN_FIX and len(st.words_fixed) >= MIN_SEEN * len(doc["sentences"][other]["words"]):
                left.add(other)
                exits.append({"sid": other, "p": state.score(other, detector)[0], "features": state.features(other),
                              "t": clock, "window": len(windows)})
    close()
    for e in exits:
        n = sum(1 for t, s in visits if s == e["sid"] and e["t"] < t <= e["t"] + RETURN_MS)
        e["returned"] = n >= RETURN_FIX
    dwell = {wid: ms for st in state.stats.values() for wid, ms in st.word_dwell.items()}
    return {"windows": windows, "exits": exits, "peak": dict(peak), "dwell": dwell, "speed": state.measured_speed(),
            "unit": state.baseline_ms_per_unit}


def _kind(r: dict) -> str:
    """expert = avancé dans la discipline du texte ; débutant = même discipline ; autre = l'autre discipline."""
    if r["reader_discipline_numeric"] != r["text_domain_numeric"]:
        return "autre"
    return "expert" if r["level_of_studies_numeric"] == "1" else "débutant"


def trials_of(paths: list[Path]) -> list[dict]:
    """Les lectures d'une personne dans l'ordre, avec leurs fixations [(rang du mot, durée en ms)]."""
    trials = sorted((_rows(p) for p in paths), key=lambda rows: int(rows[0]["trial"]))
    return [{"reader": rows[0]["reader_id"], "text": rows[0]["text_id"], "first": rows[0],
             "fix": [(int(r["word_index_in_text"]) - 1, float(r["fixation_duration"])) for r in rows
                     if r["word_index_in_text"].isdigit()]} for rows in trials]


def read_reader(texts: dict, paths: list[Path]) -> list[dict]:
    """Toutes les lectures d'une personne, dans l'ordre où elle les a faites : sa vitesse passe d'un texte à
    l'autre, comme dans son profil ReadFlow."""
    out, speeds = [], []
    for t in trials_of(paths):
        first, fix = t["first"], t["fix"]
        reading = {k: sum(s[k] for s in speeds) / len(speeds) for k in ("ms_per_unit", "fix_ms")} if speeds else None
        trial = read_trial(texts[first["text_id"]], fix, reading)
        if trial["speed"]:
            speeds.append(trial["speed"])
        right = [first[f"acc_tq_{k}"] for k in (1, 2, 3)]
        out.append({"reader": first["reader_id"], "text": first["text_id"], "kind": _kind(first), **trial,
                    "correct": sum(int(float(x)) for x in right) if all(_number(x) for x in right) else None})
    return out


def _number(x: str) -> bool:
    try:
        return not math.isnan(float(x))
    except ValueError:
        return False


def by_reader(folder: Path) -> list[list[Path]]:
    groups = defaultdict(list)
    for p in sorted((folder / "scanpaths").glob("*.tsv")):
        groups[p.name.split("_")[0]].append(p)
    return list(groups.values())


def read_trials(folder: Path) -> list[dict]:
    texts = load_texts(folder)
    return [t for paths in by_reader(folder) for t in read_reader(texts, paths)]
