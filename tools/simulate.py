"""Lecteurs simulés : comparer des politiques d'aide AVANT de faire passer des participants
(état de l'art, priorité 17 ; idée du « simulated user » de Langerak et al. 2022).

    .venv/bin/python tools/simulate.py              # 100 lecteurs × 4 séances, toutes les politiques
    .venv/bin/python tools/simulate.py --readers 50 --sessions 6 --policies couple fixe

Chaque lecteur simulé a :
  - un profil : ordinaire, lent (beaucoup de retours), ou rapide (saute beaucoup de mots) ;
  - des phrases réellement difficiles pour lui, chacune pour UNE raison (terme, phrase, lien, idée,
    passage). Son regard suit cette raison, sauf une fois sur cinq où il fait autre chose ;
  - dans chaque situation, une aide qui lui convient : celle que la table conseille pour 6 lecteurs sur
    10, une autre pour les 4 qui restent. Il l'accepte dans 85 % des cas, et les autres dans 25 % ;
  - parfois, il demande une aide lui-même quand une difficulté n'a pas été repérée.

Politiques comparées (« qui choisit l'aide ? ») :
  - couple    : le système complet, une préférence par couple (situation, lecteur) ;
  - thompson  : pareil, mais l'aide est tirée au sort selon les lois Beta au lieu de prendre la meilleure ;
  - lecteur   : préférences par type d'aide seul, sans regarder la situation (ancienne version) ;
  - fixe      : la table des situations telle quelle, le profil n'apprend RIEN ;
  - regard    : comme couple, mais le texte ne compte pas dans la probabilité.

Mesures par séance : précision (offres faites sur une vraie difficulté), rappel (difficultés couvertes par
une offre), aides utiles (offres sur une vraie difficulté avec l'aide qui convient), bonne situation, offres
à deux boutons. Aucun appel au LLM (mode mock), aucun matériel.

ATTENTION : ces lecteurs suivent les hypothèses écrites ci-dessus, qui sont les nôtres. Les chiffres
vérifient le MÉCANISME (le profil apprend-il ce qu'il doit apprendre ?), pas l'effet sur de vrais lecteurs.
"""
import argparse
import asyncio
import copy
import os
import random
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ["READFLOW_LLM"] = "mock"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.document import load_document  # noqa: E402
from server.profile import KINDS, default_profile  # noqa: E402
from server.session import Session  # noqa: E402
from server.situation import HELPS  # noqa: E402

DOCS = [load_document(p) for p in sorted((ROOT / "documents").glob("*.md"))]
POLICIES = ["couple", "thompson", "lecteur", "fixe", "regard"]
STYLES = {  # vitesse (ms par unité de coût), part des mots courts sautés, relectures sans difficulté
    "ordinaire": ((170, 300), 0.45, (0.05, 0.25)),
    "lent": ((300, 420), 0.25, (0.25, 0.45)),
    "rapide": ((120, 180), 0.75, (0.02, 0.10)),
}


class SimReader:
    def __init__(self, rng: random.Random):
        self.rng = rng
        self.style = rng.choices(list(STYLES), [0.6, 0.2, 0.2])[0]
        speed, self.skip, noise = STYLES[self.style]
        self.speed, self.noise = rng.uniform(*speed), rng.uniform(*noise)
        self.base_difficulty = rng.uniform(0.08, 0.25)
        self.manual_rate = rng.uniform(0.1, 0.4)
        self.best = {}
        for s, helps in HELPS.items():
            first, *others = helps
            self.best[s] = first if rng.random() < 0.6 else rng.choice(others)

    def likes(self, situation: str, kind: str) -> bool:
        return self.rng.random() < (0.85 if self.best[situation] == kind else 0.25)

    def causes(self, doc: dict) -> dict[str, str]:
        """Phrases difficiles pour ce lecteur, avec la raison."""
        out, before = {}, set()
        for sid, s in doc["sentences"].items():
            info, words = s["info"], s["words"]
            mean_cost = sum(doc["words"][w]["cost"] for w in words) / len(words)
            p = self.base_difficulty * (1 + 2.5 * max(0.0, mean_cost - 1)) + 0.05 * info["complex"]
            if self.rng.random() >= min(0.6, p):
                continue
            weights = {"terme": 3 * bool(info["terms"]), "phrase": 1 + 2 * info["complex"], "lien": 2 * info["link"],
                       "idee": 2 * info["formula"], "passage": 2 * (s["para"] in before)}
            out[sid] = self.rng.choices(list(weights), list(weights.values()))[0]
            before.add(s["para"])
        return out

    def fix_dur(self, cost: float, slow: float = 1.0) -> float:
        return max(90.0, self.speed * cost * slow * self.rng.lognormvariate(0, 0.25))


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def apply_policy(s: Session, policy: str, frozen: dict, rng: random.Random):
    p = s.profile
    if policy == "fixe":
        p.data = copy.deepcopy(frozen)
        p.save = lambda: None
    if policy == "regard":
        p.data["detector"].update(w_term=0.0, w_complex=0.0)
    if policy == "thompson":
        def draw(situation):
            helps = p.data["help_by_situation"][situation]
            return max(helps, key=lambda k: rng.betavariate(helps[k]["a"], helps[k]["b"]))
        p.best_help = draw
    if policy == "lecteur":
        def pooled(_situation, kind):          # une seule préférence par type d'aide, départ neutre à 0,60
            b = p.data["behavior"][kind]
            return (3 + b["acc"] + 0.5 * b["req"]) / (5 + b["acc"] + b["rej"] + 0.5 * b["req"])
        for helps in p.data["help_by_situation"].values():      # n'importe quelle aide, dans n'importe quel cas
            for k in KINDS:
                helps.setdefault(k, {"a": 2.0, "b": 3.0})
        ranks = {}

        def best(_situation):
            return max(KINDS, key=lambda k: (pooled(None, k), ranks.setdefault(k, rng.random())))
        p.benefit, p.best_help = pooled, best


async def run_session(reader: SimReader, doc: dict, policy: str, profiles: Path, logs: Path,
                      user: str, frozen: dict) -> dict:
    clock, sent, rng = Clock(), [], reader.rng

    async def send(m):
        sent.append(m)
    s = Session(user, doc, "adaptatif", send, profiles, logs, clock=clock)
    apply_policy(s, policy, frozen, rng)
    truth = reader.causes(doc)
    stats = dict.fromkeys(["offers", "hits", "useful", "right_cause", "two", "accepted", "manual"], 0)
    stats["difficult"], covered = len(truth), set()

    async def fix(wid, slow=1.0, move="forward"):
        dur = reader.fix_dur(doc["words"][wid]["cost"], slow)
        clock.t += dur / 1000 + 0.03
        await s.handle({"type": "fixation", "word_id": wid, "dur": round(dur), "move": move})
        await answer_offers()

    async def answer_offers():
        for m in [m for m in sent if m["type"] == "help_offer" and "done" not in m]:
            m["done"] = True
            sid, cause, other = m["target"]["sent_id"], truth.get(m["target"]["sent_id"]), False
            stats["offers"] += 1
            stats["two"] += bool(m["other"])
            if cause:
                covered.add(sid)
                stats["hits"] += 1
                stats["right_cause"] += cause in (m["situation"], (m["other"] or {}).get("situation"))
                other = bool(m["other"]) and m["other"]["situation"] == cause     # le lecteur sait pourquoi il bloque
                kind = m["other"]["kind"] if other else m["kind"]
                stats["useful"] += kind == reader.best[cause]
                action = "accept" if reader.likes(cause, kind) else "reject"
            else:
                action = "reject" if rng.random() < 0.75 else "ignore"
            stats["accepted"] += action == "accept"
            clock.t += 1.5
            await s.handle({"type": "help_response", "help_id": m["help_id"], "action": action, "other": other})
            if policy == "fixe":
                s.profile.data = copy.deepcopy(frozen)

    async def reread(words, slow=1.3):
        for i, wid in enumerate(words):
            await fix(wid, slow, "forward" if i else "regression")

    async def struggle(cause: str, words: list[str], previous: list[str], info: dict):
        """Le regard d'un lecteur qui bloque pour cette raison."""
        half = words[: len(words) // 2 + 1]
        if cause == "terme":
            rare = info["terms"][0][1] if info["terms"] else max(words, key=lambda x: doc["words"][x]["cost"])
            await reread(half)
            await fix(rare, 5.0, "regression")
        elif cause == "lien" and previous:
            await reread(previous[len(previous) // 3:])
            await reread(words)
        elif cause == "idee":
            await reread(half)
            for wid in rng.sample(words, min(3, len(words))):
                await fix(wid, 4.0, "regression")
        else:
            for _ in range(rng.randint(2, 3)):
                await reread(words)

    previous: list[str] = []
    for sid, sinfo in doc["sentences"].items():
        words, cause = sinfo["words"], truth.get(sid)
        for wid in words:
            if doc["words"][wid]["len"] <= 3 and rng.random() < reader.skip:
                continue                                # mots courts souvent sautés
            await fix(wid, 1.25 if cause else 1.0)
        if not cause and rng.random() < reader.noise:
            await reread(words[: len(words) // 2 + 1], 1.2)       # relecture SANS difficulté : fausse alerte
            await fix(words[-1], 2.5)
        if cause:
            shown = cause if rng.random() < 0.8 else rng.choice(list(HELPS))
            await struggle(shown, words, previous, sinfo["info"])
            if sid not in covered and rng.random() < reader.manual_rate:
                stats["manual"] += 1
                await s.handle({"type": "manual_help", "sent_id": sid, "kind": reader.best[cause]})
        previous = words
    s.close()
    return stats


async def run_policy(policy: str, n_readers: int, n_sessions: int, seed: int, logs_out: str | None) -> list:
    """Les mêmes lecteurs (même graine) pour chaque politique."""
    rng, out = random.Random(seed), [[] for _ in range(n_sessions)]
    with tempfile.TemporaryDirectory() as tmp:
        for r in range(n_readers):
            reader = SimReader(random.Random(rng.random()))
            for k in range(n_sessions):
                out[k].append(await run_session(reader, DOCS[k % len(DOCS)], policy, Path(tmp) / "profiles",
                                                Path(logs_out or Path(tmp) / "logs"), f"sim{r}", default_profile(f"r{r}")))
    return out


def _job(args):
    return asyncio.run(run_policy(*args))


def main(n_readers: int, n_sessions: int, seed: int, logs_out: str | None = None,
         policies: list[str] | None = None) -> dict:
    policies = policies or POLICIES
    jobs = [(p, n_readers, n_sessions, seed, logs_out if p == policies[0] else None) for p in policies]
    with ProcessPoolExecutor(max_workers=max(1, min(len(jobs), (os.cpu_count() or 2) - 1))) as pool:
        results = dict(zip(policies, pool.map(_job, jobs)))

    print(f"\n{n_readers} lecteurs simulés × {n_sessions} séances\n")
    print(f"{'politique':10}{'séance':>7}{'offres':>8}{'précision':>11}{'rappel':>8}{'utiles':>8}{'situation':>11}"
          f"{'2 boutons':>11}{'demandes':>10}")
    for policy, sessions in results.items():
        for k, lst in enumerate([*sessions, [x for s in sessions for x in s]]):
            t = {key: sum(x[key] for x in lst) for key in lst[0]}
            n, hits = t["offers"] or 1, t["hits"] or 1
            print(f"{policy:10}{'toutes' if k == n_sessions else k + 1:>7}{t['offers'] / len(lst):>8.1f}"
                  f"{t['hits'] / n:>11.0%}{t['hits'] / t['difficult']:>8.0%}{t['useful'] / hits:>8.0%}"
                  f"{t['right_cause'] / hits:>11.0%}{t['two'] / n:>11.0%}{t['manual'] / len(lst):>10.1f}")
    print("\noffres, demandes : par lecteur et par séance. utiles, situation : parmi les offres sur une vraie difficulté.")
    return results


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--readers", type=int, default=100)
    ap.add_argument("--sessions", type=int, default=4)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--policies", nargs="+", choices=POLICIES, default=POLICIES)
    ap.add_argument("--logs-out", default=None,
                    help="garder les journaux de la première politique (pour entraîner le prédicteur de demandes)")
    a = ap.parse_args()
    main(a.readers, a.sessions, a.seed, a.logs_out, a.policies)
