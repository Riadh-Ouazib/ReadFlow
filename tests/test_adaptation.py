"""Tests des deux boucles avec un lecteur simulé (sans eye tracker ni API).

    .venv/bin/python -m pytest -q
"""
import asyncio
import os
from pathlib import Path

os.environ["READFLOW_LLM"] = "mock"

from server.document import load_document  # noqa: E402
from server.session import Session  # noqa: E402

DOC = Path(__file__).resolve().parent.parent / "documents" / "cours_descente_gradient.md"


def make_session(tmp_path, mode="adaptatif"):
    sent = []

    async def send(msg):
        sent.append(msg)
    s = Session("sim", load_document(DOC), mode, send, tmp_path / "profiles", tmp_path / "logs")
    return s, sent


async def read_sentence(s, sid, ms_per_word=220):
    for wid in s.doc["sentences"][sid]["words"]:
        await s.handle({"type": "fixation", "word_id": wid, "dur": ms_per_word})


async def struggle_on(s, sid, rereads=3):
    words = s.doc["sentences"][sid]["words"]
    for _ in range(rereads):
        for wid in words:
            await s.handle({"type": "fixation", "word_id": wid, "dur": 380})
    await s.handle({"type": "fixation", "word_id": words[len(words) // 2], "dur": 900})


async def leave_to(s, sid):
    """Le regard passe à la phrase suivante (frontière : l'offre en attente part)."""
    await s.handle({"type": "fixation", "word_id": s.doc["sentences"][sid]["words"][0], "dur": 220})


def offers(sent):
    return [m for m in sent if m["type"] == "help_offer"]


def test_document_parsing():
    doc = load_document(DOC)
    assert doc["title"].startswith("Cours")
    assert len(doc["sentences"]) > 15
    assert all(w["sent"] in doc["sentences"] for w in doc["words"].values())


def test_fluent_reading_triggers_nothing(tmp_path):
    s, sent = make_session(tmp_path)

    async def run():
        for sid in list(s.doc["sentences"])[:10]:
            await read_sentence(s, sid)
    asyncio.run(run())
    assert offers(sent) == []


def test_struggle_triggers_offer_short_loop(tmp_path):
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def run():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
        assert offers(sent) == []          # pas d'interruption au milieu de la phrase
        await leave_to(s, sids[6])
    asyncio.run(run())
    o = offers(sent)
    assert len(o) == 1 and o[0]["target"]["sent_id"] == sids[5]


def test_control_mode_never_offers(tmp_path):
    s, sent = make_session(tmp_path, mode="controle")
    sids = list(s.doc["sentences"])

    async def run():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
        await leave_to(s, sids[6])
    asyncio.run(run())
    assert offers(sent) == []


def test_repeated_rejections_raise_the_interruption_cost(tmp_path):
    s, _ = make_session(tmp_path)
    cost = s.profile.cost
    for situation in ("terme", "phrase", "lien", "idee"):
        s.profile.on_outcome(situation, s.profile.best_help(situation), "reject", None)
    assert s.profile.cost > cost


def test_system_goes_quiet_after_rejections_long_loop(tmp_path):
    s, sent = make_session(tmp_path)
    s.profile.data["cooldown_s"] = 0
    sids = list(s.doc["sentences"])

    async def run():
        for sid in sids[:4]:
            await read_sentence(s, sid)
        for sid in sids[4:12]:
            n = len(offers(sent))
            await struggle_on(s, sid)
            await leave_to(s, sids[sids.index(sid) + 1])
            if len(offers(sent)) > n:
                await s.handle({"type": "help_response", "help_id": offers(sent)[-1]["help_id"],
                                "action": "reject"})
    asyncio.run(run())
    assert 3 <= len(offers(sent)) < 8              # 8 phrases difficiles : les dernières sans offre
    assert max(s.profile.benefit("phrase", k) for k in ("reformulation", "explication")) <= 0.5


def test_accepted_kind_becomes_preferred(tmp_path):
    s, _ = make_session(tmp_path)
    for _ in range(6):
        s.profile.on_outcome("idee", "explication", "accept", None)
        s.profile.on_outcome("idee", "exemple", "reject", None)
    assert s.profile.best_help("idee") == "explication"


def test_manual_request_sends_content(tmp_path):
    s, sent = make_session(tmp_path, mode="manuel")
    wid = s.doc["sentences"]["s3"]["words"][2]
    asyncio.run(s.handle({"type": "manual_help", "word_id": wid, "kind": "definition"}))
    assert any(m["type"] == "help_content" for m in sent)
    assert s.profile.data["counts"]["manual"] == 1


def test_stuck_reader_gets_offer_without_leaving(tmp_path, monkeypatch):
    import server.session as sess
    monkeypatch.setattr(sess, "PENDING_MAX_S", 0.0)
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def run():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
    asyncio.run(run())
    assert len(offers(sent)) == 1


def test_return_sweeps_are_not_regressions(tmp_path):
    """Retour à la ligne + petit recul correctif : aucune régression comptée."""
    s, _ = make_session(tmp_path)
    words = s.doc["sentences"]["s2"]["words"]
    assert len(words) >= 10

    async def run():
        for i, wid in enumerate(words[:6]):
            await s.handle({"type": "fixation", "word_id": wid, "dur": 220, "move": "forward"})
        # le regard revient 3 mots en arrière : recul correctif après un retour à la ligne
        await s.handle({"type": "fixation", "word_id": words[3], "dur": 220, "move": "corrective"})
        await s.handle({"type": "fixation", "word_id": words[0], "dur": 220, "move": "sweep"})
    asyncio.run(run())
    assert s.state.stats["s2"].regressions == 0

    async def real_regression():
        await s.handle({"type": "fixation", "word_id": words[9], "dur": 220, "move": "forward"})
        await s.handle({"type": "fixation", "word_id": words[2], "dur": 220, "move": "regression"})
    asyncio.run(real_regression())
    assert s.state.stats["s2"].regressions == 1


def test_uncertain_fixations_are_ignored(tmp_path):
    s, _ = make_session(tmp_path)
    asyncio.run(s.handle({"type": "fixation", "word_id": None, "dur": 900, "line": 3, "conf": 0.5}))
    assert s.state.fix_durations == []


def test_no_offer_during_warmup(tmp_path, monkeypatch):
    import server.session as sess
    monkeypatch.setattr(sess, "WARMUP_S", 60.0)
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def run():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
        await leave_to(s, sids[6])
    asyncio.run(run())
    assert offers(sent) == []


def test_continued_fixation_chunks_count_once(tmp_path):
    """Un regard (ou une souris) immobile envoyé par morceaux = UNE fixation longue."""
    s, _ = make_session(tmp_path)
    wid = s.doc["sentences"]["s1"]["words"][0]

    async def run():
        await s.handle({"type": "fixation", "word_id": wid, "dur": 1200})
        for _ in range(3):
            await s.handle({"type": "fixation", "word_id": wid, "dur": 1200, "cont": True})
    asyncio.run(run())
    st = s.state.stats["s1"]
    assert st.n_fix == 1 and st.n_long == 1 and st.dwell_ms == 2500   # plafonné


def test_content_generated_only_after_accept(tmp_path):
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def run():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
        await leave_to(s, sids[6])
        offer = offers(sent)[0]
        assert s.offers[offer["help_id"]]["task"] is None      # rien de généré à l'offre
        await s.handle({"type": "help_response", "help_id": offer["help_id"], "action": "accept"})
    asyncio.run(run())
    assert any(m["type"] == "help_content" for m in sent)
