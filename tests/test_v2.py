"""Tests des mécanismes tirés de l'état de l'art (temps attendu, filtre d'état,
utilité espérée, mémoire des termes, signal de compréhension, évaluation, profil ouvert)."""
import asyncio
import json

from server.difficulty import ReaderState
from server.document import clean_word, word_cost
from server.profile import Profile
from tests.test_adaptation import (DOC, leave_to, make_session, offers, read_sentence,  # noqa: F401
                                   struggle_on)
from server.document import load_document


def run(coro):
    return asyncio.run(coro)


def test_word_cost_rare_long_words_cost_more():
    assert word_cost("parallélisation")[2] > word_cost("chat")[2] > word_cost("le")[2]
    assert clean_word("l'écart,") == "écart"


def test_expected_time_long_words_are_not_difficulty():
    """Lire plus lentement une phrase pleine de mots longs et rares, en proportion
    de leur coût, ne doit pas compter comme une difficulté."""
    doc = load_document(DOC)
    st = ReaderState(doc)
    sids = list(doc["sentences"])
    for sid in sids[:8]:
        for wid in doc["sentences"][sid]["words"]:
            st.on_fixation(wid, 230 * doc["words"][wid]["cost"])
    for sid in sids[:7]:
        assert st.features(sid)["f_time"] < 0.2


def test_skimming_is_filtered():
    doc = load_document(DOC)
    st = ReaderState(doc)
    words = doc["sentences"]["s3"]["words"]
    for wid in words[::4]:                     # 1 mot sur 4, rapide, sans retour
        st.on_fixation(wid, 180)
    assert st.reading_state("s3") == "survol"


def test_utility_rule_respects_disabled_kinds(tmp_path):
    s, sent = make_session(tmp_path)
    s.profile.edit({"disabled": ["definition", "exemple", "reformulation", "explication",
                                 "mots_cles", "resume"]})
    sids = list(s.doc["sentences"])

    async def go():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
        await leave_to(s, sids[6])
    run(go())
    assert offers(sent) == []


def test_hint_comes_before_offer(tmp_path):
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def go():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
    run(go())
    types = [m["type"] for m in sent]
    assert "help_hint" in types and "help_offer" not in types


def test_hint_click_gives_help_immediately(tmp_path):
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def go():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
        await s.handle({"type": "hint_click", "sent_id": sids[5]})
    run(go())
    assert any(m["type"] == "help_content" for m in sent)
    assert s.profile.data["counts"]["accepted"] == 1


def test_known_term_is_not_redefined(tmp_path):
    p = Profile("u", tmp_path)
    assert not p.knows("gradient")
    p.on_outcome("terme", "definition", "accept", None, term="gradient")
    assert p.knows("Gradient")
    p.on_manual_request("terme", "definition", None, term="gradient")   # redemandé : pas vraiment acquis
    assert p.data["terms"]["gradient"] < 0.95


def test_resolution_signal_updates_preferences(tmp_path):
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def go():
        for sid in sids[:5]:
            await read_sentence(s, sid)
        await struggle_on(s, sids[5])
        await leave_to(s, sids[6])
        o = offers(sent)[0]
        await s.handle({"type": "help_response", "help_id": o["help_id"], "action": "accept"})
        for sid in sids[6:9]:                  # le lecteur repart sans revenir : aide efficace
            await read_sentence(s, sid)
    run(go())
    assert s.profile.data["counts"]["resolved"] == 1


def test_finish_scores_quiz_tlx_sus(tmp_path):
    from server.document import load_quiz
    s, sent = make_session(tmp_path)
    s.quiz = load_quiz(DOC)
    good = [q["answer"] for q in s.quiz]
    cost0 = s.profile.cost
    run(s.handle({"type": "finish", "quiz": good, "tlx": {"mental": 40, "temporal": 20},
                  "sus": [5, 1, 5, 1, 5, 1, 5, 1, 5, 1], "difficult_sentences": ["s2"]}))
    summ = [m for m in sent if m["type"] == "summary"][0]
    assert summ["quiz_score"] == 1.0 and summ["sus_score"] == 100.0 and summ["tlx_raw"] == 30
    assert s.profile.cost > cost0               # quiz réussi : retrait progressif
    s.close()
    events = [json.loads(line)["event"] for line in open(s.log_path)]
    assert "questionnaire" in events


def test_workload_score_leaves_out_our_own_question(tmp_path):
    """La question sur la gêne n'est pas posée en contrôle : la mettre dans la moyenne fausserait la comparaison."""
    s, sent = make_session(tmp_path)
    run(s.handle({"type": "finish", "tlx": {"mental": 40, "temporal": 20, "interruption": 90}}))
    assert [m for m in sent if m["type"] == "summary"][0]["tlx_raw"] == 30
    s.close()
    q = [e for line in open(s.log_path) if (e := json.loads(line))["event"] == "questionnaire"][0]
    assert q["tlx_raw"] == 30 and q["tlx"]["interruption"] == 90


def test_duration_is_reading_time_only(tmp_path):
    """Ni la calibration avant, ni les questionnaires après, ne comptent dans la durée de lecture."""
    s, sent = make_session(tmp_path)
    now = [s.clock()]
    s.clock = lambda: now[0]

    async def go():
        now[0] += 60
        await s.handle({"type": "reading_start"})
        now[0] += 200
        await s.handle({"type": "reading_end"})
        now[0] += 300
        await s.handle({"type": "finish"})
    run(go())
    assert [m for m in sent if m["type"] == "summary"][0]["duration_s"] == 200


def test_warmup_starts_with_the_reading(tmp_path):
    s, _ = make_session(tmp_path)
    s.settings["warmup"] = 20
    now = [s.clock() + 60]
    s.clock = lambda: now[0]
    run(s.handle({"type": "reading_start"}))
    now[0] += 5
    assert s._blocked_reason("s2", now[0]) == "echauffement"
    now[0] += 60
    run(s.handle({"type": "reading_start"}))            # un second message ne remet pas le compteur à zéro
    assert s._blocked_reason("s2", now[0]) != "echauffement"


def test_open_profile_edit_and_migration(tmp_path):
    (tmp_path / "old.json").write_text(json.dumps({"user": "old", "threshold": 0.8}))
    p = Profile("old", tmp_path)
    assert abs(p.cost - 0.48) < 1e-9 and "threshold" not in p.data     # 0,8 × 0,5, puis × 1,2
    p.edit({"frequency": 1.0, "detail": 2, "level": "debutant"})
    assert p.cost == 0.15 and p.detail == 2 and p.level == "debutant"
    p.edit({"reset": True})
    assert p.detail == 1 and p.level == "debutant"


def test_llm_output_cleanup():
    from server.llm import clean_output
    out = clean_output(r"Divisé par $\sqrt{64}$ puis **softmax** : $\theta \leftarrow \theta - \eta$")
    assert out == "Divisé par √64 puis softmax : θ ← θ - η"
