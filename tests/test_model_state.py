"""Bandeau « état du modèle » (touche M) : ce que le système calcule, en direct, pour la vidéo et la soutenance."""
import asyncio

import pytest

from tests.test_situation import SOFTMAX, fluent, make, of, stuck_on_softmax


def test_nothing_is_sent_until_asked(tmp_path):
    s, sent = make(tmp_path)
    asyncio.run(fluent(s, "s0", "s1"))
    assert of(sent, "model") == []


def test_banner_shows_the_numbers_used_by_the_rule(tmp_path):
    s, sent = make(tmp_path)

    async def run():
        await s.handle({"type": "watch_model", "on": True})
        await stuck_on_softmax(s)
    asyncio.run(run())
    states = of(sent, "model")
    offer = of(sent, "help_offer")[0]
    last = [m for m in states if m["sent_id"] == SOFTMAX][-1]
    assert last["kind"] == offer["label"] and last["situation"] == "terme"
    assert last["score"] == pytest.approx(last["p"] * last["benefit"], abs=0.01) and last["score"] >= last["cost"]
    assert 0.05 <= last["start"] < last["p"]                 # le texte seul, puis avec le regard
    assert states[0]["decision"] and states[0]["score"] < states[0]["cost"]


def test_banner_says_why_nothing_is_offered(tmp_path):
    s, sent = make(tmp_path, mode="manuel")

    async def run():
        await s.handle({"type": "watch_model", "on": True})
        await fluent(s, "s1")
        n = len(of(sent, "model"))
        await s.handle({"type": "watch_model", "on": False})
        await fluent(s, "s2")
        assert len(of(sent, "model")) == n
    asyncio.run(run())
    assert "manuel" in of(sent, "model")[-1]["decision"]
