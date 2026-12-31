"""Rejouer une séance enregistrée : on doit retrouver ce que le système avait calculé, puis pouvoir changer un réglage."""
import asyncio
import json

import pytest

from tests.test_situation import SOFTMAX, make, of, stuck_on_softmax
from tools.replay import labelled_pairs, read_log, replay, sentences


@pytest.fixture
def logged(tmp_path):
    """Une séance : cinq phrases lues normalement, puis blocage sur « softmax », aide acceptée, étiquetage."""
    s, sent = make(tmp_path)

    async def run():
        await stuck_on_softmax(s)
        offer = of(sent, "help_offer")[0]
        await s.handle({"type": "help_response", "help_id": offer["help_id"], "action": "accept"})
        await s.handle({"type": "finish", "difficult_sentences": [SOFTMAX]})
    asyncio.run(run())
    s.close()
    return s


def test_replay_finds_the_same_probability_as_the_session(logged):
    events = read_log(logged.log_path)
    pending = next(e for e in events if e["event"] == "pending")
    steps = replay(events, logged.doc)
    same = [x for x in steps if x["sid"] == SOFTMAX and x["t"] <= pending["t"]][-1]
    assert same["p"] == pytest.approx(pending["p_diff"], abs=1e-9) and same["situation"] == pending["situation"]


def test_a_setting_can_be_changed_after_the_fact(logged):
    events = read_log(logged.log_path)
    top = lambda changes: max(x["p"] for x in replay(events, logged.doc, changes))  # noqa: E731
    assert top({"w_time": 0.0}) < top({}) < top({"bias": -1.0})
    with pytest.raises(ValueError):
        replay(events, logged.doc, {"w_tim": 0.0})


def test_summary_by_sentence_tells_what_happened(logged):
    events = read_log(logged.log_path)
    rows = {r["sid"]: r for r in sentences(events, logged.doc)}
    assert rows[SOFTMAX]["happened"] == ["aide acceptée", "marquée difficile"] and rows[SOFTMAX]["p"] > 0.6
    assert rows["s1"]["happened"] == [] and "s9" not in rows          # jamais lue : rien à en dire


def test_only_labelled_sessions_give_pairs_and_only_read_sentences(logged, tmp_path):
    events = read_log(logged.log_path)
    pairs = labelled_pairs(events, logged.doc)
    assert sum(y for _, y in pairs) == 1 and len(pairs) == 6      # s6 à peine regardée
    assert labelled_pairs([e for e in events if e["event"] != "questionnaire"], logged.doc) == []


def test_a_cut_line_at_the_end_of_a_log_is_ignored(tmp_path):
    f = tmp_path / "a.jsonl"
    f.write_text(json.dumps({"t": 0, "event": "start"}) + '\n{"t": 1, "eve', encoding="utf-8")
    assert len(read_log(f)) == 1
