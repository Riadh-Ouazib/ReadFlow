"""Fabrique le PDF et le DOCX d'un document Markdown (dossiers à rendre).

    .venv/bin/pip install markdown
    .venv/bin/python tools/build_docs.py docs/DOSSIER_CONCEPTION.md

Écrit docs/DOSSIER_CONCEPTION.pdf et .docx à côté du .md. On modifie toujours le .md, jamais les deux autres.
Il faut Google Chrome (ou Chromium) pour le PDF, et LibreOffice pour le DOCX.
"""
import base64
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = "https://github.com/Riadh-Ouazib/ReadFlow/blob/main/"
ROOT = Path(__file__).resolve().parent.parent
CSS = """
@page { size: A4; margin: 17mm 16mm 18mm }
body { font: 10.2pt/1.42 "DejaVu Sans", Arial, sans-serif; color: #1d2433 }
h1 { font-size: 21pt; margin: 0 0 4pt; color: #24408e } h2 { font-size: 15pt; margin: 20pt 0 6pt; color: #24408e }
h3 { font-size: 12pt; margin: 14pt 0 4pt } h1, h2, h3 { break-after: avoid } p, ul, ol { margin: 5pt 0 }
table { border-collapse: collapse; width: 100%; margin: 7pt 0; font-size: 9pt; line-height: 1.35 }
th, td { border: 1px solid #c9cfdd; padding: 4pt 6pt; text-align: left; vertical-align: top } th { background: #eef2ff }
table, img, blockquote { break-inside: avoid } img { max-width: 100%; max-height: 78mm; display: block; margin: 6pt auto 2pt }
blockquote { margin: 7pt 0; padding: 4pt 10pt; border-left: 3px solid #3b5bdb; background: #f7f9ff }
code { font: 9pt "DejaVu Sans Mono", monospace; background: #f1f2f5; padding: 0 2pt }
h2:last-of-type + ol { font-size: 9pt; margin: 3pt 0 }
pre { background: #f1f2f5; padding: 6pt 8pt; white-space: pre-wrap } pre code { background: none } a { color: #24408e }
"""


def to_html(path: Path) -> str:
    import markdown
    body = markdown.markdown(path.read_text(encoding="utf-8"), extensions=["tables", "fenced_code", "sane_lists", "nl2br"])

    def embed(m):
        data = base64.b64encode((path.parent / m.group(1)).read_bytes()).decode()
        return f'src="data:image/png;base64,{data}"'

    def link(m):                      # un lien vers un fichier du projet ne marche pas dans un PDF : vers GitHub
        target = (path.parent / m.group(1)).resolve()
        return f'href="{REPO}{target.relative_to(ROOT)}"'
    body = re.sub(r'src="([^":]+\.png)"', embed, body)
    body = re.sub(r'href="(?!https?:|#|mailto:)([^"#]+)"', link, body)
    return f'<!doctype html><html lang="fr"><meta charset="utf-8"><title>{path.stem}</title><style>{CSS}</style>{body}</html>'


def for_word(html: str) -> str:
    """LibreOffice ignore une partie du style : largeur des images, bordures et polices sont écrites en clair."""
    def sized(m):
        data = base64.b64decode(m.group(1))
        width, height = (int.from_bytes(data[i:i + 4], "big") for i in (16, 20))        # en-tête PNG
        shown = min(width, 640, round(400 * width / height))
        return f'width="{shown}" height="{round(height * shown / width)}" src="data:image/png;base64,{m.group(1)}"'
    html = re.sub(r'src="data:image/png;base64,([^"]+)"', sized, html)
    html = html.replace("<table>", '<table border="1" cellspacing="0" cellpadding="4" width="100%">')
    return re.sub(r"<(h[1-3])>(.*?)</\1>", r'<\1><font face="DejaVu Sans" color="#24408e">\2</font></\1>', html)


def main():
    chrome = next((c for c in ("google-chrome", "chromium", "chromium-browser") if shutil.which(c)), None)
    for name in sys.argv[1:]:
        path = Path(name).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / f"{path.stem}.html"
            html = to_html(path)
            page.write_text(html, encoding="utf-8")
            if chrome:
                subprocess.run([chrome, "--headless=new", "--no-pdf-header-footer", f"--user-data-dir={tmp}/chrome",
                                f"--print-to-pdf={path.with_suffix('.pdf')}", page.as_uri()], check=True,
                               stderr=subprocess.DEVNULL)
            if shutil.which("soffice"):
                page.write_text(for_word(html), encoding="utf-8")
                subprocess.run(["soffice", f"-env:UserInstallation=file://{tmp}/office", "--headless", "--convert-to",
                                "docx:Office Open XML Text", "--infilter=HTML (StarWriter)", "--outdir", str(path.parent),
                                str(page)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(", ".join(p.name for e in (".pdf", ".docx") if (p := path.with_suffix(e)).exists()))


if __name__ == "__main__":
    main()
