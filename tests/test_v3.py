"""Tests : réglages cachés / démo, magicien, bouton « Aide ici », assistant,
accueil facultatif, prédicteur de demandes."""
import asyncio

from server.profile import Profile
from server.request_model import HORIZON_S, RequestModel
from tests.test_adaptation import make_session, read_sentence, struggle_on


def run(c):
    return asyncio.run(c)


def test_demo_settings_shorten_delays(tmp_path):
    s, _ = make_session(tmp_path)
    assert s.cfg("cooldown") == 40.0
    s.set_settings({"demo": 1})
    assert s.cfg("cooldown") == 8.0 and s.cfg("warmup") == 5.0
    s.set_settings({"cooldown": "3"})
    assert s.cfg("cooldown") == 3.0


def test_settings_message_requires_debug(tmp_path):
    s, sent = make_session(tmp_path)
    run(s.handle({"type": "settings", "settings": {"cooldown": 1}}))
    assert "cooldown" not in s.settings
    s.debug = True
    run(s.handle({"type": "settings", "settings": {"cooldown": 1}}))
    assert s.cfg("cooldown") == 1.0


def test_wizard_forces_hint_then_offer(tmp_path):
    s, sent = make_session(tmp_path)
    s.debug = True
    sids = list(s.doc["sentences"])

    async def go():
        for sid in sids[:2]:
            await read_sentence(s, sid)                 # lecture fluide, aucune difficulté
        await s.handle({"type": "force_difficulty"})
        await read_sentence(s, sids[2])                 # le lecteur passe à la suite
    run(go())
    types = [m["type"] for m in sent]
    assert "help_hint" in types and "help_offer" in types


def test_help_here_uses_current_sentence(tmp_path):
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def go():
        await read_sentence(s, sids[3])
        await s.handle({"type": "manual_help", "here": True})
    run(go())
    content = [m for m in sent if m["type"] == "help_content"]
    assert content and content[0]["target"]["sent_id"] == sids[3]
    assert s.profile.data["counts"]["manual"] == 1


def test_assistant_answers_with_gaze_context(tmp_path):
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def go():
        await read_sentence(s, sids[4])
        await s.handle({"type": "ask", "question": "Je ne comprends pas ça"})
    run(go())
    ans = [m for m in sent if m["type"] == "answer"][0]
    assert ans["sent_id"] == sids[4] and "Je ne comprends pas" in ans["answer"]
    assert s.qa and s.profile.data["counts"]["questions"] == 1


def test_assistant_disabled_in_control(tmp_path):
    s, sent = make_session(tmp_path, mode="controle")
    run(s.handle({"type": "ask", "question": "?"}))
    assert not [m for m in sent if m["type"] == "answer"]


def test_onboarding_sets_priors_and_keeps_declared(tmp_path):
    p = Profile("u", tmp_path)
    p.apply_declared({"kinds": ["exemple"], "avoid": ["resume"], "frequency": "souvent",
                      "detail": 0, "ab": ["exemple"]})
    # un goût déclaré déplace le point de départ dans chaque situation, sans tout décider
    assert p.best_help("terme") == "exemple" and p.best_help("passage") == "mots_cles"
    assert p.best_help("lien") == "rappel" and 0.6 < p.benefit("idee", "exemple") < 0.8
    assert p.cost < 0.35 and p.detail == 0
    assert p.data["declared"]["kinds"] == ["exemple"]
    # le comportement observé est suivi À PART des préférences déclarées
    p.on_outcome("terme", "exemple", "reject", None)
    assert p.observed_prefs()["exemple"] == {"n": 1, "rate": 0.0}


def test_request_model_learns_from_requests(tmp_path):
    p = Profile("u", tmp_path)
    rm = RequestModel(p.data)
    hard, easy = [1, 2.0, 1.0, 0.5, 0.0, 1.0, 1.5], [1, 0.0, 0.0, 0.0, 0.5, 0.0, 0.3]
    before = rm.predict(hard)
    t = 0.0
    for _ in range(20):
        rm.add_window(t, easy, "s1"); t += 3
        rm.add_window(t, hard, "s2"); t += 1
        rm.on_request(t)                    # le lecteur demande juste après la fenêtre « hard »
        t += HORIZON_S + 1
    assert rm.predict(hard) > before and rm.p["n_pos"] == 20
    assert rm.predict(hard) > rm.predict(easy)


def test_request_windows_are_censored_after_help(tmp_path):
    s, _ = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def go():
        for sid in sids[:3]:
            await read_sentence(s, sid)
        n_before = len(s.requests.buffer) + s.requests.p["n_neg"]
        await s.handle({"type": "manual_help", "sent_id": sids[3], "kind": "explication"})
        await read_sentence(s, sids[4])     # juste après une aide : pas de fenêtre
        return n_before
    n_before = run(go())
    assert len(s.requests.buffer) + s.requests.p["n_neg"] <= n_before


def test_rereading_first_sentence_gets_help_without_baseline(tmp_path):
    """Bug signalé : le lecteur relit plusieurs fois la PREMIÈRE phrase qu'il lit. Sans vitesse
    de référence mesurée, aucune aide n'arrivait jamais. Les relectures suffisent maintenant."""
    from tests.test_adaptation import leave_to, offers
    s, sent = make_session(tmp_path)
    sids = list(s.doc["sentences"])

    async def go():
        await struggle_on(s, sids[2], rereads=3)
        await leave_to(s, sids[3])
    run(go())
    assert not s.state.ms_per_unit_samples
    assert offers(sent) and offers(sent)[0]["target"]["sent_id"] == sids[2]


def test_slow_first_sentence_without_rereads_is_blocked_and_logged(tmp_path):
    """Temps long seul, sans relecture ni référence : pas d'offre, mais la raison est journalisée."""
    import json
    s, sent = make_session(tmp_path)
    sid = list(s.doc["sentences"])[2]

    async def go():
        for wid in s.doc["sentences"][sid]["words"]:
            await s.handle({"type": "fixation", "word_id": wid, "dur": 900})
    run(go())
    s.close()
    assert not any(m["type"] in ("help_hint", "help_offer") for m in sent)
    log = next((tmp_path / "logs").glob("*.jsonl")).read_text().splitlines()
    assert any(json.loads(l)["event"] == "blocked" for l in log)
