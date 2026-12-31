"""Analyse des journaux de séances (logs/*.jsonl) pour l'évaluation par couches.

    .venv/bin/python tools/analyze.py              # tableau par séance + moyennes par condition
    .venv/bin/python tools/analyze.py --csv results/sessions.csv

Mesures (Paramythis et al. 2010 : on évalue chaque couche séparément) :
  - collecte      : % de fixations attribuées à un mot, confiance de ligne, erreur de calibration
  - détection     : précision / rappel des offres par rapport aux phrases que le lecteur
                    a lui-même marquées comme difficiles (étiquetage a posteriori)
  - décision      : offres, taux d'acceptation, refus, ignorées, demandes manuelles
  - aide          : aides efficaces (le lecteur repart sans revenir sur la phrase), notes 👍/👎
  - effet global  : durée, score au quiz, NASA-TLX (charge), SUS (utilisabilité), gêne due au système

Chaque participant lit dans les trois conditions : on compare chacun à lui-même (différence moyenne et
intervalle à 95 %, fonction paired), pas les moyennes de deux groupes.

Les moyennes par condition ne prennent que les séances d'évaluation (textes de démonstration). Les
séances d'étude (cours) sont comptées à part, avec les réponses aux questions de révision.
"""
import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

COLUMNS = ["fichier", "participant", "document", "condition", "duree_s", "progression",
           "fixations", "pct_attribuees", "conf_ligne", "calib_err_px",
           "offres", "acceptees", "refusees", "ignorees", "manuelles", "taux_accept",
           "efficaces", "inefficaces", "utile_oui", "utile_non",
           "precision", "rappel", "quiz", "tlx", "sus",
           "usage", "cours", "affichage", "regard", "marques", "latence_indice_ms", "non_vues",
           "deux_boutons", "survols", "survols_acceptes", "gene"]

# Quantile à 97,5 % de la loi de Student, de 1 à 30 degrés de liberté (au-delà : 1,96)
T975 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
        2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042]


def analyze(path: Path) -> dict | None:
    ev = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
    if not ev or ev[0]["event"] != "start":
        return None
    start = ev[0]
    by = defaultdict(list)
    for e in ev:
        by[e["event"]].append(e)
    fx = by["fixation"]
    resp = [e["action"] for e in by["response"] if e.get("seen", True)]     # offre restée hors écran : à part
    latency = [e["latency_ms"] for e in by["hint_shown"] if e.get("latency_ms") is not None]
    q = by["questionnaire"][-1] if by["questionnaire"] else {}
    # Moyenne recalculée : les anciens journaux y mettaient notre question sur la gêne, absente en contrôle.
    nasa = [v for k, v in (q.get("tlx") or {}).items() if k != "interruption"]
    offered = set(q.get("offered_sentences", [])) or {e["target"]["sent_id"] for e in by["offer"]}
    labels = set(q.get("difficult_sentences", []))
    hits = len(offered & labels)
    confs = [e["conf"] for e in fx if e.get("conf") is not None]
    end_t = (by["end"][-1]["t"] if by["end"] else ev[-1]["t"])
    n_off = len(by["offer"])

    def ratio(a, b):
        return round(a / b, 3) if b else None
    return {
        "fichier": path.name,
        "participant": start.get("user") or path.name.split("_")[0],
        "document": start.get("doc"), "condition": start.get("mode"),
        "duree_s": q.get("duration_s") or round(end_t - start["t"], 1),
        "progression": by["end"][-1].get("progress") if by["end"] else None,
        "fixations": len(fx),
        "pct_attribuees": ratio(sum(1 for e in fx if e.get("word_id")), len(fx)),
        "conf_ligne": round(statistics.mean(confs), 3) if confs else None,
        "calib_err_px": by["calibration"][-1].get("residual_px") if by["calibration"] else None,
        "offres": n_off, "acceptees": resp.count("accept"), "refusees": resp.count("reject"),
        "ignorees": resp.count("ignore"), "manuelles": len(by["manual_request"]),
        "taux_accept": ratio(resp.count("accept"), n_off),
        "efficaces": sum(1 for e in by["resolution"] if e["resolved"]),
        "inefficaces": sum(1 for e in by["resolution"] if not e["resolved"]),
        "utile_oui": sum(1 for e in by["rating"] if e.get("useful") is True),
        "utile_non": sum(1 for e in by["rating"] if e.get("useful") is False),
        "precision": ratio(hits, len(offered)) if labels else None,
        "rappel": ratio(hits, len(labels)) if labels else None,
        "quiz": q.get("quiz_score"), "sus": q.get("sus_score"),
        "tlx": round(statistics.mean(nasa), 1) if nasa else None, "gene": (q.get("tlx") or {}).get("interruption"),
        "usage": start.get("usage", "evaluation"), "cours": start.get("course"),
        "affichage": start.get("display", "texte"), "regard": start.get("gaze_source"),
        "marques": sum(1 if e["on"] else -1 for e in by["mark"]),
        "latence_indice_ms": round(statistics.median(latency)) if latency else None,
        "non_vues": sum(1 for e in by["response"] if e.get("seen") is False),
        "deux_boutons": sum(1 for e in by["offer"] if e.get("other")),
        "survols": len(skim := [e["action"] for e in by["prompt_response"] if e["kind"] == "survol"]),
        "survols_acceptes": skim.count("accept"),
    }


def paired(rows, column: str, a: str, b: str) -> dict | None:
    """Condition a moins condition b, chaque participant comparé à lui-même : différence moyenne (diff),
    intervalle de Student à 95 % (low, high), taille d'effet dz = moyenne / écart-type des différences.
    Un participant à qui il manque une des deux valeurs ne compte pas. None avec moins de deux paires."""
    values = defaultdict(list)
    for r in rows:
        if r["usage"] == "evaluation" and r[column] is not None:
            values[r["participant"], r["condition"]].append(r[column])
    diffs = [statistics.mean(values[who, a]) - statistics.mean(values[who, b])
             for who in sorted({who for who, _ in values}) if (who, a) in values and (who, b) in values]
    if len(diffs) < 2:
        return None
    mean, sd = statistics.mean(diffs), statistics.stdev(diffs)
    half = (T975[len(diffs) - 2] if len(diffs) <= 31 else 1.96) * sd / len(diffs) ** 0.5
    return {"n": len(diffs), "diff": mean, "low": mean - half, "high": mean + half, "dz": mean / sd if sd else None}


def by_situation(paths) -> dict[str, dict[str, int]]:
    """Offres, acceptations et aides efficaces par situation. Avec deux boutons, la situation est celle que
    le lecteur a choisie."""
    out = defaultdict(lambda: {"offres": 0, "acceptees": 0, "efficaces": 0})
    for path in paths:
        ev = [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]
        chosen = {e["help_id"]: e["situation"] for e in ev if e["event"] == "response" and e.get("situation")}
        for e in ev:
            if e["event"] == "offer" and e.get("situation"):
                out[chosen.get(e["help_id"], e["situation"])]["offres"] += 1
            elif e["event"] == "response" and e.get("situation"):
                out[e["situation"]]["acceptees"] += e["action"] == "accept"
            elif e["event"] == "resolution" and e.get("situation"):
                out[e["situation"]]["efficaces"] += bool(e["resolved"])
    return dict(out)


def review_progress(paths) -> dict[int, tuple[int, int]]:
    """Révisions : pour le 1er, 2e, 3e... essai sur un même point, (réponses justes, réponses)."""
    tries, out = defaultdict(int), {}
    for path in sorted(paths):
        for line in path.open(encoding="utf-8"):
            e = json.loads(line) if line.strip() else {}
            if e.get("event") == "review_answer":
                tries[e["id"]] += 1
                right, total = out.get(tries[e["id"]], (0, 0))
                out[tries[e["id"]]] = (right + bool(e["correct"]), total + 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", default=str(ROOT / "logs"))
    ap.add_argument("--csv", default=None)
    a = ap.parse_args()
    rows = [r for p in sorted(Path(a.logs).glob("*.jsonl")) if (r := analyze(p))]
    if not rows:
        sys.exit("Aucun journal trouvé.")
    if a.csv:
        out = Path(a.csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            w.writerows(rows)
        print(f"{len(rows)} séances -> {out}")

    short = ["participant", "document", "condition", "duree_s", "offres", "taux_accept",
             "manuelles", "precision", "rappel", "quiz", "tlx", "sus"]
    fmt = lambda v: "-" if v is None else (f"{v:.2f}" if isinstance(v, float) else str(v))  # noqa: E731
    print("\n" + " | ".join(short))
    for r in rows:
        print(" | ".join(fmt(r[c]) for c in short))

    print("\nMoyennes par condition (évaluation) :")
    for cond in ("adaptatif", "manuel", "controle"):
        rs = [r for r in rows if r["condition"] == cond and r["usage"] == "evaluation"]
        if not rs:
            continue
        parts = []
        for c in ("duree_s", "offres", "taux_accept", "manuelles", "precision", "rappel", "quiz", "tlx", "sus", "gene"):
            vals = [r[c] for r in rs if r[c] is not None]
            parts.append(f"{c}={statistics.mean(vals):.2f}" if vals else f"{c}=-")
        print(f"  {cond:10} (n={len(rs)}) " + "  ".join(parts))

    compared = [(a_, b_, c, d) for a_, b_ in (("adaptatif", "manuel"), ("adaptatif", "controle"), ("manuel", "controle"))
                for c in ("quiz", "tlx", "duree_s", "sus", "gene") if (d := paired(rows, c, a_, b_))]
    if compared:
        print("\nChaque participant comparé à lui-même (différence moyenne [intervalle à 95 %]) :")
    for a_, b_, c, d in compared:
        size = "" if d["dz"] is None else f"  dz={d['dz']:+.2f}"
        print(f"  {a_} - {b_}, {c:8} {d['diff']:+.2f} [{d['low']:+.2f} ; {d['high']:+.2f}]{size}  (n={d['n']})")

    situations = by_situation(sorted(Path(a.logs).glob("*.jsonl")))
    if situations:
        print("\nAides proposées par situation :")
        for name, n in sorted(situations.items(), key=lambda x: -x[1]["offres"]):
            print(f"  {name:8} {n['offres']} proposée(s), {n['acceptees']} acceptée(s), {n['efficaces']} efficace(s)")

    study = [r for r in rows if r["usage"] == "cours"]
    if study:
        print(f"\nSéances d'étude : {len(study)}, {sum(r['duree_s'] for r in study) / 60:.0f} min, "
              f"{sum(r['marques'] for r in study)} passages marqués, {sum(r['manuelles'] for r in study)} aides demandées")
    for n, (right, total) in sorted(review_progress(Path(a.logs).glob("*_revision_*.jsonl")).items()):
        print(f"  révision, essai {n} sur un même point : {right} juste(s) sur {total}")


if __name__ == "__main__":
    main()
