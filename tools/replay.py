"""Rejouer une séance enregistrée, phrase par phrase, avec les mêmes réglages ou avec d'autres.

    # ce que le système a calculé et ce qui s'est passé
    .venv/bin/python tools/replay.py logs/riadh_article_attention_adaptatif_20270118-101500.jsonl

    # et si le temps comptait moins ?
    .venv/bin/python tools/replay.py logs/xxx.jsonl --set w_time=1.0

    # qualité de la détection sur toutes les séances où le lecteur a marqué les phrases difficiles
    .venv/bin/python tools/replay.py logs/*.jsonl --score [--set w_reg=1.2]

Pourquoi : une séance avec un vrai lecteur coûte cher. Le journal garde chaque fixation, donc on peut
comparer deux réglages (ou deux modèles) sur EXACTEMENT la même lecture, sans refaire venir personne.
Limite : on rejoue le regard, pas les réactions. Si un autre réglage avait proposé une aide ailleurs, le
lecteur aurait peut-être lu autrement. On juge donc la DÉTECTION (P), pas l'effet des aides.

Le rejeu part du profil enregistré au début de la séance ; les corrections faites pendant la séance ne sont
pas rejouées (elles sont petites : pas d'apprentissage 0,05).
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from server.difficulty import ReaderState  # noqa: E402
from server.profile import Profile  # noqa: E402
from server.situation import diagnose  # noqa: E402
from tools.metrics import detection, reliability, show  # noqa: E402

THRESHOLD = 0.70                    # P nécessaire au départ pour l'aide conseillée (0,42 / 0,60)
MIN_FIX, MIN_SEEN = 3, 1 / 3        # en dessous, la phrase n'a pas vraiment été lue
OUTCOMES = {"accept": "aide acceptée", "reject": "aide refusée", "ignore": "aide ignorée"}


def read_log(path) -> list[dict]:
    """Événements d'un journal ; une dernière ligne coupée (arrêt brutal) est ignorée."""
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _start(events, doc, changes):
    """État du lecteur au début de la séance : profil et vitesse enregistrés, réglages éventuellement changés."""
    start = events[0]
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "x.json").write_text(json.dumps(start.get("profile", {})), encoding="utf-8")
        profile = Profile("x", Path(tmp), course=start.get("course"))
    unknown = set(changes or {}) - set(profile.detector)
    if unknown:
        raise ValueError(f"réglage inconnu : {', '.join(sorted(unknown))} (possibles : {', '.join(profile.detector)})")
    speed = profile.data["reading"].get(f"{start.get('gaze_source')}/{start.get('display', 'texte')}")
    state = ReaderState(doc, reading=speed, knows=profile.knows, level=profile.level)
    return state, {**profile.detector, **(changes or {})}


def _run(events, doc, changes=None):
    state, detector = _start(events, doc, changes)
    steps = []
    for e in events:
        if e["event"] == "page":
            state.current_sent = None
        elif e["event"] == "offer":
            state.difficult.add(e["target"]["sent_id"])
        elif e["event"] == "fixation" and e.get("word_id"):
            sid = state.on_fixation(e["word_id"], e["dur"], e.get("move"), cont=bool(e.get("cont")))
            if sid:
                p, features = state.score(sid, detector)
                steps.append({"t": e["t"], "sid": sid, "p": p, "features": features,
                              "situation": diagnose(state, sid)["name"]})
    return state, steps


def replay(events, doc, changes=None) -> list[dict]:
    """Une ligne par fixation : probabilité de blocage, indices et situation à cet instant."""
    return _run(events, doc, changes)[1]


def _labels(events) -> set | None:
    """Phrases que le lecteur a marquées comme difficiles à la fin (None : il n'a pas fait l'étiquetage)."""
    done = [e for e in events if e["event"] == "questionnaire"]
    return set(done[-1].get("difficult_sentences", [])) if done else None


def sentences(events, doc, changes=None) -> list[dict]:
    """Une ligne par phrase vraiment lue : P la plus haute, situation à ce moment, et ce qui s'est passé."""
    state, steps = _run(events, doc, changes)
    happened: dict[str, list] = {}
    offered = {}
    for e in events:
        if e["event"] == "offer":
            offered[e["help_id"]] = e["target"]["sent_id"]
        elif e["event"] == "response" and e.get("help_id") in offered:
            happened.setdefault(offered[e["help_id"]], []).append(OUTCOMES[e["action"]])
        elif e["event"] == "manual_request":
            sid = (e.get("target") or {}).get("sent_id") or e.get("sent_id")
            happened.setdefault(sid, []).append("aide demandée")
        elif e["event"] == "mark" and e.get("on"):
            happened.setdefault(e.get("sent_id"), []).append("à revoir")
    for sid in _labels(events) or ():
        happened.setdefault(sid, []).append("marquée difficile")
    best = {}
    for x in steps:
        if x["sid"] not in best or x["p"] > best[x["sid"]]["p"]:
            best[x["sid"]] = x
    out = []
    for sid, x in best.items():
        st, n = state.stats[sid], len(doc["sentences"][sid]["words"])
        if st.n_fix >= MIN_FIX and len(st.words_fixed) >= MIN_SEEN * n:
            out.append({"sid": sid, "p": x["p"], "situation": x["situation"], "features": x["features"],
                        "happened": happened.get(sid, []), "text": doc["sentences"][sid]["text"]})
    return out


def labelled_pairs(events, doc, changes=None) -> list[tuple[float, int]]:
    """(P la plus haute, marquée difficile ?) par phrase lue. Vide si le lecteur n'a rien étiqueté : une
    phrase non marquée ne vaut « facile » que si le lecteur a vraiment relu le texte pour le dire."""
    labels = _labels(events)
    if not labels:
        return []
    return [(r["p"], int(r["sid"] in labels)) for r in sentences(events, doc, changes)]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--set", action="append", default=[], metavar="NOM=VALEUR", help="changer un poids du détecteur")
    ap.add_argument("--score", action="store_true", help="mesurer la détection contre l'étiquetage des lecteurs")
    a = ap.parse_args()
    changes = {k: float(v) for k, v in (x.split("=", 1) for x in a.set)}
    from server.main import open_document          # ici seulement : charge toute l'application

    pairs, used = [], 0
    for path in a.logs:
        events = read_log(path)
        if not events or events[0].get("event") != "start":
            continue
        doc = open_document(events[0]["doc"])
        if doc is None:
            print(f"{Path(path).name} : document « {events[0]['doc']} » introuvable, séance ignorée")
            continue
        if a.score:
            new = labelled_pairs(events, doc, changes)
            pairs, used = pairs + new, used + bool(new)
            continue
        print(f"\n{Path(path).name}")
        for r in sentences(events, doc, changes):
            print(f"  {r['sid']:>5}  P max {r['p']:.2f}  {r['situation']:8} {', '.join(r['happened']) or '-':32} {r['text'][:70]}")
    if a.score:
        print(f"{used} séance(s) avec étiquetage. Seuil P ≥ {THRESHOLD}")
        print(show(detection(pairs, THRESHOLD)))
        for r in reliability(pairs, 5):
            print(f"  annoncé {r['said']:.2f}  observé {r['real']:.2f}  (n = {r['n']})")


if __name__ == "__main__":
    main()
