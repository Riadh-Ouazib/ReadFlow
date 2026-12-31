"""SITUATION : pourquoi ce lecteur bloque-t-il sur cette phrase ?

La probabilité de difficulté (difficulty.py) dit QU'IL y a un problème. Ici on cherche LEQUEL, en
croisant le regard, le texte et ce que le profil sait du lecteur. Chaque situation reçoit des points :

             regard (0 à 2)                              texte (0 ou 1)        lecteur
  terme      2  le temps en trop est sur UN mot          1  mot rare           0 point si le terme est connu
  phrase     1 ou 2  relectures de la phrase             1  phrase complexe
  lien       2  retour à la phrase d'avant               1  « Il… », « Ce… »
  idee       2  le temps en trop est sur QUELQUES mots   1  formule
  passage    2  une autre phrase du bloc a déjà bloqué   1  bloc dense         termes connus non comptés

Le regard pèse deux fois plus que le texte : le texte est le même pour tous, le regard est celui de CE
lecteur. La situation qui a le plus de points l'emporte. À égalité, on ne devine pas : l'offre montre
deux boutons et c'est le lecteur qui tranche.

HELPS donne les aides possibles par situation et leur point de départ, une loi Beta(a, b). Le profil
les corrige ensuite pour chaque couple (situation, lecteur) : voir profile.py.
"""
import re

from .document import clean_word
from .text_analysis import TOOL_WORDS, hard_terms

FIRST, SECOND, OTHER = (3.0, 2.0), (2.5, 2.5), (2.0, 3.0)      # bénéfice de départ : 0,60 / 0,50 / 0,40

HELPS = {
    "terme": {"definition": FIRST, "exemple": SECOND, "explication": OTHER},
    "phrase": {"reformulation": FIRST, "explication": SECOND, "exemple": OTHER, "mots_cles": OTHER},
    "lien": {"rappel": FIRST, "explication": SECOND, "reformulation": OTHER},
    "idee": {"exemple": FIRST, "explication": SECOND, "reformulation": OTHER},
    "passage": {"resume": FIRST, "mots_cles": SECOND, "explication": OTHER},
}
LABELS = {
    "terme": "Un terme inconnu", "phrase": "Une phrase difficile", "lien": "Un lien avec la phrase d'avant",
    "idee": "Une idée abstraite ou une formule", "passage": "Tout un passage difficile",
}
# Situation à laquelle rattacher une aide demandée par son nom, si elle ne va pas avec la situation observée.
HOME = {"definition": "terme", "reformulation": "phrase", "explication": "phrase", "rappel": "lien",
        "exemple": "idee", "resume": "passage", "mots_cles": "passage"}

COMMON_WORD = 5.5        # au-dessus (zipf), un mot n'est jamais « le terme qui bloque »
DENSE_TERMS = 3          # nombre de termes inconnus qui rend un paragraphe ou une diapo dense
_LETTERS = re.compile(r"[^\W\d_]{2,}")


def situation_of(kind: str, observed: str) -> str:
    """Situation à créditer quand le lecteur demande lui-même l'aide `kind`."""
    return observed if kind in HELPS.get(observed, {}) else HOME[kind]


def _clues(state, sid: str) -> dict:
    """Les faits observés, avant tout calcul de points (gardés dans le journal)."""
    doc, st = state.doc, state.stats[sid]
    s = doc["sentences"][sid]
    info = s.get("info", {})
    hard = hard_terms(doc, sid, state.level, state.knows)
    others = [x for x in doc["paragraphs"][s["para"]]["sentences"] if x != sid]
    focus = state.focus_words(sid)
    stare = focus[0] if len(focus) == 1 else None
    word = doc["words"].get(stare, {})
    token = clean_word(word.get("text", ""))
    if not _LETTERS.search(token) or word["zipf"] >= COMMON_WORD or token.lower() in TOOL_WORDS:
        stare = None                                      # un nombre ou un mot-outil n'est pas un terme
    elif state.knows(token):
        stare = None                                      # il connaît déjà ce mot
    term = stare or (hard[0][1] if hard else None)        # le mot fixé longtemps, sinon le plus rare
    return {
        "stare": stare,
        "term": term,
        "word": clean_word(doc["words"][term]["text"]) if term else None,
        "rare": bool(hard) and (not stare or stare in {wid for _, wid, _ in hard}),
        "rereads": st.regressions, "complex": bool(info.get("complex")),
        "back": st.back_out, "link": bool(info.get("link")),
        "stops": len(focus) if len(focus) > 1 else 0, "formula": bool(info.get("formula")),
        "hard_before": any(x in state.difficult for x in others),
        "dense": len({t for x in [sid, *others] for t, _, _ in hard_terms(doc, x, state.level, state.knows)})
        >= DENSE_TERMS if others else False,
    }


def _points(c: dict) -> dict[str, int]:
    return {
        "terme": 2 * bool(c["stare"]) + c["rare"],         # un terme connu n'est ni « stare » ni « rare »
        "phrase": min(2, c["rereads"]) + c["complex"],
        "lien": 2 * bool(c["back"]) + c["link"],
        "idee": 2 * bool(c["stops"]) + c["formula"],
        "passage": (2 + c["dense"]) if c["hard_before"] else 0,
    }


def diagnose(state, sid: str) -> dict:
    """{name, target, points, clues, other} ; other = l'autre situation en cas d'égalité, sinon None."""
    clues = _clues(state, sid)
    points = _points(clues)
    best = max(points.values())
    # Aucun indice : la phrase. À égalité, l'ordre compte peu : l'offre montre les deux.
    names = [n for n in points if points[n] == best] if best else ["phrase"]
    para = state.doc["sentences"][sid]["para"]

    def target(name):
        level = {"terme": "word", "passage": "paragraph"}.get(name, "sentence")
        return {"level": level, "sent_id": sid, "para_id": para, "word_id": clues["term"] if name == "terme" else None}
    first, *rest = [{"name": n, "target": target(n)} for n in names]
    return {**first, "points": points, "clues": clues, "other": rest[0] if rest else None}


def explain(d: dict, slide: bool = False) -> str:
    """« Pourquoi cette aide ? » : une phrase tirée des faits observés, sans interpréter le lecteur."""
    c, name = d["clues"], d["name"]
    if name == "terme":
        rare = ", un terme rare" if c["rare"] else ""
        return f"Vous avez passé du temps sur « {c['word']} »{rare}." if c["stare"] else \
            f"Cette phrase contient un terme rare : « {c['word']} »."
    if name == "lien":
        return "Vous avez relu la phrase d'avant" + (", à laquelle celle-ci renvoie." if c["link"] else ".") \
            if c["back"] else "Cette phrase renvoie à celle d'avant."
    if name == "idee":
        where = "cette formule" if c["formula"] else "cette phrase"
        return f"Vous avez fait plusieurs longs arrêts sur {where}." if c["stops"] else \
            "Cette phrase contient une formule."
    if name == "passage":
        return f"C'est un nouveau point difficile dans {'cette diapo' if slide else 'ce paragraphe'}."
    if c["rereads"]:
        return "Vous avez relu cette phrase" + (", qui est longue ou complexe." if c["complex"] else ".")
    return "Vous avez passé plus de temps que d'habitude sur cette phrase."
