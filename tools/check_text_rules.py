"""Les règles qui analysent le texte sont-elles d'accord avec un lecteur humain ?

    .venv/bin/python tools/check_text_rules.py                      # règles contre etiquettes_claude.csv
    .venv/bin/python tools/check_text_rules.py mon_fichier.csv      # règles contre mes étiquettes
    .venv/bin/python tools/check_text_rules.py --accord a.csv b.csv # accord entre deux personnes (kappa)
    ... --erreurs                                                   # montre les phrases en désaccord

Précision : quand la règle signale quelque chose, a-t-elle raison ? Rappel : combien en trouve-t-elle ?
Consignes d'étiquetage : evaluation/etiquetage/README.md.
"""
import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from server.document import load_document  # noqa: E402
from server.text_analysis import hard_terms, singular  # noqa: E402

FOLDER = ROOT / "evaluation" / "etiquetage"
FLAGS = {"complexe": "complex", "lien": "link", "formule": "formula"}


def read(path: str) -> list[dict]:
    p = Path(path) if Path(path).is_file() else FOLDER / path
    with p.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    if not any(r["complexe"] or r["lien"] or r["termes_debutant"] for r in rows):
        sys.exit(f"{p.name} n'est pas encore rempli.")
    return rows


def human_terms(row: dict, level: str) -> set[str]:
    names = ("termes_debutant", "termes_tous") if level == "debutant" else ("termes_tous",)
    return {singular(t.lower()) for n in names for t in row[n].replace(",", " ").split()}


def scores(pairs: list[tuple[bool, bool]]) -> dict:
    """pairs : (attendu, trouvé)."""
    tp = sum(a and b for a, b in pairs)
    found, expected = sum(b for _, b in pairs), sum(a for a, _ in pairs)
    p, r = tp / found if found else 0.0, tp / expected if expected else 0.0
    return {"attendus": expected, "trouvés": found, "précision": p, "rappel": r, "f1": 2 * p * r / (p + r) if p + r else 0.0}


def kappa(pairs: list[tuple[bool, bool]]) -> float:
    n = len(pairs)
    same = sum(a == b for a, b in pairs) / n
    pa, pb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    chance = pa * pb + (1 - pa) * (1 - pb)
    return 1.0 if chance == 1 else (same - chance) / (1 - chance)


def line(name: str, s: dict) -> str:
    return (f"{name:28} attendus {s['attendus']:3}  trouvés {s['trouvés']:3}  précision {s['précision']:.0%}  "
            f"rappel {s['rappel']:.0%}  F1 {s['f1']:.2f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("fichier", nargs="?", default="etiquettes_claude.csv")
    ap.add_argument("--accord", nargs=2, metavar="CSV")
    ap.add_argument("--erreurs", action="store_true")
    a = ap.parse_args()
    if a.accord:
        one, two = (read(f) for f in a.accord)
        for name in FLAGS:
            print(f"{name:10} kappa = {kappa([(x[name] == '1', y[name] == '1') for x, y in zip(one, two)]):.2f}")
        for level in ("debutant", "avance"):
            both = [(bool(human_terms(x, level)), bool(human_terms(y, level))) for x, y in zip(one, two)]
            print(f"terme ({level}) kappa = {kappa(both):.2f}  (« la phrase contient-elle un terme à expliquer ? »)")
        return
    rows = read(a.fichier)
    docs = {r["document"]: load_document(ROOT / "documents" / f"{r['document']}.md") for r in rows}
    print(f"{len(rows)} phrases, étiquettes : {a.fichier}\n")
    for level in ("debutant", "avance"):
        pairs, wrong = [], []
        for r in rows:
            want = human_terms(r, level)
            got = {singular(t) for t, _, _ in hard_terms(docs[r["document"]], r["phrase"], level, lambda t: False)}
            pairs += [(t in want, t in got) for t in want | got]
            if want != got:
                wrong.append(f"   {r['n']:>2} manqués {sorted(want - got)}  en trop {sorted(got - want)}")
        print(line(f"termes, niveau {level}", scores(pairs)))
        if a.erreurs:
            print("\n".join(wrong))
    for name, key in FLAGS.items():
        got = [(r[name] == "1", docs[r["document"]]["sentences"][r["phrase"]]["info"][key]) for r in rows]
        print(line(name, scores(got)))
        if a.erreurs:
            print("\n".join(f"   {r['n']:>2} {'manquée' if x else 'en trop'} : {r['texte'][:110]}" for r, (x, y) in zip(rows, got) if x != y))


if __name__ == "__main__":
    main()
