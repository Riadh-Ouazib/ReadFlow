"""Génération du contenu des aides par un LLM.

Le prompt est adapté (comme prévu dans la fiche) :
  - au type d'aide choisi par le système (situation.py et profil : le LLM écrit, il ne décide pas),
  - à la situation qui a fait bloquer le lecteur (terme, phrase, lien, idée, passage),
  - au passage ciblé et à son contexte,
  - au niveau de détail appris (boucle longue),
  - à la difficulté estimée (boucle courte).

Fournisseurs (variable READFLOW_LLM, sinon choisi selon les clés présentes) :
  - "nvidia"    : API NVIDIA (compatible OpenAI), clé NVIDIA_API_KEY.
                  Modèle par défaut : un petit modèle rapide et économe en tokens.
  - "anthropic" : API Claude, clé ANTHROPIC_API_KEY.
  - "mock"      : réponses factices, hors ligne (tests, développement de l'interface).

Économie de tokens :
  - max_tokens limité selon le niveau de détail ;
  - cache : une même aide (type, passage, terme, détail) n'est générée qu'une fois ;
  - par défaut, le contenu n'est généré que si le lecteur ACCEPTE l'offre
    (READFLOW_PREFETCH=1 pour le générer dès l'offre : plus rapide, plus coûteux) ;
  - mode économe (READFLOW_ECO=1), pour les tests : prompts courts, contexte réduit à la phrase
    précédente, réponses de 25 à 70 mots, une seule tentative, cache gardé sur disque.
"""
import json
import os
import re
import time
from pathlib import Path

from .text_analysis import link_words

SYSTEM = (
    "Tu es ReadFlow, un assistant de lecture discret pour des étudiants qui lisent "
    "des cours ou des articles scientifiques. Tu réponds en français, de façon exacte "
    "et pédagogique. Appuie-toi sur le passage fourni ; pour définir un terme, tu peux "
    "aussi utiliser tes connaissances générales. Si tu n'es pas sûr, dis-le en une phrase "
    "plutôt que d'inventer. Pas de préambule ni de formule de politesse. Texte brut, sans Markdown "
    "ni LaTeX : écris les formules avec des caractères simples (√, ×, η, θ...)."
)

LENGTH = {
    0: "Réponds en 1 ou 2 phrases (40 mots maximum).",
    1: "Réponds en 3 ou 4 phrases (environ 80 mots).",
    2: "Réponds en un paragraphe détaillé (environ 150 mots), avec un exemple si utile.",
}
MAX_TOKENS = {0: 100, 1: 200, 2: 350}   # plafond de sécurité, un peu au-dessus de la longueur demandée

TASKS = {
    "definition": ("Définis le terme « {term} » en mots simples (définition générale), "
                   "puis précise en une phrase son rôle dans ce passage."),
    "reformulation": "Reformule le passage ciblé avec des mots plus simples, sans perdre d'information.",
    "explication": "Explique le passage ciblé : ce qu'il veut dire et pourquoi c'est important ici.",
    "exemple": "Donne un exemple concret qui illustre {focus}.",
    "rappel": ("D'abord, redis simplement ce que dit la phrase du contexte, sans parler du passage ciblé. "
               "Ensuite, dis {link}."),
    "resume": "Résume le paragraphe ciblé en allant à l'essentiel.",
    "mots_cles": ("Donne sur la première ligne les 3 à 6 mots-clés les plus importants du passage "
                  "ciblé, recopiés exactement comme dans le texte et séparés par des virgules. "
                  "Puis, sur une nouvelle ligne, une phrase qui explique le lien entre eux."),
}

LEVEL_HINT = {
    "debutant": "Le lecteur débute dans ce domaine : évite le jargon, explique chaque terme technique.",
    "intermediaire": "Le lecteur a des bases dans ce domaine.",
    "avance": "Le lecteur est à l'aise dans ce domaine : va droit au but, garde le vocabulaire technique.",
}

# ---------- mode économe (tests) : mêmes adaptations, moins de tokens ----------
SYSTEM_ECO = ("Tu aides un étudiant à lire un cours. Réponds en français, simple et exact, en texte brut "
              "sans Markdown ni LaTeX, sans préambule. Si tu n'es pas sûr, dis-le.")
TASKS_ECO = {
    "definition": "Définis « {term} » simplement, puis son rôle dans ce passage.",
    "reformulation": "Reformule le passage plus simplement, sans perdre d'information.",
    "explication": "Explique le passage : ce qu'il veut dire et pourquoi c'est important.",
    "exemple": "Donne un exemple concret qui illustre {focus}.",
    "rappel": "D'abord, redis simplement ce que dit « Avant », sans parler du passage. Ensuite, dis {link}.",
    "resume": "Résume le passage.",
    "mots_cles": ("Ligne 1 : les 3 à 5 mots-clés du passage, recopiés exactement, séparés par des virgules. "
                  "Ligne 2 : une phrase sur leur lien."),
}
# Explication et exemple servent dans plusieurs situations : on dit au LLM ce qui a bloqué le lecteur.
SITUATION_HINT = {
    "phrase": "Il a relu cette phrase : démêle sa construction.",
    "lien": "Il a perdu le lien avec la phrase d'avant : pars de là.",
    "idee": "L'idée ou la formule lui résiste : dis ce que représente chaque élément.",
    "passage": "Il a bloqué plusieurs fois dans ce passage : donne d'abord l'idée générale.",
}
WORDS_ECO = {0: 25, 1: 40, 2: 70}
MAX_TOKENS_ECO = {0: 80, 1: 140, 2: 220}      # le modèle dépasse un peu : on évite de couper une phrase
LEVEL_ECO = {"debutant": "Lecteur débutant : pas de jargon.", "avance": "Lecteur avancé : va droit au but."}

DEFAULT_MODELS = {"nvidia": "nvidia/nemotron-3.5-lightning-30b-a3b", "anthropic": "claude-haiku-5-5"}
NVIDIA_URL = "https://integrate.api.nvidia.com/v1"


def _nvidia_key() -> str | None:
    # accepte aussi l'ancienne orthographe de la variable
    return os.environ.get("NVIDIA_API_KEY") or os.environ.get("NIVIDIA_API_KEY")


def _provider() -> str:
    p = os.environ.get("READFLOW_LLM", "").lower()
    keys = {"nvidia": _nvidia_key(), "anthropic": os.environ.get("ANTHROPIC_API_KEY")}
    if p == "mock":
        return p
    if p in keys and not keys[p]:
        print(f"[ReadFlow] Pas de clé pour « {p} » dans .env : les aides seront FACTICES.")
        return "mock"
    return p if p in keys else next((name for name, key in keys.items() if key), "mock")


PROVIDER = _provider()
MODEL = os.environ.get("READFLOW_MODEL") or DEFAULT_MODELS.get(PROVIDER, "")
PREFETCH = os.environ.get("READFLOW_PREFETCH", "0") == "1"
ECO = os.environ.get("READFLOW_ECO", "0") == "1"
CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "llm_cache.json"   # ignoré par git


class HelpError(Exception):
    """L'aide n'a pas pu être générée. Le message est destiné au lecteur : ce n'est PAS une aide."""


USAGE = {"calls": 0, "cache_hits": 0, "tokens_in": 0, "tokens_out": 0}


def load_cache() -> dict[str, str]:
    """Mode économe : les aides déjà payées restent disponibles après un redémarrage."""
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _remember(key: str, text: str):
    _cache[key] = text
    if ECO:
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(_cache, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(CACHE_PATH)


_cache: dict[str, str] = load_cache() if ECO and PROVIDER != "mock" else {}


def _make_client():
    if PROVIDER == "nvidia":
        from openai import AsyncOpenAI
        return AsyncOpenAI(base_url=NVIDIA_URL, api_key=_nvidia_key(),
                           timeout=15 if ECO else 30, max_retries=0 if ECO else 1)
    if PROVIDER == "anthropic":
        import anthropic
        return anthropic.AsyncAnthropic()
    return None


_CLIENT = _make_client()
print(f"[ReadFlow] LLM : {PROVIDER}{' / ' + MODEL if MODEL else ''}"
      f" (pré-génération {'activée' if PREFETCH else 'désactivée'}{', mode économe' if ECO else ''})")


def system_prompt() -> str:
    return SYSTEM_ECO if ECO else SYSTEM


def build_prompt_eco(kind: str, doc_title: str, target_text: str, context: str,
                     term: str | None, detail: int, difficulty: float,
                     level: str = "intermediaire", situation: str | None = None) -> str:
    """Version courte. Le contexte ne sert qu'à expliquer, relier ou illustrer : ailleurs, le passage suffit."""
    focus = f"« {term} »" if term else "le passage"
    lines = [f"Cours : {doc_title}"]
    if context and kind in ("explication", "exemple", "rappel"):
        lines.append(f"Avant : {context}")
    lines.append(f"Passage : {target_text}")
    task = TASKS_ECO[kind].format(term=term or target_text, focus=focus, link=_link(target_text))
    if kind != "mots_cles":
        task += f" {WORDS_ECO[detail]} mots maximum."
    lines.append(task)
    if hint := _hint(kind, situation):
        lines.append(hint)
    if level in LEVEL_ECO:
        lines.append(LEVEL_ECO[level])
    if difficulty >= 0.85:
        lines.append("Il est bloqué : commence par l'idée la plus simple.")
    return "\n".join(lines)


def _link(text: str) -> str:
    """Les mots exacts à éclairer, trouvés par la règle : une liste d'exemples serait commentée telle quelle."""
    words = link_words(text)
    return f"à quoi correspond « {words} » dans cette phrase" if words else "en quoi le passage la prolonge"


def _hint(kind: str, situation: str | None) -> str | None:
    return SITUATION_HINT.get(situation) if kind in ("explication", "exemple") else None


def build_prompt(kind: str, doc_title: str, target_text: str, context: str,
                 term: str | None, detail: int, difficulty: float,
                 level: str = "intermediaire", situation: str | None = None) -> str:
    if ECO:
        return build_prompt_eco(kind, doc_title, target_text, context, term, detail, difficulty, level, situation)
    focus = f"le terme « {term} »" if term else "le passage ciblé"
    task = TASKS[kind].format(term=term or target_text, focus=focus, link=_link(target_text))
    lines = [
        f"Document : {doc_title}",
        f"Contexte :\n{context}",
        f"Passage ciblé :\n{target_text}",
    ]
    if term:
        lines.append(f"Terme sur lequel le lecteur s'est arrêté : {term}")
    lines.append(f"Tâche : {task}")
    if hint := _hint(kind, situation):
        lines.append(hint)
    lines.append(LEVEL_HINT.get(level, LEVEL_HINT["intermediaire"]))
    if kind != "mots_cles":
        lines.append(LENGTH[detail])
    if difficulty >= 0.85:
        lines.append("Le lecteur semble vraiment bloqué : commence par l'idée la plus simple.")
    return "\n\n".join(lines)


async def generate_help(kind: str, doc_title: str, target_text: str, context: str,
                        term: str | None, detail: int, difficulty: float,
                        level: str = "intermediaire", situation: str | None = None) -> str:
    if _CLIENT is None:
        return _mock(kind, target_text, term)
    prompt = build_prompt(kind, doc_title, target_text, context, term, detail, difficulty, level, situation)
    key = json.dumps([MODEL, system_prompt(), prompt], ensure_ascii=False)     # consigne corrigée = nouvelle réponse
    if key in _cache:
        USAGE["cache_hits"] += 1
        return _cache[key]
    max_tokens = (MAX_TOKENS_ECO if ECO else MAX_TOKENS)[detail]
    if kind == "mots_cles":
        max_tokens = 100 if ECO else 150
    t0 = time.time()
    try:
        if PROVIDER == "nvidia":
            text, tin, tout = await _call_nvidia(prompt, max_tokens)
        else:
            text, tin, tout = await _call_anthropic(prompt, max_tokens)
    except Exception as e:   # réseau, quota, clé invalide... : on n'interrompt jamais la lecture
        print(f"[LLM] erreur {type(e).__name__}: {str(e)[:200]}")
        raise HelpError(_error_message(e)) from e
    USAGE["calls"] += 1
    USAGE["tokens_in"] += tin
    USAGE["tokens_out"] += tout
    print(f"[LLM] {kind} {time.time() - t0:.1f}s {tin}->{tout} tokens "
          f"(total séance serveur : {USAGE['tokens_in']}+{USAGE['tokens_out']})")
    text = clean_output(_whole_sentences(text) if tout >= max_tokens else text)
    if not text:
        raise HelpError("Aucune aide n'a pu être générée pour ce passage.")
    _remember(key, text)
    return text


async def _call_nvidia(prompt: str, max_tokens: int, system: str | None = None) -> tuple[str, int, int]:
    # Les modèles Nemotron « réfléchissent » par défaut : la réflexion consomme tous les tokens
    # et la réponse arrive vide. On la coupe.
    extra = {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}} if "nemotron" in MODEL else {}
    r = await _CLIENT.chat.completions.create(
        model=MODEL, max_tokens=max_tokens, temperature=0.3, **extra,
        messages=[{"role": "system", "content": system or system_prompt()}, {"role": "user", "content": prompt}],
    )
    text = (r.choices[0].message.content or "").strip()
    u = r.usage
    return text, (u.prompt_tokens if u else 0), (u.completion_tokens if u else 0)


async def _call_anthropic(prompt: str, max_tokens: int, system: str | None = None) -> tuple[str, int, int]:
    r = await _CLIENT.messages.create(
        model=MODEL, max_tokens=max_tokens, system=system or system_prompt(),
        messages=[{"role": "user", "content": prompt}],
    )
    if r.stop_reason == "refusal":
        return "", r.usage.input_tokens, r.usage.output_tokens
    text = "".join(b.text for b in r.content if b.type == "text").strip()
    return text, r.usage.input_tokens, r.usage.output_tokens


_LATEX = [(r"\\sqrt\{([^}]*)\}", r"√\1"), (r"\\frac\{([^}]*)\}\{([^}]*)\}", r"(\1)/(\2)"),
          (r"\\times", "×"), (r"\\cdot", "·"), (r"\\nabla", "∇"), (r"\\eta", "η"), (r"\\theta", "θ"),
          (r"\\alpha", "α"), (r"\\leftarrow", "←"), (r"\\to", "→"), (r"_\{([^}]*)\}", r"_\1"),
          (r"\\(?:text|mathrm|mathbf)\{([^}]*)\}", r"\1")]


ASSISTANT_SYSTEM = (
    "Tu es l'assistant de lecture de ReadFlow. Un étudiant lit un document et te pose une "
    "question. Tu sais quel passage il regardait au moment de la question : quand il dit "
    "« ça », « ce passage », « ici », il parle de ce passage. Réponds en français, de façon "
    "exacte, claire et brève (5 phrases maximum, sauf si on te demande plus). Appuie-toi "
    "d'abord sur le document ; si tu utilises tes connaissances générales, dis-le. Si la "
    "réponse n'est ni dans le document ni sûre, dis-le plutôt que d'inventer. Texte brut, "
    "sans Markdown ni LaTeX."
)


async def answer_question(question: str, doc_title: str, focus_text: str, context: str,
                          history: list[tuple[str, str]], level: str = "intermediaire") -> str:
    """Assistant : question libre, ancrée dans le passage regardé."""
    if _CLIENT is None:
        return (f"[Mode hors ligne] Réponse à « {question[:80]} » à propos de "
                f"« {focus_text[:60]}… ». Ajoutez une clé API dans .env pour une vraie réponse.")
    parts = [f"Document : {doc_title}", f"Contexte (paragraphes lus) :\n{context}",
             f"Passage regardé au moment de la question :\n{focus_text}",
             LEVEL_HINT.get(level, LEVEL_HINT["intermediaire"])]
    if history:
        parts.append("Échanges précédents :\n" + "\n".join(f"Q : {q}\nR : {a}" for q, a in history[-1 if ECO else -3:]))
    parts.append(f"Question : {question}")
    system, max_tokens = ASSISTANT_SYSTEM, 400
    if ECO:
        system, max_tokens = SYSTEM_ECO + " 3 phrases maximum.", 180
    t0 = time.time()
    try:
        if PROVIDER == "nvidia":
            text, tin, tout = await _call_nvidia("\n\n".join(parts), max_tokens, system)
        else:
            text, tin, tout = await _call_anthropic("\n\n".join(parts), max_tokens, system)
    except Exception as e:
        print(f"[LLM] erreur {type(e).__name__}: {str(e)[:200]}")
        raise HelpError(_error_message(e)) from e
    USAGE["calls"] += 1
    USAGE["tokens_in"] += tin
    USAGE["tokens_out"] += tout
    print(f"[LLM] question {time.time() - t0:.1f}s {tin}->{tout} tokens")
    text = clean_output(_whole_sentences(text) if tout >= max_tokens else text)
    if not text:
        raise HelpError("Je n'ai pas pu répondre à cette question.")
    return text


QUESTION_SYSTEM = "Tu écris des questions de révision pour un étudiant. Tu réponds uniquement par un objet JSON."


async def write_question(title: str, text: str, context: str, term: str | None, avoid: str | None = None) -> str:
    """Question à choix multiple sur un passage (texte brut du LLM, vérifié par review.py)."""
    if _CLIENT is None:
        raise HelpError("Mode hors ligne.")
    about = f"le terme « {term} »" if term else "un point important de ce contenu"
    prompt = "\n".join(x for x in (
        f"Titre : {title}" if title else "", f"Autour : {context}" if context else "", f"Passage : {text}",
        f"Écris UNE question à choix multiple en français sur {about}, compréhensible par quelqu'un qui ne voit "
        "pas le passage : nomme de quoi tu parles, ne dis jamais « le passage ». "
        "Une seule réponse est juste, et le passage permet de la trouver. Les 3 fausses sont plausibles mais "
        "clairement fausses. 12 mots maximum par réponse.",
        f"Ne repose pas la question « {avoid} » : interroge un AUTRE détail du passage." if avoid else "",
        '{"question": "...", "bonne": "...", "fausses": ["...", "...", "..."]}') if x)
    try:
        call = _call_nvidia if PROVIDER == "nvidia" else _call_anthropic
        raw, tin, tout = await call(prompt, 260, QUESTION_SYSTEM)
    except Exception as e:
        print(f"[LLM] erreur {type(e).__name__}: {str(e)[:200]}")
        raise HelpError(_error_message(e)) from e
    USAGE["calls"] += 1
    USAGE["tokens_in"] += tin
    USAGE["tokens_out"] += tout
    print(f"[LLM] question de révision {tin}->{tout} tokens")
    return raw


def _whole_sentences(text: str) -> str:
    """Réponse coupée par la limite de tokens : on garde les phrases entières, jamais un bout de mot."""
    ends = [m.end() for m in re.finditer(r"[.!?…](?=\s|$)", text)]
    return text[: ends[-1]] if ends else text.rsplit(" ", 1)[0] + "…"


def clean_output(text: str) -> str:
    """Le panneau affiche du texte brut : on retire Markdown et LaTeX résiduels."""
    for pat, rep in _LATEX:
        text = re.sub(pat, rep, text)
    text = text.replace("$", "")
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)          # **gras**
    text = re.sub(r"^#+\s*", "", text, flags=re.M)          # titres
    return text.strip()


def _error_message(e: Exception) -> str:
    status = getattr(e, "status_code", None)
    if status == 429:
        return "Le service d'aide est momentanément saturé. Réessayez dans quelques secondes."
    if status in (401, 403):
        return "Clé API refusée : vérifiez la clé dans le fichier .env."
    if status:
        return f"Erreur de l'API ({status})."
    return "Impossible de joindre le service d'aide (connexion)."


def _mock(kind: str, target_text: str, term: str | None) -> str:
    if kind == "mots_cles":
        words = [w.strip(".,;:()") for w in target_text.split() if len(w) > 7][:4]
        return ", ".join(words) + "\n(mode hors ligne : mots-clés approximatifs)"
    subject = f"« {term} »" if term else f"« {target_text[:70]}… »"
    return f"[Mode hors ligne] {kind} pour {subject}. Ajoutez une clé API dans .env pour une vraie aide."
