"""Étape 1 : ce que le système apprend doit venir de signaux fiables, et le journal doit être complet."""
import asyncio
import copy
import json

import pytest

import server.session as session_mod
from server import llm
from server.difficulty import ReaderState
from server.document import load_document
from server.profile import Profile
from server.session import Session
from tests.test_adaptation import DOC, leave_to, make_session, offers, read_sentence, struggle_on

FEATS = {"f_time": 1.0, "f_reg": 2.0, "f_long": 1.0, "f_skip": 0.0}


def run(c):
    return asyncio.run(c)


def open_session(tmp_path, **kw):
    sent = []

    async def send(m):
        sent.append(m)
    return Session("sim", load_document(DOC), kw.pop("mode", "adaptatif"), send,
                   tmp_path / "profiles", tmp_path / "logs", **kw), sent


def events(s, name):
    return [e for e in map(json.loads, open(s.log_path, encoding="utf-8")) if e["event"] == name]


async def get_offer(s, sent):
    sids = list(s.doc["sentences"])
    for sid in sids[:5]:
        await read_sentence(s, sid)
    await struggle_on(s, sids[5])
    await leave_to(s, sids[6])
    return offers(sent)[0]


# ---------- offre jamais vue ----------
def test_unseen_offer_teaches_nothing(tmp_path):
    p = Profile("u", tmp_path)
    before = copy.deepcopy((p.data["help_by_situation"], p.data["detector"], p.data["recent"], p.cost))
    p.on_outcome("terme", "definition", "ignore", FEATS, seen=False)
    assert (p.data["help_by_situation"], p.data["detector"], p.data["recent"], p.cost) == before
    assert p.data["counts"]["unseen"] == 1 and p.data["counts"]["ignored"] == 0


def test_session_passes_on_whether_the_offer_was_seen(tmp_path):
    s, sent = make_session(tmp_path)

    async def go():
        o = await get_offer(s, sent)
        await s.handle({"type": "help_response", "help_id": o["help_id"], "action": "ignore", "seen": False})
    run(go())
    assert s.profile.data["counts"]["unseen"] == 1
    assert events(s, "response")[0]["seen"] is False


# ---------- panne du LLM ----------
@pytest.fixture
def llm_down(monkeypatch):
    async def fail(*a, **k):
        raise llm.HelpError("Service d'aide injoignable.")
    monkeypatch.setattr(session_mod, "generate_help", fail)
    monkeypatch.setattr(session_mod, "answer_question", fail)


def test_failed_help_is_an_error_not_a_help(tmp_path, llm_down):
    s, sent = make_session(tmp_path)

    async def go():
        o = await get_offer(s, sent)
        await s.handle({"type": "help_response", "help_id": o["help_id"], "action": "accept"})
        for sid in list(s.doc["sentences"])[6:9]:
            await read_sentence(s, sid)
    run(go())
    assert [m["text"] for m in sent if m["type"] == "help_error"] == ["Service d'aide injoignable."]
    assert not [m for m in sent if m["type"] == "help_content"]
    assert events(s, "help_error") and not events(s, "content")
    assert s.profile.data["counts"]["resolved"] == 0        # pas « efficace » : rien n'a été lu


def test_failed_definition_does_not_make_the_term_known(tmp_path, llm_down):
    s, _ = make_session(tmp_path, mode="manuel")
    wid = s.doc["sentences"]["s3"]["words"][2]
    run(s.handle({"type": "manual_help", "word_id": wid, "kind": "definition"}))
    assert s.profile.data["terms"] == {}


def test_failed_answer_is_reported(tmp_path, llm_down):
    s, sent = make_session(tmp_path)
    run(s.handle({"type": "ask", "question": "Pourquoi ?"}))
    answer = [m for m in sent if m["type"] == "answer"][0]
    assert answer["error"] is True and s.qa == []


# ---------- passages marqués ----------
def test_marked_sentence_teaches_the_detector(tmp_path):
    s, _ = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def go():
        for sid in sids[:6]:
            await read_sentence(s, sid)
        await read_sentence(s, sids[6], ms_per_word=420)     # lu lentement, sans aide proposée
        before = s.state.score(sids[6], s.profile.detector)[0]
        await s.handle({"type": "finish", "difficult_sentences": [sids[6]]})
        return before, s.state.score(sids[6], s.profile.detector)[0]
    before, after = run(go())
    assert before < 0.5 < 1 and after > before


def test_marked_but_never_read_sentence_is_ignored(tmp_path):
    s, _ = make_session(tmp_path)
    before = dict(s.profile.detector)
    run(s.handle({"type": "finish", "difficult_sentences": ["s9"]}))
    assert s.profile.detector == before


# ---------- vitesse de lecture gardée ----------
def test_reading_speed_is_kept_between_sessions(tmp_path):
    s1, _ = open_session(tmp_path, gaze_source="tobii")
    sids = list(s1.doc["sentences"])

    async def go():
        for sid in sids[:8]:
            await read_sentence(s1, sid, ms_per_word=400)
    run(go())
    speed = s1.state.baseline_ms_per_unit
    s1.close()
    s2, _ = open_session(tmp_path, gaze_source="tobii")
    assert s2.state.baseline_ms_per_unit == pytest.approx(speed, rel=0.01)
    assert s2._blocked_reason(sids[0], s2.clock()) is None      # plus besoin de réapprendre la vitesse
    s3, _ = open_session(tmp_path, gaze_source="mouse")          # une souris ne va pas à la vitesse des yeux
    assert s3.state.baseline_ms_per_unit != pytest.approx(speed, rel=0.05)


# ---------- profils séparés, états, journal ----------
def test_each_condition_can_have_its_own_profile(tmp_path):
    s, _ = open_session(tmp_path, mode="manuel", profile_key="P01__manuel")
    run(s.handle({"type": "manual_help", "sent_id": "s3", "kind": "exemple"}))
    s.close()
    assert Profile("P01__manuel", tmp_path / "profiles").cost < 0.42
    assert Profile("P01__adaptatif", tmp_path / "profiles").cost == 0.42


def test_frozen_gaze_is_not_called_mind_wandering():
    doc = load_document(DOC)
    st = ReaderState(doc)
    common = next(w for w, d in doc["words"].items() if d["zipf"] >= 5.5)
    for _ in range(12):
        st.on_fixation(common, 900)
    assert st.reading_state(doc["words"][common]["sent"]) == "regard_fige"


def test_start_event_describes_the_session(tmp_path):
    s, _ = open_session(tmp_path, gaze_source="tobii", course="ia-adapt")
    e = events(s, "start")[0]
    assert (e["schema"], e["gaze_source"], e["course"], e["display"], e["usage"], e["eco"]) == \
           (2, "tobii", "ia-adapt", "texte", "cours", False)
    demo, _ = open_session(tmp_path, course="demo")
    assert events(demo, "start")[-1]["usage"] == "evaluation"


def test_browser_measures_are_logged(tmp_path):
    s, _ = make_session(tmp_path)

    async def go():
        await s.handle({"type": "gaze_gap", "dur_ms": 830})
        await s.handle({"type": "hint_shown", "sent_id": "s2", "latency_ms": 41})
    run(go())
    assert events(s, "gaze_gap")[0]["dur_ms"] == 830 and events(s, "hint_shown")[0]["latency_ms"] == 41
