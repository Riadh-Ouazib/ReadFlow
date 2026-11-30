"""Génération du contenu des aides par un LLM.

Le prompt est adapté (comme prévu dans la fiche) :
  - au type d'aide choisi par le profil,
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
    (READFLOW_PREFETCH=1 pour le générer dès l'offre : plus rapide, plus coûteux).
"""
import os
import re
import time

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

DEFAULT_MODELS = {"nvidia": "nvidia/nemotron-3.5-bolt-e4b", "anthropic": "claude-haiku-5-5"}
NVIDIA_URL = "https://integrate.api.nvidia.com/v1"


def _nvidia_key() -> str | None:
    # accepte aussi l'ancienne orthographe de la variable
    return os.environ.get("NVIDIA_API_KEY") or os.environ.get("NIVIDIA_API_KEY")


def _provider() -> str:
    p = os.environ.get("READFLOW_LLM", "").lower()
    if p in ("nvidia", "anthropic", "mock"):
        return p
    if _nvidia_key():
        return "nvidia"
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "anthropic"
    return "mock"


PROVIDER = _provider()
MODEL = os.environ.get("READFLOW_MODEL") or DEFAULT_MODELS.get(PROVIDER, "")
PREFETCH = os.environ.get("READFLOW_PREFETCH", "0") == "1"
USAGE = {"calls": 0, "cache_hits": 0, "tokens_in": 0, "tokens_out": 0}
_cache: dict[tuple, str] = {}


def _make_client():
    if PROVIDER == "nvidia":
        from openai import AsyncOpenAI
        return AsyncOpenAI(base_url=NVIDIA_URL, api_key=_nvidia_key(), timeout=30, max_retries=1)
    if PROVIDER == "anthropic":
        import anthropic
        return anthropic.AsyncAnthropic()
    return None


_CLIENT = _make_client()
print(f"[ReadFlow] LLM : {PROVIDER}{' / ' + MODEL if MODEL else ''}"
      f" (pré-génération {'activée' if PREFETCH else 'désactivée'})")


def build_prompt(kind: str, doc_title: str, target_text: str, context: str,
                 term: str | None, detail: int, difficulty: float,
                 level: str = "intermediaire") -> str:
    focus = f"le terme « {term} »" if term else "le passage ciblé"
    task = TASKS[kind].format(term=term or target_text, focus=focus)
    lines = [
        f"Document : {doc_title}",
        f"Contexte :\n{context}",
        f"Passage ciblé :\n{target_text}",
    ]
    if term:
        lines.append(f"Terme sur lequel le lecteur s'est arrêté : {term}")
    lines.append(f"Tâche : {task}")
    lines.append(LEVEL_HINT.get(level, LEVEL_HINT["intermediaire"]))
    if kind != "mots_cles":
        lines.append(LENGTH[detail])
    if difficulty >= 0.85:
        lines.append("Le lecteur semble vraiment bloqué : commence par l'idée la plus simple.")
    return "\n\n".join(lines)


async def generate_help(kind: str, doc_title: str, target_text: str, context: str,
                        term: str | None, detail: int, difficulty: float,
                        level: str = "intermediaire") -> str:
    if _CLIENT is None:
        return _mock(kind, target_text, term)
    key = (kind, target_text, term, detail, level)
    if key in _cache:
        USAGE["cache_hits"] += 1
        return _cache[key]
    prompt = build_prompt(kind, doc_title, target_text, context, term, detail, difficulty, level)
    max_tokens = 150 if kind == "mots_cles" else MAX_TOKENS[detail]
    t0 = time.time()
    try:
        if PROVIDER == "nvidia":
            text, tin, tout = await _call_nvidia(prompt, max_tokens)
        else:
            text, tin, tout = await _call_anthropic(prompt, max_tokens)
    except Exception as e:   # réseau, quota, clé invalide... : on n'interrompt jamais la lecture
        print(f"[LLM] erreur {type(e).__name__}: {str(e)[:200]}")
        return _error_message(e)
    USAGE["calls"] += 1
    USAGE["tokens_in"] += tin
    USAGE["tokens_out"] += tout
    print(f"[LLM] {kind} {time.time() - t0:.1f}s {tin}->{tout} tokens "
          f"(total séance serveur : {USAGE['tokens_in']}+{USAGE['tokens_out']})")
    text = clean_output(text)
    if not text:
        return "Aucune aide n'a pu être générée pour ce passage."
    _cache[key] = text
    return text


async def _call_nvidia(prompt: str, max_tokens: int, system: str = SYSTEM) -> tuple[str, int, int]:
    r = await _CLIENT.chat.completions.create(
        model=MODEL, max_tokens=max_tokens, temperature=0.3,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    )
    text = (r.choices[0].message.content or "").strip()
    u = r.usage
    return text, (u.prompt_tokens if u else 0), (u.completion_tokens if u else 0)


async def _call_anthropic(prompt: str, max_tokens: int, system: str = SYSTEM) -> tuple[str, int, int]:
    r = await _CLIENT.messages.create(
        model=MODEL, max_tokens=max_tokens, system=system,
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
                f"« {focus_text[:60]}… ». Ajoute une clé API dans .env pour une vraie réponse.")
    parts = [f"Document : {doc_title}", f"Contexte (paragraphes lus) :\n{context}",
             f"Passage regardé au moment de la question :\n{focus_text}",
             LEVEL_HINT.get(level, LEVEL_HINT["intermediaire"])]
    if history:
        parts.append("Échanges précédents :\n" + "\n".join(f"Q : {q}\nR : {a}" for q, a in history[-3:]))
    parts.append(f"Question : {question}")
    t0 = time.time()
    try:
        if PROVIDER == "nvidia":
            text, tin, tout = await _call_nvidia("\n\n".join(parts), 400, ASSISTANT_SYSTEM)
        else:
            text, tin, tout = await _call_anthropic("\n\n".join(parts), 400, ASSISTANT_SYSTEM)
    except Exception as e:
        print(f"[LLM] erreur {type(e).__name__}: {str(e)[:200]}")
        return _error_message(e)
    USAGE["calls"] += 1
    USAGE["tokens_in"] += tin
    USAGE["tokens_out"] += tout
    print(f"[LLM] question {time.time() - t0:.1f}s {tin}->{tout} tokens")
    return clean_output(text) or "Je n'ai pas pu répondre à cette question."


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
        return "Le service d'aide est momentanément saturé. Réessaie dans quelques secondes."
    if status in (401, 403):
        return "Clé API refusée : vérifie la clé dans le fichier .env."
    if status:
        return f"Erreur de l'API ({status})."
    return "Impossible de joindre le service d'aide (connexion)."


def _mock(kind: str, target_text: str, term: str | None) -> str:
    if kind == "mots_cles":
        words = [w.strip(".,;:()") for w in target_text.split() if len(w) > 7][:4]
        return ", ".join(words) + "\n(mode hors ligne : mots-clés approximatifs)"
    subject = f"« {term} »" if term else f"« {target_text[:70]}… »"
    return f"[Mode hors ligne] {kind} pour {subject}. Ajoute une clé API dans .env pour une vraie aide."
