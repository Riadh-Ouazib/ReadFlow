"""Mode « diapos » : on affiche l'image de la page, et on garde le texte et la position des mots.

Tout vient du PDF lui-même (jamais de l'image) : chaque mot a donc une position exacte, que le
navigateur superpose à l'image. Correspondance avec le reste de ReadFlow :

    diapo = « paragraphe »      bloc (titre, puce, légende) = « phrase »

La séance, le score de difficulté et les aides marchent ainsi sans cas particulier.

Regroupement des mots :
  1. des mots proches sur une même hauteur forment une ligne ; une ligne ne traverse pas le bord
     gauche d'une image (sinon la légende d'un schéma se mélange au texte voisin) ;
  2. des lignes proches, alignées et de même taille forment un bloc. Une puce commence un bloc.
     Beaucoup de PDF (Beamer) ne montrent pas leurs puces : un retrait, une ligne finie avant la
     marge, une ponctuation finale ou un trait de tableau séparent aussi deux blocs ;
  3. textes tournés, pieds de page répétés et numéros de page sont ignorés ;
  4. un bloc de plus de 45 mots est coupé à la fin d'une phrase.
"""
import io
import json
import re
import statistics
import threading
from collections import Counter
from pathlib import Path

from .document import word_cost
from .pdf_import import MAX_PAGES, PdfError, _clean_text, _pattern
from .text_analysis import analyse

MAX_BLOCK_WORDS = 45
MIN_AUTO_WORDS = 3            # en dessous, un bloc ne déclenche jamais d'aide automatique
CONTEXT_WORDS = 120           # texte de la diapo donné au LLM
EDGE = 0.12                   # haut et bas de page, où vivent les en-têtes et les numéros
IMAGE_WIDTH = 1600            # pixels ; environ 55 à 180 Ko par page

MARKER = re.compile(r"^([•▪■❑–\-‣◦●○►▶✓➢*]|\(?\d{1,2}[.)]|\[\d{1,3}\])$")      # puce, « 2. », « [3] »
PAGE_NUMBER = re.compile(r"^(page\s*)?\d+(\s*(/|sur)\s*\d+)?$", re.I)
LETTERS = re.compile(r"[^\W\d_]{2}")
_PDFIUM = threading.Lock()    # pdfium ne supporte pas deux appels en même temps


def _open_pdfium(source):
    import pypdfium2
    try:
        return pypdfium2.PdfDocument(source)
    except pypdfium2.PdfiumError as e:
        raise PdfError("Impossible de lire ce PDF (fichier abîmé ou protégé).") from e


def looks_like_slides(pdf_bytes: bytes) -> bool:
    """Pages en largeur, avec peu de mots."""
    with _PDFIUM:
        pdf = _open_pdfium(pdf_bytes)
        try:
            wide = words = 0
            for page in pdf:
                w, h = page.get_size()
                wide += w > h
                words += len(page.get_textpage().get_text_range().split())
            n = len(pdf)
        finally:
            pdf.close()
    return n > 0 and wide > n / 2 and words / n < 150


def render_page(pdf_path: Path, page: int, out: Path):
    """Image de la page (1 = première), écrite une seule fois."""
    with _PDFIUM:
        pdf = _open_pdfium(pdf_path)
        try:
            p = pdf[page - 1]
            image = p.render(scale=IMAGE_WIDTH / p.get_width()).to_pil().convert("RGB")
        finally:
            pdf.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(f".{threading.get_ident()}.tmp")
    image.save(tmp, "WEBP", quality=82)
    tmp.replace(out)


# ---------------------------------------------------------------- mots -> lignes -> blocs
def _read_page(page) -> dict:
    left, top, right, bottom = page.cropbox
    words = []
    for w in page.extract_words(x_tolerance=1.5, extra_attrs=["size", "upright"]):
        text = _clean_text(w["text"])
        if text and w["upright"] and w["x0"] >= left - 1 and w["x1"] <= right + 1 \
                and w["top"] >= top - 1 and w["bottom"] <= bottom + 1:
            words.append({"text": text, **{k: w[k] for k in ("x0", "x1", "top", "bottom", "size")}})
    width = right - left
    pictures = [i for i in page.images if 0.12 * width < i["x1"] - i["x0"] < 0.9 * width]
    marks = [o for o in page.curves + page.rects + page.images
             if 1 < o["x1"] - o["x0"] < 14 and 1 < o["bottom"] - o["top"] < 14]

    def crosses_picture(a: float, b: float, y: float, h: float) -> bool:
        """Grand blanc au bord d'une image (ou juste au-dessus / au-dessous : sa légende)."""
        return b - a > 0.45 * h and any(i["top"] - 3 * h <= y <= i["bottom"] + 3 * h
                                        and a <= i["x0"] + 4 and b >= i["x0"] - 4 for i in pictures)

    lines: list[dict] = []
    for w in sorted(words, key=lambda w: w["x0"]):
        h, cy = w["bottom"] - w["top"], (w["top"] + w["bottom"]) / 2
        best = None
        for l in lines:
            big = max(h, l["h"])
            reach = 2.0 if len(l["words"]) == 1 and MARKER.match(l["words"][0]["text"]) else 1.0
            if (abs(cy - l["cy"]) < 0.6 * big and -0.5 * h <= w["x0"] - l["x1"] < reach * big
                    and not crosses_picture(l["x1"], w["x0"], cy, big) and (best is None or l["x1"] > best["x1"])):
                best = l
        if best is None:
            lines.append({"words": [w], "cy": cy, "h": h, **{k: w[k] for k in ("x0", "x1", "top", "bottom")}})
            continue
        best["words"].append(w)
        best["x1"] = max(best["x1"], w["x1"])
        best["top"], best["bottom"] = min(best["top"], w["top"]), max(best["bottom"], w["bottom"])
        if h > best["h"]:
            best["h"], best["cy"] = h, cy
    for l in lines:
        l["text"] = " ".join(w["text"] for w in l["words"])
        l["size"] = statistics.median(w["size"] for w in l["words"])
        marker = MARKER.match(l["words"][0]["text"]) and len(l["words"]) > 1
        l["text_x0"] = l["words"][1]["x0"] if marker else l["x0"]
        l["bullet"] = bool(marker) or any(
            0 <= l["x0"] - m["x1"] < 1.6 * l["h"] and abs((m["top"] + m["bottom"]) / 2 - l["cy"]) < 0.5 * l["h"]
            for m in marks)
    return {"left": left, "top": top, "w": width, "h": bottom - top, "pictures": pictures,
            "rules": [e for e in page.edges if e["orientation"] == "h"],
            "lines": sorted(lines, key=lambda l: (l["top"], l["x0"])),
            "right": max((l["x1"] for l in lines), default=right)}


def _drop_footers(pages: list[dict], body: float):
    """Lignes identiques (chiffres ignorés) à la même hauteur sur au moins 40 % des pages, et
    numéros de page. Un titre, plus gros que le texte, n'est jamais retiré."""
    def edge_key(page, l):
        y = (l["cy"] - page["top"]) / page["h"]
        return (_pattern(l["text"]), round(y, 2)) if (y < EDGE or y > 1 - EDGE) and l["size"] < 1.25 * body else None

    seen = Counter(k for p in pages for k in {edge_key(p, l) for l in p["lines"]} if k)
    need = max(3, 0.4 * len(pages))

    def keep(page, l):
        k = edge_key(page, l)
        if k is None:
            return True
        pat, y = k
        repeated = sum(seen[(pat, round(y + d, 2))] for d in (-0.01, 0, 0.01)) >= need
        return not repeated and not PAGE_NUMBER.match(l["text"])
    for p in pages:
        p["lines"] = [l for l in p["lines"] if keep(p, l)]


def _continues(q: dict, l: dict, block: list[dict], page: dict) -> bool:
    """La ligne l est-elle la suite de la ligne q (même phrase ou même puce) ?"""
    h, first = max(l["h"], q["h"]), block[0]
    if (l["bullet"] or not -0.5 * l["h"] < l["top"] - q["bottom"] < 0.55 * h
            or min(l["x1"], q["x1"]) <= max(l["x0"], q["x0"]) or not 0.75 < l["h"] / q["h"] < 1.33):
        return False
    # un trait de tableau sépare deux cellules ; une barre de fraction, plus courte, les réunit
    wide = max(l["x1"] - l["x0"], q["x1"] - q["x0"])
    between = [r["x1"] - r["x0"] for r in page["rules"] if q["cy"] < r["top"] < l["cy"]
               and r["x0"] <= min(l["x0"], q["x0"]) + 3 and r["x1"] >= max(l["x1"], q["x1"]) - 3]
    if between:
        return min(between) <= 1.3 * wide
    if first["bullet"]:                               # puce visible : tout ce qui est aligné dessous
        return first["x0"] - 0.3 * h <= l["x0"] <= first["text_x0"] + 0.8 * h
    if abs((l["x0"] + l["x1"]) - (q["x0"] + q["x1"])) < h and abs(l["x0"] - q["x0"]) > 0.6 * h:
        return True                                   # lignes centrées
    if abs(l["x0"] - first["x0"]) > 0.6 * h or re.search(r"[.!?;:]$", q["text"]):
        return False
    # Sans puce visible : on ne passe à la ligne avant la marge que si l'idée est finie.
    limit = min([page["right"]] + [o["x0"] for o in page["pictures"] + page["lines"]
                                   if o["x0"] >= q["x1"] and o["top"] < q["bottom"] and o["bottom"] > q["top"]])
    first_word = l["words"][0]["x1"] - l["words"][0]["x0"]
    return q["x1"] + 0.3 * h + first_word + 0.5 * h > limit


def _group(page: dict) -> list[list[dict]]:
    blocks: list[list[dict]] = []
    for l in page["lines"]:
        best = None
        for b in blocks:
            if _continues(b[-1], l, b, page):
                best = b
        if best:
            best.append(l)
        else:
            blocks.append([l])
    return blocks


def _box(block: list[dict]) -> tuple[float, float, float, float]:
    return (min(l["x0"] for l in block), min(l["top"] for l in block),
            max(l["x1"] for l in block), max(l["bottom"] for l in block))


def _reading_order(blocks: list[list[dict]]) -> list[list[dict]]:
    """De haut en bas ; à hauteur égale, une colonne entière avant la suivante (découpe XY)."""
    if len(blocks) < 2:
        return blocks
    for lo, hi in ((1, 3), (0, 2)):                 # bandes horizontales, puis verticales
        items = sorted(blocks, key=lambda b: _box(b)[lo])
        groups, end = [[items[0]]], _box(items[0])[hi]
        for b in items[1:]:
            if _box(b)[lo] >= end - 1:
                groups.append([b])
            else:
                groups[-1].append(b)
            end = max(end, _box(b)[hi])
        if len(groups) > 1:
            # deux colonnes de puces alignées donnent une bande par ligne : on préfère les colonnes
            if lo == 1:
                columns = _split_columns(blocks)
                if columns:
                    return [x for g in columns for x in _reading_order(g)]
            return [x for g in groups for x in _reading_order(g)]
    return sorted(blocks, key=lambda b: (_box(b)[1], _box(b)[0]))


def _split_columns(blocks: list[list[dict]]) -> list[list[list[dict]]] | None:
    """Colonnes séparées par un vide vertical, avec au moins deux blocs chacune."""
    items = sorted(blocks, key=lambda b: _box(b)[0])
    groups, end = [[items[0]]], _box(items[0])[2]
    for b in items[1:]:
        if _box(b)[0] >= end - 1:
            groups.append([b])
        else:
            groups[-1].append(b)
        end = max(end, _box(b)[2])
    return groups if len(groups) > 1 and all(len(g) > 1 for g in groups) else None


def _cut_long(words: list[dict]) -> list[list[dict]]:
    out, cur, last_end = [], [], 0
    for w in words:
        cur.append(w)
        if re.search(r"[.!?;:]$", w["text"]):
            last_end = len(cur)
        if len(cur) >= MAX_BLOCK_WORDS and last_end:
            out.append(cur[:last_end])
            cur, last_end = cur[last_end:], 0
    return out + [cur] if cur else out


def extract_slides(pdf_bytes: bytes) -> dict:
    """PDF -> {title, pages: [{title, ratio, blocks: [{kind, words: [{text, box, line}]}]}]}.
    box = [gauche, haut, largeur, hauteur] en % de la page."""
    import pdfplumber
    if not pdf_bytes.startswith(b"%PDF"):
        raise PdfError("Ce fichier n'est pas un PDF.")
    pages = []
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            n = len(pdf.pages)
            if n > MAX_PAGES:
                raise PdfError(f"PDF trop long ({n} pages, maximum {MAX_PAGES}).")
            for page in pdf.pages:
                pages.append(_read_page(page))
                page.close()                          # libère la mémoire de la page
    except PdfError:
        raise
    except Exception as e:
        raise PdfError("Impossible de lire ce PDF (fichier abîmé ou protégé).") from e

    sizes = Counter()
    for p in pages:
        for l in p["lines"]:
            sizes[round(l["size"] * 2) / 2] += len(l["text"])
    if not sizes:
        raise PdfError("Aucun texte trouvé dans ce PDF. C'est probablement un document scanné "
                       "(une image) : la reconnaissance de caractères n'est pas encore prise en charge.")
    body = sizes.most_common(1)[0][0]
    _drop_footers(pages, body)

    out = []
    for p in pages:
        blocks = _reading_order(_group(p))
        heads = [b for b in blocks if _box(b)[1] - p["top"] < 0.25 * p["h"] and b[0]["size"] >= 1.1 * body
                 and any(LETTERS.search(l["text"]) for l in b)]
        head = max(heads, key=lambda b: (b[0]["size"], -_box(b)[1]), default=None)
        slide = {"title": None, "ratio": round(p["w"] / p["h"], 4), "blocks": []}
        line_no = 0
        for b in blocks:
            words = []
            for l in b:
                for w in l["words"]:
                    box = [100 * (w["x0"] - p["left"]) / p["w"], 100 * (w["top"] - p["top"]) / p["h"],
                           100 * (w["x1"] - w["x0"]) / p["w"], 100 * (w["bottom"] - w["top"]) / p["h"]]
                    words.append({"text": w["text"], "box": [round(v, 2) for v in box], "line": line_no})
                line_no += 1
            kind = "title" if b is head else "text"
            if b is head:
                slide["title"] = " ".join(w["text"] for w in words)
            slide["blocks"] += [{"kind": kind, "words": ws} for ws in _cut_long(words)]
        out.append(slide)
    # titre du document : le plus gros texte de la couverture, sinon le premier titre
    cover = [l for l in pages[0]["lines"] if LETTERS.search(l["text"])] if pages else []
    big = max(cover, key=lambda l: (l["size"], -l["top"]), default=None)
    title = out[0]["title"] if out else None
    if not title and big:
        title = next(" ".join(l["text"] for l in b) for b in _group(pages[0]) if big in b)
    title = title or next((s["title"] for s in out if s["title"]), None)
    return {"title": title, "pages": out}


# ---------------------------------------------------------------- document pour la séance
def slides_document(doc_id: str, title: str, data: dict) -> dict:
    """Même structure que document.load_document."""
    doc = {"id": doc_id, "title": title, "display": "diapos", "blocks": [],
           "paragraphs": {}, "sentences": {}, "words": {}}
    for n, slide in enumerate(data["pages"], 1):
        pid = f"p{n - 1}"
        block = {"type": "slide", "id": pid, "page": n, "title": slide["title"], "ratio": slide["ratio"],
                 "sentences": []}
        for b in slide["blocks"]:
            sid, words = f"s{len(doc['sentences'])}", []
            for w in b["words"]:
                wid = f"w{len(doc['words'])}"
                length, zipf, cost = word_cost(w["text"])
                doc["words"][wid] = {"text": w["text"], "sent": sid, "para": pid, "idx": len(doc["words"]),
                                     "len": length, "zipf": zipf, "cost": cost}
                words.append({"id": wid, "text": w["text"], "box": w["box"], "line": w["line"]})
            real = [w for w in words if re.search(r"\w", w["text"])]
            doc["sentences"][sid] = {"text": " ".join(w["text"] for w in words), "para": pid,
                                     "words": [w["id"] for w in words], "idx": len(doc["sentences"]),
                                     "kind": b["kind"],
                                     "auto": b["kind"] != "title" and len(real) >= MIN_AUTO_WORDS}
            block["sentences"].append({"id": sid, "kind": b["kind"], "words": words})
        texts = [doc["sentences"][s["id"]]["text"] for s in block["sentences"]]
        doc["paragraphs"][pid] = {"text": "\n".join(texts), "sentences": [s["id"] for s in block["sentences"]],
                                  "title": slide["title"], "page": n}
        doc["blocks"].append(block)
    return analyse(doc)


def load_slides(folder: Path, doc_id: str, title: str) -> dict:
    return slides_document(doc_id, title, json.loads((folder / "slides.json").read_text(encoding="utf-8")))
