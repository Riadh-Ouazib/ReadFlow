"""Temps de calcul de la boucle courte : combien dure une décision après une fixation ?

    .venv/bin/python tools/latency.py               # quelques secondes, sans LLM ni navigateur

Une lecture avec des relectures est jouée dans la vraie Session, sur tous les textes de documents/. On chronomètre
chaque fixation, de la réception au moment où la décision est prise, et on ne garde que celles où P a été calculée
(pendant un délai de silence, la réponse est immédiate et ne dit rien). Le délai complet, jusqu'à l'affichage de
l'indice, est mesuré par le navigateur pendant les vraies séances (latence_indice_ms dans tools/analyze.py).
"""
import asyncio
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

os.environ["READFLOW_LLM"] = "mock"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from server.document import load_document  # noqa: E402
from server.session import Session  # noqa: E402


async def measure(paths: list[Path]) -> list[float]:
    """Durée de chaque décision, en millisecondes."""
    out, sent, scored = [], [], []

    async def send(m):
        sent.append(m)
    with tempfile.TemporaryDirectory() as tmp:
        for path in paths:
            doc = load_document(path)
            now = [0.0]                                          # horloge de la lecture, avancée à la main
            s = Session("latence", doc, "adaptatif", send, Path(tmp), Path(tmp), clock=lambda: now[0])

            def counted(*a, _score=s.state.score):
                scored.append(1)
                return _score(*a)
            s.state.score = counted

            async def fix(wid, dur, move):
                now[0] += dur / 1000
                scored.clear()
                t = time.perf_counter()
                await s.handle({"type": "fixation", "word_id": wid, "dur": dur, "move": move})
                ms = 1000 * (time.perf_counter() - t)
                if scored:
                    out.append(ms)
                for m in [m for m in sent if m["type"] == "help_offer"]:      # une offre sans réponse bloquerait les suivantes
                    await s.handle({"type": "help_response", "help_id": m["help_id"], "action": "reject"})
                sent.clear()
            for i, sentence in enumerate(doc["sentences"].values()):
                for wid in sentence["words"]:
                    await fix(wid, 230, "forward")
                if i % 4 == 3:                                   # une phrase sur quatre est relue lentement
                    for k, wid in enumerate(sentence["words"]):
                        await fix(wid, 500, "forward" if k else "regression")
            s.close()
    return out


def main():
    ms = asyncio.run(measure(sorted((ROOT / "documents").glob("*.md"))))
    cut = statistics.quantiles(ms, n=100)
    print(f"{len(ms)} décisions calculées : médiane {cut[49]:.3f} ms, 95 % sous {cut[94]:.3f} ms, maximum {max(ms):.2f} ms")


if __name__ == "__main__":
    main()
