"""Lecteurs simulés : comparer des politiques d'aide AVANT de faire passer des participants
(état de l'art, priorité 17 ; idée du « simulated user » de Langerak et al. 2022).

    .venv/bin/python tools/simulate.py              # 30 lecteurs × 4 séances
    .venv/bin/python tools/simulate.py --readers 50 --sessions 6

Chaque lecteur simulé a :
  - une vitesse propre et du bruit sur ses durées de fixation ;
  - des phrases réellement difficiles pour lui (plus probables si la phrase contient
    des mots longs et rares) : il les relit et bute sur le mot le plus difficile ;
  - des types d'aide qu'il aime (il les accepte souvent) et d'autres qu'il refuse ;
  - parfois, il demande une aide lui-même quand une difficulté n'a pas été repérée.

Politiques comparées :
  - "adaptatif" : le système complet (boucle courte + boucle longue) ;
  - "fixe"      : même boucle courte, mais le profil n'apprend RIEN (réglages initiaux).

Mesures par séance : précision (offres faites sur une vraie difficulté), rappel
(difficultés couvertes par une offre), taux d'acceptation, interruptions inutiles.
Aucun appel au LLM (mode mock), aucun matériel.
"""
import argparse
import asyncio
import copy
import os
import random
import statistics
import sys
import tempfile
from pathlib import Path

os.environ["READFLOW_LLM"] = "mock"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.document import load_document  # noqa: E402
from server.profile import KINDS  # noqa: E402
from server.session import Session  # noqa: E402

DOCS = [load_document(p) for p in sorted((ROOT / "documents").glob("*.md"))]


class SimReader:
    def __init__(self, rng: random.Random):
        self.rng = rng
        self.speed = rng.uniform(170, 300)              # ms par unité de coût
        self.base_difficulty = rng.uniform(0.08, 0.25)
        liked = rng.sample(KINDS, 2)
        self.pref = {k: (0.85 if k in liked else 0.25) for k in KINDS}
        self.manual_rate = rng.uniform(0.1, 0.4)
        self.noise = rng.uniform(0.05, 0.25)            # relectures sans difficulté

    def difficult(self, doc: dict, sid: str) -> bool:
        words = doc["sentences"][sid]["words"]
        mean_cost = sum(doc["words"][w]["cost"] for w in words) / len(words)
        p = self.base_difficulty * (1 + 2.5 * max(0.0, mean_cost - 1))
        return self.rng.random() < min(0.6, p)

    def fix_dur(self, cost: float, slow: float = 1.0) -> float:
        return max(90.0, self.speed * cost * slow * self.rng.lognormvariate(0, 0.25))


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


async def run_session(reader: SimReader, doc: dict, policy: str, profiles: Path, logs: Path,
                      user: str, frozen_profile: dict | None) -> dict:
    clock = Clock()
    sent: list[dict] = []

    async def send(m):
        sent.append(m)
    s = Session(user, doc, "adaptatif", send, profiles, logs, clock=clock)
    if policy == "fixe":
        s.profile.data = copy.deepcopy(frozen_profile)
        s.profile.save = lambda: None

    truth = {sid: reader.difficult(doc, sid) for sid in doc["sentences"]}
    stats = {"offers": 0, "hits": 0, "accepted": 0, "manual": 0, "difficult": sum(truth.values())}
    covered = set()

    async def fix(wid, dur, move="forward"):
        clock.t += dur / 1000 + 0.03
        await s.handle({"type": "fixation", "word_id": wid, "dur": round(dur), "move": move})
        await answer_offers()

    async def answer_offers():
        while True:
            pending = [m for m in sent if m["type"] == "help_offer" and "done" not in m]
            if not pending:
                return
            m = pending[0]
            m["done"] = True
            sid = m["target"]["sent_id"]
            stats["offers"] += 1
            if truth[sid]:
                stats["hits"] += 1
                covered.add(sid)
                action = "accept" if reader.rng.random() < reader.pref[m["kind"]] else "reject"
            else:
                action = "reject" if reader.rng.random() < 0.75 else "ignore"
            stats["accepted"] += action == "accept"
            clock.t += 1.5
            await s.handle({"type": "help_response", "help_id": m["help_id"], "action": action})
            if policy == "fixe":
                s.profile.data = copy.deepcopy(frozen_profile)

    for sid, sinfo in doc["sentences"].items():
        words = sinfo["words"]
        for wid in words:
            w = doc["words"][wid]
            if w["len"] <= 3 and reader.rng.random() < 0.45:
                continue                                # mots courts souvent sautés
            await fix(wid, reader.fix_dur(w["cost"], 1.25 if truth[sid] else 1.0))
        if not truth[sid] and reader.rng.random() < reader.noise:
            # relecture SANS difficulté (vérification, distraction) : source de fausses alertes
            for wid in words[: len(words) // 2 + 1]:
                await fix(wid, reader.fix_dur(doc["words"][wid]["cost"], 1.2),
                          "regression" if wid == words[0] else "forward")
            await fix(words[-1], reader.fix_dur(1.0, 2.5))
        if truth[sid]:
            hard = max(words, key=lambda x: doc["words"][x]["cost"])
            for _ in range(reader.rng.randint(1, 2)):   # relectures
                for wid in words[: len(words) // 2 + 1]:
                    await fix(wid, reader.fix_dur(doc["words"][wid]["cost"], 1.3), "regression"
                              if wid == words[0] else "forward")
            await fix(hard, reader.fix_dur(doc["words"][hard]["cost"], 3.0), "regression")
            if sid not in covered and reader.rng.random() < reader.manual_rate:
                stats["manual"] += 1
                await s.handle({"type": "manual_help", "sent_id": sid, "kind": "explication"})
    s.close()
    return stats


async def main(n_readers: int, n_sessions: int, seed: int, logs_out: str | None = None):
    rng = random.Random(seed)
    results = {"adaptatif": [[] for _ in range(n_sessions)], "fixe": [[] for _ in range(n_sessions)]}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for r in range(n_readers):
            reader_seed = rng.random()
            for policy in results:
                reader = SimReader(random.Random(reader_seed))
                frozen = None
                if policy == "fixe":
                    from server.profile import default_profile
                    frozen = default_profile(f"r{r}")
                for k in range(n_sessions):
                    doc = DOCS[k % len(DOCS)]
                    logs_dir = Path(logs_out) if (logs_out and policy == "adaptatif") else tmp / policy / "logs"
                    st = await run_session(reader, doc, policy, tmp / policy / "profiles",
                                           logs_dir, f"sim{r}", frozen)
                    results[policy][k].append(st)

    def agg(lst, key):
        return sum(x[key] for x in lst)
    print(f"\n{n_readers} lecteurs simulés × {n_sessions} séances\n")
    print(f"{'politique':10} {'séance':>6} {'offres':>7} {'précision':>9} {'rappel':>7} "
          f"{'accept.':>8} {'inutiles':>9} {'manuelles':>9}")
    for policy, sessions in results.items():
        for k, lst in enumerate(sessions):
            offers, hits = agg(lst, "offers"), agg(lst, "hits")
            diff = agg(lst, "difficult")
            prec = hits / offers if offers else 0
            rec = hits / diff if diff else 0
            acc = agg(lst, "accepted") / offers if offers else 0
            print(f"{policy:10} {k + 1:>6} {offers / n_readers:>7.1f} {prec:>9.0%} {rec:>7.0%} "
                  f"{acc:>8.0%} {(offers - hits) / n_readers:>9.1f} {agg(lst, 'manual') / n_readers:>9.1f}")
    print("\n(offres, inutiles, manuelles : moyennes par lecteur et par séance)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--readers", type=int, default=100)
    ap.add_argument("--sessions", type=int, default=4)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--logs-out", default=None,
                    help="garder les journaux des lecteurs simulés (pour entraîner le prédicteur de demandes)")
    a = ap.parse_args()
    asyncio.run(main(a.readers, a.sessions, a.seed, a.logs_out))
