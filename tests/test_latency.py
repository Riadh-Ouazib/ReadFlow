"""tools/latency.py : la décision doit rester bien plus courte qu'une fixation (100 ms au moins)."""
import asyncio
import statistics
from pathlib import Path

from tools.latency import measure

DOC = Path(__file__).resolve().parent.parent / "documents" / "article_attention.md"


def test_a_decision_is_far_shorter_than_a_fixation():
    ms = asyncio.run(measure([DOC]))
    assert len(ms) > 200                       # P vraiment calculée, pas seulement une fixation reçue
    assert statistics.median(ms) < 10          # large, pour ne pas dépendre de la machine
