"""Import d'un PDF (cours, article...) vers le format de document de ReadFlow.

ReadFlow affiche lui-même le texte (chaque mot a un identifiant et une position connue),
donc on n'affiche pas le PDF : on en extrait le texte, on le nettoie, puis on l'écrit
au même format Markdown simple que les documents contrôlés :

    # Titre
    ## Section
    Paragraphe (une ligne vide entre deux paragraphes)

Le document converti est GARDÉ dans documents/uploads/ (avec le PDF d'origine) : on ne
reconvertit pas le PDF à chaque séance, et réimporter le même fichier le retrouve.

Nettoyage :
  - en-têtes / pieds de page répétés et numéros de page retirés ;
  - texte sur deux colonnes lu colonne par colonne ;
  - mots coupés en fin de ligne recollés, lignes réunies en paragraphes ;
  - titres repérés par une police plus grande (ou gras, ligne courte) ;
  - ligatures (ﬁ, ﬂ) remplacées, formules signalées par « [formule] » ;
  - les longs cours sont découpés en parties (une séance = une partie).
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import shutil
import statistics
import time
import unicodedata
from collections import Counter
from pathlib import Path

logging.getLogger("pdfminer").setLevel(logging.ERROR)      # polices incomplètes : sans conséquence ici

MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_PAGES = 200
PART_WORDS = 1200          # taille visée d'une partie (≈ 5 à 8 min de lecture)
SINGLE_MAX_WORDS = 1500    # en dessous : un seul document
EDGE = 0.08                # zone haute / basse de la page où vivent en-têtes et pieds de page
MATH_CHARS = set("=+−-×÷∑∏∫√∞≈≠≤≥∂∇αβγδεθλμσφψωΣΠΩ^_{}|<>/*")


class PdfError(ValueError):
    """Erreur montrée telle quelle au lecteur."""


# ---------------------------------------------------------------- extraction
# Accents « détachés » des vieux PDF LaTeX : « Th´eorie », « Probl`eme », « extrˆemes », « fran¸cais ».
# L'accent est stocké AVANT la lettre, parfois séparé par une espace.
_ACCENTS = {"´": "\u0301", "`": "\u0300", "ˆ": "\u0302", "¨": "\u0308", "˜": "\u0303", "¸": "\u0327",
            "\u02c6": "\u0302", "\u02dc": "\u0303", "\u02d8": "\u0306", "\u02c7": "\u030c"}
_ACC_RE = re.compile(r"(\s?)([´`ˆ¨˜¸\u02c6\u02dc\u02d8\u02c7\u0300-\u036f])\s?([A-Za-zıȷ])(?=(\w?))")


def _zipf(w: str) -> float:
    try:
        from wordfreq import zipf_frequency
    except ImportError:                              # pragma: no cover
        return 0.0
    w = w.lower()
    return max(zipf_frequency(w, "fr"), zipf_frequency(w, "en"))


def fix_accents(s: str) -> str:
    def repl(m):
        space, acc, letter, _ = m.groups()
        letter = {"ı": "i", "ȷ": "j"}.get(letter, letter)
        composed = unicodedata.normalize("NFC", letter + _ACCENTS.get(acc, acc))
        if len(composed) != 1:                     # pas de lettre accentuée possible : on ne touche à rien
            return m.group(0)
        if not space:
            return composed
        # Espace avant l'accent : fin de mot (« Universit ´e ») ou début du mot suivant (« a ´et´e ») ?
        # On garde la lecture qui donne les mots les plus courants (dictionnaire wordfreq).
        prev = re.search(r"(\w+)$", s[:m.start()])
        nxt = re.match(r"[\w´`ˆ¨˜¸\u02c6\u02dc\u0300-\u036f]*", s[m.end():]).group(0)
        nxt = fix_accents(nxt) if nxt else ""
        if not prev:
            return space + composed
        joined = _zipf(prev.group(1) + composed + nxt)
        apart = min(_zipf(prev.group(1)), _zipf(composed + nxt))
        return composed if joined > apart else space + composed
    return _ACC_RE.sub(repl, s)


def _clean_text(s: str) -> str:
    s = re.sub(r"\(cid:\d+\)", "", s)               # glyphes sans correspondance Unicode
    s = fix_accents(s)
    s = unicodedata.normalize("NFKC", s)          # ligatures ﬁ ﬂ, espaces spéciaux
    s = s.replace("­", "")                    # trait d'union conditionnel
    s = re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", s)
    return re.sub(r"[ \t]+", " ", s).strip()


def _columns(words: list[dict], width: float) -> list[list[dict]]:
    """Mise en page à deux colonnes : on cherche une bande verticale (presque) vide au centre.
    Les éléments qui la traversent (titre, en-tête, figure pleine largeur) sont lus avant
    les colonnes s'ils sont au-dessus, après sinon."""
    body = [w for w in words if EDGE < w.get("rel_top", 0.5) < 1 - EDGE]
    if len(body) < 40:
        return [words]
    bins = 100
    cover = [0] * bins
    for w in body:
        for b in range(int(w["x0"] / width * bins), min(bins, int(w["x1"] / width * bins) + 1)):
            cover[b] += 1
    tol = max(1, int(0.03 * len(body)))
    best, start = (0, None), None
    for b in range(30, 71):
        if cover[b] <= tol:
            start = b if start is None else start
            if b - start + 1 > best[0]:
                best = (b - start + 1, start)
        else:
            start = None
    if best[1] is None:
        return [words]
    split = (best[1] + best[0] / 2) / bins * width
    left = [w for w in words if w["x1"] <= split]
    right = [w for w in words if w["x0"] >= split]
    span = [w for w in words if w["x0"] < split < w["x1"]]
    if min(len(left), len(right)) < 0.25 * len(words):
        return [words]
    # une ligne qui traverse la bande : toute la ligne est pleine largeur (pas seulement le mot)
    span_tops = {round(w["top"]) for w in span}
    def on_span_line(w):
        return any(abs(round(w["top"]) - t) <= 3 for t in span_tops)
    full = [w for w in words if on_span_line(w)]
    left = [w for w in left if not on_span_line(w)]
    right = [w for w in right if not on_span_line(w)]
    cols_top = min((w["top"] for w in left + right), default=0)
    above = [w for w in full if w["top"] < cols_top]
    below = [w for w in full if w["top"] >= cols_top]
    return [g for g in (above, left, right, below) if g]


def _lines(words: list[dict]) -> list[dict]:
    words = sorted(words, key=lambda w: (round(w["top"]), w["x0"]))
    lines: list[list[dict]] = []
    for w in words:
        if lines and abs(w["top"] - lines[-1][0]["top"]) <= 3:
            lines[-1].append(w)
        else:
            lines.append([w])
    out = []
    for ws in lines:
        ws.sort(key=lambda w: w["x0"])
        text = _clean_text(" ".join(w["text"] for w in ws))
        if not text:
            continue
        sizes = [w.get("size", 0) for w in ws]
        out.append({
            "text": text, "top": min(w["top"] for w in ws), "bottom": max(w["bottom"] for w in ws),
            "x0": ws[0]["x0"], "x1": ws[-1]["x1"], "size": statistics.median(sizes),
            "bold": sum("bold" in (w.get("fontname") or "").lower() for w in ws) > len(ws) / 2,
        })
    return out


def _pattern(text: str) -> str:
    """Forme normalisée d'une ligne pour repérer les en-têtes répétés (« Page 3 » ~ « Page 4 »)."""
    return re.sub(r"\d+", "#", text.lower()).strip()


def extract_lines(pdf_bytes: bytes) -> tuple[list[list[list[dict]]], int, int]:
    """Pages -> colonnes -> lignes, en-têtes et pieds de page retirés."""
    try:
        import pdfplumber
    except ImportError as e:                         # pragma: no cover
        raise PdfError("Le module pdfplumber n'est pas installé (pip install pdfplumber).") from e
    if not pdf_bytes.startswith(b"%PDF"):
        raise PdfError("Ce fichier n'est pas un PDF.")
    pages: list[list[list[dict]]] = []
    page_heights: list[float] = []
    landscape = 0
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                raise PdfError(f"PDF trop long ({len(pdf.pages)} pages, maximum {MAX_PAGES}).")
            for page in pdf.pages:
                # x_tolerance 1.5 : sinon les espaces étroites des PDF LaTeX justifiés collent les mots
                words = page.extract_words(extra_attrs=["size", "fontname"], keep_blank_chars=False,
                                           x_tolerance=1.5)
                h = float(page.height) or 1.0
                page_heights.append(h)
                landscape += float(page.width) > h
                for w in words:
                    w["rel_top"] = w["top"] / h
                    w["rel_bottom"] = w["bottom"] / h
                pages.append([_lines(c) for c in _columns(words, float(page.width) or 1.0)])
    except PdfError:
        raise
    except Exception as e:
        raise PdfError("Impossible de lire ce PDF (fichier abîmé ou protégé).") from e
    n_pages = len(pages)

    # En-têtes / pieds de page. Une ligne est candidate si elle est tout en haut ou tout en bas
    # de la page ET séparée du texte par un écart plus grand qu'un interligne. Elle est retirée
    # si une ligne semblable (chiffres ignorés) se trouve à la même hauteur sur au moins la
    # moitié des pages, ou si c'est un simple numéro de page.
    from difflib import SequenceMatcher

    def separated(l, neighbour):
        """Ligne détachée du texte : écart plus grand qu'un interligne, ou police plus petite."""
        gap = abs(neighbour["top"] - l["bottom"]) if neighbour["top"] > l["top"] else abs(l["top"] - neighbour["bottom"])
        return gap >= 1.2 * max(l["size"], 1) or l["size"] <= 0.9 * neighbour["size"]

    def candidates(pl, h):
        # lignes à la même hauteur (date à gauche, titre au centre...) = une seule rangée
        rows: list[list[dict]] = []
        for l in sorted((l for col in pl for l in col), key=lambda l: (l["top"], l["x0"])):
            if rows and abs(l["top"] - rows[-1][0]["top"]) <= 3:
                rows[-1].append(l)
            else:
                rows.append([l])
        ls = [{"top": min(x["top"] for x in r), "bottom": max(x["bottom"] for x in r),
               "size": max(x["size"] for x in r), "text": " ".join(x["text"] for x in r),
               "ids": [id(x) for x in r]} for r in rows]
        if len(ls) < 3:
            return []
        out = []
        if separated(ls[0], ls[1]):                    # haut de page (1 ou 2 lignes)
            out.append(ls[0])
            if separated(ls[1], ls[2]) and ls[1]["size"] <= ls[0]["size"] + 0.5:
                out.append(ls[1])
        if separated(ls[-1], ls[-2]):                  # bas de page
            out.append(ls[-1])
            if separated(ls[-2], ls[-3]) and ls[-2]["size"] <= ls[-1]["size"] + 0.5:
                out.append(ls[-2])
        return out

    heights = page_heights
    cands = [candidates(pl, heights[k]) for k, pl in enumerate(pages)]
    need = max(2, -(-n_pages // 2))
    drop: set[int] = set()
    for k, cs in enumerate(cands):
        for l in cs:
            if re.fullmatch(r"(page\s*)?\d+(\s*/\s*\d+)?|[-–—]\s*\d+\s*[-–—]", l["text"].lower()):
                drop.update(l["ids"])
                continue
            pat, y = _pattern(l["text"]), l["top"] / heights[k]
            hits = 1
            for j, other in enumerate(cands):
                if j != k and any(abs(o["top"] / heights[j] - y) < 0.02
                                  and SequenceMatcher(None, pat, _pattern(o["text"])).ratio() >= 0.8
                                  for o in other):
                    hits += 1
            if n_pages >= 2 and hits >= need:
                drop.update(l["ids"])
    for pl in pages:
        for col in pl:
            col[:] = [l for l in col if id(l) not in drop]
    return pages, n_pages, landscape


# ---------------------------------------------------------------- mise en forme
def _is_math(text: str) -> bool:
    chars = [c for c in text if not c.isspace()]
    if len(chars) < 3:
        return False
    sym = sum(c in MATH_CHARS or c.isdigit() for c in chars)
    letters = sum(c.isalpha() for c in chars)
    return sym / len(chars) > 0.4 and letters < 0.5 * len(chars)


def _join(a: str, b: str) -> str:
    """Recolle deux lignes : « appren-» + « tissage » -> « apprentissage »."""
    if re.search(r"\w-$", a) and b[:1].islower():
        return a[:-1] + b
    return f"{a} {b}"


def to_markdown(pdf_bytes: bytes, filename: str = "document.pdf") -> dict:
    """PDF -> {title, markdown, pages, words, warnings}."""
    pages, n_pages, landscape = extract_lines(pdf_bytes)
    all_lines = [l for pl in pages for col in pl for l in col]
    if sum(len(l["text"].split()) for l in all_lines) < 30:
        raise PdfError("Aucun texte trouvé dans ce PDF. C'est probablement un document scanné "
                       "(une image) : la reconnaissance de caractères n'est pas encore prise en charge.")

    # taille du corps de texte = taille la plus fréquente, pondérée par la longueur des lignes
    size_w = Counter()
    for l in all_lines:
        size_w[round(l["size"] * 2) / 2] += len(l["text"])
    body = size_w.most_common(1)[0][0] or 10.0

    def heading_level(l) -> int:
        t = l["text"]
        if len(t) > 120 or len(t.split()) > 16 or t.endswith((".", ",", ";", ":")) and not l["bold"]:
            return 0
        if not re.search(r"[A-Za-zÀ-ÿ]{2}", t):
            return 0
        if l["size"] >= body * 1.6:
            return 1
        if l["size"] >= body * 1.15:
            return 2
        if l["bold"] and len(t) < 80 and not t.endswith("."):
            return 3
        return 0

    # Titre du document : la plus grande ligne de la première page
    title, skip = None, set()
    first = sorted((l for col in pages[0] for l in col), key=lambda l: l["top"]) if pages else []
    if first:
        top_size = max(l["size"] for l in first)
        # la PREMIÈRE ligne (en haut) de la plus grande taille, puis ses lignes de suite (titre sur 2-3 lignes)
        big = next(l for l in first if l["size"] >= top_size - 0.6)
        if big["size"] >= body * 1.25 and heading_level(big):
            skip.add(id(big))
            title, last = big["text"], big
            for nxt in first[first.index(big) + 1:][:2]:
                if abs(nxt["size"] - big["size"]) < 0.6 and nxt["top"] - last["bottom"] < big["size"]:
                    title, last = f"{title} {nxt['text']}", nxt
                    skip.add(id(nxt))
                else:
                    break
    if not title:
        title = re.sub(r"[_-]+", " ", Path(filename).stem).strip() or "Document importé"

    blocks: list[tuple[str, str]] = []       # ("h2"|"h3"|"p"|"math", texte)
    para: list[str] = []
    prev = None
    gaps = [b["top"] - a["bottom"] for pl in pages for col in pl for a, b in zip(col, col[1:])
            if 0 < b["top"] - a["bottom"] < 3 * body]
    line_gap = statistics.median(gaps) if gaps else body * 0.3

    def flush():
        nonlocal para
        if para:
            text = para[0]
            for nxt in para[1:]:
                text = _join(text, nxt)
            blocks.append(("p", text))
        para = []

    for pl in pages:
        for col in pl:
            right = max((l["x1"] for l in col), default=0)
            left = min((l["x0"] for l in col), default=0)
            width = max(1.0, right - left)
            prev = prev_head = None
            for l in col:
                if id(l) in skip:
                    continue
                lvl = heading_level(l)
                if lvl:
                    flush()
                    kind = "h2" if lvl <= 2 else "h3"
                    # titre de section sur plusieurs lignes : on le recolle
                    if (prev_head is not None and blocks and blocks[-1][0] == kind
                            and abs(l["size"] - prev_head["size"]) < 0.6
                            and 0 <= l["top"] - prev_head["bottom"] < l["size"]):
                        blocks[-1] = (kind, _join(blocks[-1][1], l["text"]))
                    else:
                        blocks.append((kind, l["text"]))
                    prev, prev_head = None, l
                    continue
                prev_head = None
                if _is_math(l["text"]):
                    flush()
                    if not blocks or blocks[-1][0] != "math":
                        blocks.append(("math", "[formule]"))
                    prev = None
                    continue
                if prev is not None:
                    gap = l["top"] - prev["bottom"]
                    short_prev = prev["x1"] < right - 0.15 * width
                    indent = l["x0"] > left + 0.03 * width and l["x0"] - prev["x0"] > 8
                    if gap > line_gap + 0.6 * body or (short_prev and prev["text"].endswith((".", "!", "?", ":"))) \
                            or (indent and prev["text"].endswith((".", "!", "?", ":"))):
                        flush()
                para.append(l["text"])
                prev = l
            # une colonne / page se termine : le paragraphe continue seulement si la phrase est coupée
            if para and para[-1].endswith((".", "!", "?", ":", "»")):
                flush()
    flush()

    # nettoyage final : fragments trop courts (numéros, étiquettes de figure)
    out: list[str] = [f"# {title}"]
    warnings: list[str] = []
    n_math = 0
    for kind, text in blocks:
        text = text.lstrip("#").strip()
        if not text:
            continue
        if kind == "p" and len(text.split()) < 3 and not text.endswith((".", "!", "?")):
            continue
        if kind == "math":
            n_math += 1
        out.append({"h2": "## ", "h3": "### "}.get(kind, "") + text)
    markdown = "\n\n".join(out) + "\n"
    words = sum(len(b.split()) for b in out[1:] if not b.startswith("#"))
    if n_math:
        warnings.append(f"{n_math} formule(s) remplacée(s) par « [formule] ».")
    if n_pages and landscape > n_pages / 2 and words / n_pages < 150:
        warnings.append("Ce PDF ressemble à des diapositives : le texte est souvent haché en listes. "
                        "Relisez l'aperçu, ou préférez un polycopié rédigé.")
    elif n_pages and words / n_pages < 60:
        warnings.append("Peu de texte par page : vérifiez que rien ne manque (images, schémas, PDF scanné ?).")
    if words > SINGLE_MAX_WORDS:
        warnings.append(f"Document long ({words} mots) : il sera découpé en parties d'environ "
                        f"{PART_WORDS} mots, une par séance.")
    return {"title": title, "markdown": markdown, "pages": n_pages, "words": words, "warnings": warnings}


# ---------------------------------------------------------------- découpage et stockage
def split_parts(markdown: str) -> tuple[str, list[str]]:
    """Découpe un long document en parties aux frontières de sections (puis de paragraphes).
    Retourne (titre, [markdown de chaque partie, sans la ligne de titre])."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", markdown) if b.strip()]
    title = "Document importé"
    if blocks and blocks[0].startswith("# "):
        title = blocks.pop(0)[2:].strip()
    n_words = lambda b: 0 if b.startswith("#") else len(b.split())  # noqa: E731
    total = sum(n_words(b) for b in blocks)
    if total <= SINGLE_MAX_WORDS:
        return title, ["\n\n".join(blocks)]
    parts, cur, cur_n = [], [], 0
    for b in blocks:
        is_section = b.startswith("## ")
        # on coupe avant une nouvelle section si la partie est déjà bien remplie,
        # ou au milieu d'une section très longue (entre deux paragraphes)
        if cur_n and ((is_section and cur_n >= 0.6 * PART_WORDS) or cur_n + n_words(b) > 1.4 * PART_WORDS):
            parts.append(cur)
            cur, cur_n = [], 0
        cur.append(b)
        cur_n += n_words(b)
    if cur:
        if parts and cur_n < 0.3 * PART_WORDS:    # petite fin : rattachée à la partie précédente
            parts[-1].extend(cur)
        else:
            parts.append(cur)
    # une partie qui ne contient que des titres n'a pas de sens
    parts = [p for p in parts if any(not b.startswith("#") for b in p)]
    return title, ["\n\n".join(p) for p in parts]


def slug(text: str, n: int = 40) -> str:
    s = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:n].strip("-") or "document"


def pdf_hash(pdf_bytes: bytes) -> str:
    return hashlib.sha1(pdf_bytes).hexdigest()[:8]


class UploadStore:
    """documents/uploads/ :
        <id>.md            document (ou <id>-p1.md, <id>-p2.md ... si découpé)
        <id>.pdf           PDF d'origine
        <id>.json          métadonnées (titre, fichier, date, cours, affichage, parties)
        <id>-diapos/       mode diapos : slides.json (mots et positions) et images des pages
        drafts/<hash>.*    import en cours (avant validation de l'aperçu)"""

    def __init__(self, folder: Path):
        self.dir = folder
        self.drafts = folder / "drafts"

    def _meta_files(self):
        return sorted(self.dir.glob("*.json")) if self.dir.exists() else []

    def find_by_hash(self, h: str) -> dict | None:
        for m in self._meta_files():
            meta = json.loads(m.read_text(encoding="utf-8"))
            if meta.get("hash") == h:
                return meta
        return None

    def save_draft(self, pdf_bytes: bytes, result: dict, filename: str) -> str:
        self.drafts.mkdir(parents=True, exist_ok=True)
        now = time.time()
        for old in self.drafts.iterdir():                 # brouillons abandonnés (> 1 jour)
            if now - old.stat().st_mtime > 86400:
                old.unlink(missing_ok=True)
        h = pdf_hash(pdf_bytes)
        (self.drafts / f"{h}.pdf").write_bytes(pdf_bytes)
        (self.drafts / f"{h}.json").write_text(json.dumps(
            {"hash": h, "filename": filename, "pages": result["pages"], "slides": result.get("slides")},
            ensure_ascii=False), encoding="utf-8")
        return h

    def groups(self) -> list[dict]:
        return [json.loads(m.read_text(encoding="utf-8")) for m in self._meta_files()]

    def meta_of(self, doc_id: str) -> dict | None:
        base = self.group_of(doc_id)
        return json.loads((self.dir / f"{base}.json").read_text(encoding="utf-8")) if base else None

    def _write_meta(self, meta: dict):
        (self.dir / f"{meta['id']}.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

    def set_course(self, doc_id: str, course: str) -> dict:
        meta = self.meta_of(doc_id)
        if not meta:
            raise PdfError("Seuls les PDF importés peuvent être déplacés.")
        meta["course"] = course
        self._write_meta(meta)
        return meta

    def finalize(self, draft: str, title: str, markdown: str, course: str | None = None) -> dict:
        if not re.fullmatch(r"[0-9a-f]{8}", draft or ""):
            raise PdfError("Import introuvable : recommencez l'import du PDF.")
        dmeta_path, dpdf = self.drafts / f"{draft}.json", self.drafts / f"{draft}.pdf"
        if not dmeta_path.exists():
            raise PdfError("Import expiré : recommencez l'import du PDF.")
        dmeta = json.loads(dmeta_path.read_text(encoding="utf-8"))
        title = " ".join((title or "").split())[:150] or "Document importé"
        slides = dmeta.get("slides")
        parts = [] if slides else self._parts(title, markdown)
        base = f"pdf-{slug(title)}-{draft}"
        old = self.find_by_hash(draft)                     # réimport du même PDF : on remplace
        if old:
            course = course or old.get("course")
            self.delete(old["id"])
        self.dir.mkdir(parents=True, exist_ok=True)
        if slides:
            self._write_slides(base, slides)
        ids = self._write_parts(base, title, parts)
        if dpdf.exists():
            dpdf.replace(self.dir / f"{base}.pdf")
        meta = {"id": base, "hash": draft, "title": title, "filename": dmeta.get("filename"),
                "pages": dmeta.get("pages"), "parts": ids, "created": time.strftime("%Y-%m-%d %H:%M"), "course": course,
                "display": "diapos" if slides else "texte"}
        self._write_meta(meta)
        dmeta_path.unlink(missing_ok=True)
        return meta

    @staticmethod
    def _parts(title: str, markdown: str) -> list[str]:
        body = re.sub(r"^# .*\n?", "", markdown.strip(), count=1) if markdown.strip().startswith("# ") else markdown
        _, parts = split_parts(f"# {title}\n\n{body}")
        if not parts or not sum(len(p.split()) for p in parts) >= 20:
            raise PdfError("Le texte est trop court pour une séance de lecture.")
        return parts

    def _write_parts(self, base: str, title: str, parts: list[str]) -> list[str]:
        ids = []
        for i, p in enumerate(parts, 1):
            doc_id = base if len(parts) == 1 else f"{base}-p{i}"
            part_title = title if len(parts) == 1 else f"{title} (partie {i}/{len(parts)})"
            (self.dir / f"{doc_id}.md").write_text(f"# {part_title}\n\n{p}\n", encoding="utf-8")
            ids.append(doc_id)
        return ids

    def slides_dir(self, base: str) -> Path:
        return self.dir / f"{base}-diapos"

    def _write_slides(self, base: str, slides: dict):
        self.slides_dir(base).mkdir(parents=True, exist_ok=True)
        (self.slides_dir(base) / "slides.json").write_text(json.dumps(slides, ensure_ascii=False), encoding="utf-8")

    def set_display(self, doc_id: str, display: str) -> dict:
        """Change l'affichage. Ce qui a déjà été préparé (texte corrigé, diapos) est gardé."""
        from .slides import extract_slides
        meta = self.meta_of(doc_id)
        if not meta or display not in ("texte", "diapos"):
            raise PdfError("Affichage impossible pour ce document.")
        pdf = self.dir / f"{meta['id']}.pdf"
        if display == "diapos" and not (self.slides_dir(meta["id"]) / "slides.json").exists():
            self._write_slides(meta["id"], extract_slides(pdf.read_bytes()))
        if display == "texte" and not meta["parts"]:
            text = to_markdown(pdf.read_bytes(), meta.get("filename") or "document.pdf")["markdown"]
            meta["parts"] = self._write_parts(meta["id"], meta["title"], self._parts(meta["title"], text))
        meta["display"] = display
        self._write_meta(meta)
        return meta

    def group_of(self, doc_id: str) -> str | None:
        """Identifiant de l'import auquel appartient un document (ou None)."""
        base = re.sub(r"-p\d+$", "", doc_id)
        return base if (self.dir / f"{base}.json").exists() else None

    def delete(self, base: str) -> bool:
        meta_path = self.dir / f"{base}.json"
        if not meta_path.exists():
            return False
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        for doc_id in meta.get("parts", []):
            (self.dir / f"{doc_id}.md").unlink(missing_ok=True)
        (self.dir / f"{base}.pdf").unlink(missing_ok=True)
        shutil.rmtree(self.slides_dir(base), ignore_errors=True)
        meta_path.unlink()
        return True
