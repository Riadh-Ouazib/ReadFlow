"""CONTEXTE DU TEXTE : ce qui peut bloquer un lecteur dans une phrase, avant même qu'il la lise.

Des règles simples, sans LLM : elles sont explicables, stables et gratuites. Elles tournent une fois,
quand le document est ouvert (quelques millisecondes), et ajoutent à chaque phrase :

  info = {"terms":   [(terme, mot)],   # mots rares ou sigles, à croiser avec le niveau du lecteur
          "complex": bool,             # construction difficile (longueur, liaisons, négation)
          "link":    bool,             # renvoie à la phrase d'avant (« Il… », « Cette limite… »)
          "formula": bool}             # symboles à décoder

Le regard dit QUE le lecteur bloque ; ces étiquettes aident à savoir POURQUOI (voir situation.py).
Limites : rare ne veut pas dire difficile, et les règles sur la phrase marchent moins bien sur les
diapos, faites de morceaux de phrases. Mesure : tools/check_text_rules.py.
"""
import re
from functools import lru_cache
from typing import Callable

from .document import clean_word

try:
    from wordfreq import zipf_frequency
except ImportError:                      # sans wordfreq : aucun mot n'est jugé rare
    zipf_frequency = None

# Fréquence (échelle zipf, 0 à 8) sous laquelle un mot est « rare » pour ce niveau.
RARE = {"debutant": 3.5, "intermediaire": 3.0, "avance": 2.5}
RARE_SPAN = 1.5          # un mot 1,5 point sous le seuil pèse 1 ; juste sous le seuil, presque 0
ACRONYM_BONUS = 1.0      # un sigle est opaque même s'il est un peu plus fréquent
UNKNOWN_FREQ = 1.5       # mot absent du lexique
ENGLISH_PENALTY = 1.0    # un mot anglais courant (« learning ») n'est pas un terme rare
MIN_TERM = 4

LONG, VERY_LONG = 25, 30  # mots
LINKERS = {"qui", "que", "qu", "dont", "où", "laquelle", "lequel", "lesquels", "lesquelles", "duquel", "si", "sauf",
           "car", "mais", "donc", "alors", "puisque", "lorsque", "lorsqu", "quand", "tandis", "bien", "quoique",
           "cependant", "toutefois", "pourtant", "tout"}

# Mots-outils un peu moins fréquents que « donc » ou « avec » : s'arrêter dessus ne dit pas que le mot est inconnu.
# Une liste, et pas un seuil de fréquence plus bas : « attention » ou « poids » sont aussi courants, mais peuvent
# avoir un sens technique.
TOOL_WORDS = frozenset("""
    afin ailleurs auparavant auquel aussitôt autant autrefois autrui auxquelles auxquels bientôt celle-ci celles celles-ci
    celui-ci certaines certains certes ceux-ci chacun chacune cependant davantage dedans dehors depuis derrière désormais
    desquels dessous dessus devant duquel ensuite envers environ grâce hormis jadis jusque laquelle lequel lesquelles
    lesquels longtemps lors lorsque malgré moindre néanmoins outre parfois parmi plupart plusieurs plutôt pourtant presque
    puisque quasi quasiment quelconque quelquefois quelques quoique sauf selon soudain souvent surtout tandis tantôt tard
    tellement toutefois vers voire volontiers au-delà au-dessous au-dessus peut-être
    absolument actuellement apparemment automatiquement autrement carrément certainement clairement complètement
    considérablement constamment contrairement correctement difficilement directement également effectivement
    entièrement essentiellement évidemment éventuellement exactement exclusivement extrêmement facilement finalement
    forcément fortement fréquemment généralement globalement habituellement heureusement immédiatement initialement
    justement largement légèrement lentement librement malheureusement massivement naturellement nécessairement nettement
    normalement notamment parfaitement particulièrement partiellement pleinement pratiquement précédemment précisément
    principalement probablement profondément progressivement proprement purement rapidement rarement récemment réellement
    régulièrement relativement respectivement seulement simplement spécialement strictement suffisamment
    systématiquement totalement uniquement véritablement visiblement vraisemblablement
""".split())

# Pluriels, féminins et conjugaisons courantes : terminaison -> forme de base.
ENDINGS = (("ées", "é"), ("ée", "é"), ("es", ""), ("s", ""), ("e", ""), ("x", ""),
           *((end, "er") for end in ("ent", "ait", "aient", "erait", "eraient", "ant", "ons", "é", "ée", "és", "ées", "e", "es")),
           ("issent", "ir"), ("issait", "ir"), ("irait", "ir"), ("issant", "ir"), ("vant", "dre"))

_LETTERS = re.compile(r"[a-zà-öø-ÿœæ]+(?:-[a-zà-öø-ÿœæ]+)*$", re.I)
_ACRONYM = re.compile(r"[A-Z][A-Z0-9]{1,6}s?$")
_ELISION = re.compile(r"\b(qu|lorsqu|puisqu|jusqu)['’]", re.I)
_NEGATION = re.compile(r"\b(?:ne|sans|aucune?|jamais|sauf|excepté)\b|\bn['’]", re.I)
_REFERS = re.compile(
    r"(?:s['’])?(?:ils?|elles?)\b|(?:celui|celle|ceux|celles)-(?:ci|là)\b|(?:cela|ceci|ce|cet|cette|ces)\b"
    r"|ce(?:tte)? derni|les deux\b|(?:donc|ainsi|par conséquent|par ailleurs|cependant|toutefois|pourtant|mais|or"
    r"|en effet|de même|à l['’]inverse)\b", re.I)
_CONNECTOR = re.compile(r"(?:donc|ainsi|par|cependant|toutefois|pourtant|mais|or|en effet|de même|à l['’]inverse)\b", re.I)
_POINTS_BACK = re.compile(r"\b(?:ce|cet|cette|ces)\s+(?!(?:qui|que|dont|qu|sont|n|ne|à)\b)\w{3,}|\b(?:le|la|les) précédente?s?\b", re.I)
_IMPERSONAL = re.compile(r"(?:s['’])?il (?:n['’]|ne |en )?(?:faut|faudra|fallait|est (?:possible|important|nécessaire|utile"
                         r"|difficile|courant|clair)|y a|y avait|s['’]agit|existe|suffit|convient)\b", re.I)
_FORMULA = re.compile(r"[=←∇∂∑∏√∞∫∈≤≥≈∝±αβγδεηθλμπρσφψωΔΣΩ]|(?<![\w’'])[A-Za-zÀ-ÿ]\([^)]+\)")


@lru_cache(maxsize=20_000)
def frequency(word: str) -> float:
    """Fréquence du mot, ou de sa forme de base si elle est plus courante (« surestiment » -> « surestimer »)."""
    if zipf_frequency is None:
        return 8.0
    w = word.lower()
    forms = {w}
    for end, base in ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 3:
            forms.add(w[: len(w) - len(end)] + base)
    fr = max(zipf_frequency(f, "fr") for f in forms)
    return max(fr, zipf_frequency(w, "en") - ENGLISH_PENALTY, UNKNOWN_FREQ)


def _term(token: str, first: bool) -> str | None:
    """Le mot nettoyé s'il peut être un terme : pas un nombre, ni un nom propre."""
    w = clean_word(token)
    if _ACRONYM.match(w):
        return w.lower()
    if len(w) < MIN_TERM or not _LETTERS.match(w) or (w[0].isupper() and not first):
        return None
    return w.lower()


def _is_complex(text: str, n_words: int) -> bool:
    """Au moins 2 points : phrase longue (très longue : 2), deux mots de liaison, négation ou exception."""
    tokens = [t.strip(".,;:!?()«»\"").lower() for t in _ELISION.sub(r"\1 ", text).split()]
    points = (n_words >= LONG) + (n_words >= VERY_LONG)
    return points + (sum(t in LINKERS for t in tokens) >= 2) + bool(_NEGATION.search(text)) >= 2


def _needs_previous(text: str) -> bool:
    """La phrase renvoie-t-elle à la précédente ? Au début (« Il… », « Par conséquent… ») ou par un
    démonstratif (« ces poids », « ce phénomène »). Dans une liste (« il … ; »), « il » reprend le sujet de la
    liste, pas l'élément d'avant."""
    if _POINTS_BACK.search(text):
        return True
    return bool(_REFERS.match(text)) and not _IMPERSONAL.match(text) and not text.rstrip().endswith(";")


def link_words(text: str) -> str | None:
    """Les mots qui désignent quelque chose de la phrase d'avant (« Ces scores », « Il »), pour l'aide « Rappel du
    lien ». Un connecteur (« Mais ») relie les phrases, mais ne désigne rien."""
    m = _POINTS_BACK.search(text) or (None if _IMPERSONAL.match(text) else _REFERS.match(text))
    return m.group(0) if m and not _CONNECTOR.match(m.group(0)) else None


def analyse(doc: dict) -> dict:
    """Ajoute `info` à chaque phrase (et la fréquence des termes possibles aux mots)."""
    words, previous = doc["words"], None
    for s in doc["sentences"].values():
        text, terms, seen = s["text"], [], set()
        for i, wid in enumerate(s["words"]):
            term = _term(words[wid]["text"], first=i == 0)
            if term and term not in seen and (f := _rarity(words[wid]["text"], term)) < max(RARE.values()):
                seen.add(term)
                words[wid]["freq"] = f
                terms.append((term, wid))
        s["info"] = {
            "terms": terms,
            "complex": s.get("kind") != "title" and _is_complex(text, len(s["words"])),
            "link": previous is not None and _needs_previous(text.lstrip("•▪■–-— ")),
            "formula": bool(_FORMULA.search(text)),
        }
        previous = s
    return doc


def _rarity(token: str, term: str) -> float:
    return frequency(term) - (ACRONYM_BONUS if _ACRONYM.match(clean_word(token)) else 0)


def singular(term: str) -> str:
    return term[:-1] if len(term) > 4 and re.search(r"[^suioa]s$|[ae]ux$", term) else term


def hard_terms(doc: dict, sid: str, level: str, knows: Callable[[str], bool]) -> list[tuple[str, str, float]]:
    """Termes rares pour ce niveau, que CE lecteur ne connaît pas encore : (terme, mot, poids 0 à 1),
    du plus rare au moins rare."""
    limit = RARE.get(level, RARE["intermediaire"])
    out = [(t, wid, round(min(1.0, (limit - doc["words"][wid]["freq"]) / RARE_SPAN), 3))
           for t, wid in doc["sentences"][sid].get("info", {}).get("terms", [])
           if doc["words"][wid]["freq"] < limit and not knows(t) and not knows(singular(t))]
    return sorted(out, key=lambda x: -x[2])
