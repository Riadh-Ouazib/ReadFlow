"""Mode économe (READFLOW_ECO=1) : prompts courts, pas de réflexion, cache gardé sur disque."""
import asyncio
from types import SimpleNamespace

import pytest

import server.llm as llm
from tests.test_adaptation import make_session

SENT = "Les scores sont transformés en poids par une fonction softmax."
CTX = "Un long paragraphe de contexte. " * 60


class FakeClient:
    """Remplace l'API NVIDIA : garde les requêtes reçues."""
    def __init__(self, text="Une aide."):
        self.calls, self.text, self.tokens = [], text, 5
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    async def create(self, **kw):
        self.calls.append(kw)
        if isinstance(self.text, Exception):
            raise self.text
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=self.text))],
                               usage=SimpleNamespace(prompt_tokens=10, completion_tokens=self.tokens))


@pytest.fixture
def api(monkeypatch, tmp_path):
    fake = FakeClient()
    monkeypatch.setattr(llm, "PROVIDER", "nvidia")
    monkeypatch.setattr(llm, "MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b")
    monkeypatch.setattr(llm, "_CLIENT", fake)
    monkeypatch.setattr(llm, "ECO", True)
    monkeypatch.setattr(llm, "_cache", {})
    monkeypatch.setattr(llm, "CACHE_PATH", tmp_path / "llm_cache.json")
    return fake


def ask(kind="explication", **kw):
    args = dict(term=None, detail=1, difficulty=0.6)
    args.update(kw)
    return asyncio.run(llm.generate_help(kind, "Titre", SENT, CTX, **args))


def test_eco_prompt_is_much_shorter(monkeypatch):
    size = {}
    for eco in (False, True):
        monkeypatch.setattr(llm, "ECO", eco)
        size[eco] = len(llm.system_prompt()) + len(llm.build_prompt("explication", "Titre", SENT, SENT, None, 1, 0.6))
    assert size[True] < 0.6 * size[False]


def test_eco_keeps_the_adaptation():
    p = lambda **k: llm.build_prompt_eco("definition", "Titre", SENT, "", "softmax",  # noqa: E731
                                         **{"detail": 1, "difficulty": 0.6, "level": "intermediaire", **k})
    assert "softmax" in p() and SENT in p()
    assert len({p(), p(detail=0), p(detail=2), p(level="debutant"), p(level="avance"), p(difficulty=0.9)}) == 6


def test_eco_disables_reasoning_and_caps_output(api):
    ask()
    kw = api.calls[0]
    assert kw["extra_body"]["chat_template_kwargs"]["enable_thinking"] is False
    assert kw["max_tokens"] <= 150


def test_same_help_is_never_paid_twice_even_after_restart(api, monkeypatch):
    assert ask() == "Une aide."
    monkeypatch.setattr(llm, "_cache", llm.load_cache())      # redémarrage du serveur
    assert ask() == "Une aide."
    assert len(api.calls) == 1


def test_changing_model_does_not_reuse_old_answers(api, monkeypatch):
    ask()
    monkeypatch.setattr(llm, "MODEL", "autre/modele")
    ask()
    assert len(api.calls) == 2


def test_errors_are_not_cached(api):
    api.text = RuntimeError("panne")
    with pytest.raises(llm.HelpError):
        ask()
    api.text = "Une aide."
    assert ask() == "Une aide."


def test_an_answer_cut_by_the_limit_stops_at_a_whole_sentence(api):
    """Vu dans le navigateur : « … cela montre que la mémoire n'est pas fig »."""
    api.text = "La trace devient stable. Le facteur vaut 0.5 ici. Cela montre que la mémoire n'est pas fig"
    api.tokens = llm.MAX_TOKENS_ECO[1]
    assert ask() == "La trace devient stable. Le facteur vaut 0.5 ici."
    api.text = "Une seule phrase trop longue qui ne finit jamais parce que la lim"
    assert ask("reformulation") == "Une seule phrase trop longue qui ne finit jamais parce que la…"
    assert asyncio.run(llm.answer_question("Et ?", "T", SENT, CTX, [])).endswith("lim")      # 180 permis : pas coupée
    api.tokens = 180
    assert asyncio.run(llm.answer_question("Et ?", "T", SENT, CTX, [])).endswith("que la…")


def test_a_whole_answer_is_left_as_it_is(api):
    api.text = "Mots, clés, utiles\nIls sont liés"
    assert ask("mots_cles") == api.text


def test_damaged_cache_file_is_ignored(api):
    llm.CACHE_PATH.write_text("{abîmé", encoding="utf-8")
    assert llm.load_cache() == {}


def test_eco_context_is_only_the_previous_sentence(tmp_path, monkeypatch):
    s, _ = make_session(tmp_path)
    sids = list(s.doc["sentences"])
    monkeypatch.setattr(llm, "ECO", True)
    assert s._context(sids[3]) == s.doc["sentences"][sids[2]]["text"]
    assert s._context(sids[0]) == ""
    monkeypatch.setattr(llm, "ECO", False)
    assert s.doc["paragraphs"][s.doc["sentences"][sids[3]]["para"]]["text"] in s._context(sids[3])


# ---------- la situation choisie par le système guide le texte de l'aide ----------
@pytest.mark.parametrize("eco", [True, False])
def test_prompt_says_what_blocked_the_reader(monkeypatch, eco):
    monkeypatch.setattr(llm, "ECO", eco)
    args = ("Cours", "Ils sont divisés par une racine.", "On calcule des scores.", None, 1, 0.5)
    by_situation = {s: llm.build_prompt("explication", *args, situation=s) for s in ("phrase", "lien", "idee", "passage")}
    assert len(set(by_situation.values())) == 4 and "phrase d'avant" in by_situation["lien"]
    assert llm.build_prompt("reformulation", *args, situation="phrase") == llm.build_prompt("reformulation", *args)


@pytest.mark.parametrize("eco", [True, False])
def test_reminder_prompt_contains_the_previous_sentence(monkeypatch, eco):
    monkeypatch.setattr(llm, "ECO", eco)
    prompt = llm.build_prompt("rappel", "Cours", "Ils sont divisés par une racine.", "On calcule des scores.", None, 1, 0.5)
    assert "On calcule des scores." in prompt and "« Ils »" in prompt


@pytest.mark.parametrize("eco", [True, False])
def test_link_reminder_names_the_words_of_this_sentence(monkeypatch, eco):
    """Des mots donnés en exemple dans la consigne (« il », « ce ») étaient commentés à la place du texte."""
    monkeypatch.setattr(llm, "ECO", eco)
    ask = lambda text: llm.build_prompt("rappel", "Cours", text, "On calcule des scores.", None, 1, 0.5)  # noqa: E731
    with_words = ask("Ces scores sont ensuite divisés par une racine.")
    assert "« Ces scores »" in with_words and "ainsi" not in with_words
    assert "prolonge" in ask("La division par une racine vient ensuite.")


def test_a_corrected_instruction_does_not_give_the_old_answer(api, monkeypatch):
    ask("rappel")
    monkeypatch.setitem(llm.TASKS_ECO, "rappel", "Une meilleure consigne.")
    ask("rappel")
    assert len(api.calls) == 2


def test_the_previous_sentence_counts_too(api):
    for context in ("On calcule des scores.", "On mesure des distances."):
        asyncio.run(llm.generate_help("rappel", "Titre", SENT, context, term=None, detail=1, difficulty=0.6))
    assert len(api.calls) == 2


@pytest.mark.parametrize("env, expected", [
    ({"READFLOW_LLM": "nvidia"}, "mock"),                                    # .env.example copié tel quel : pas de clé
    ({"READFLOW_LLM": "nvidia", "NVIDIA_API_KEY": ""}, "mock"),
    ({"READFLOW_LLM": "anthropic", "NVIDIA_API_KEY": "x"}, "mock"),          # on ne change pas de fournisseur en silence
    ({"READFLOW_LLM": "nvidia", "NVIDIA_API_KEY": "x"}, "nvidia"),
    ({"READFLOW_LLM": "mock", "NVIDIA_API_KEY": "x"}, "mock"),
    ({"ANTHROPIC_API_KEY": "x"}, "anthropic"),
    ({}, "mock"),
])
def test_without_a_key_the_help_is_fake_instead_of_crashing(monkeypatch, env, expected):
    for k in ("READFLOW_LLM", "NVIDIA_API_KEY", "NIVIDIA_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert llm._provider() == expected
