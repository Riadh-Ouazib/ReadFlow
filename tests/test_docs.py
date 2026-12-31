"""La documentation dit vrai : liens valides, et tout message, événement ou fonction cité existe dans le code."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = [p for p in [ROOT / "README.md", *ROOT.glob("docs/*.md"), *ROOT.glob("evaluation/**/*.md"), *ROOT.glob("experiences/**/*.md")]
          if p.name != "RAPPORT_ETAT_ET_PLAN.md"]
CODE = {p: p.read_text(encoding="utf-8") for d in ("server", "web", "tools") for p in sorted((ROOT / d).glob("*.*"))
        if p.suffix in (".py", ".js", ".html", ".sh")}
ARCHI = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")


def in_backticks(text: str) -> set[str]:
    return set(re.findall(r"`([^`\n]+)`", text))


@pytest.mark.parametrize("path", PUBLIC, ids=lambda p: str(p.relative_to(ROOT)))
def test_links_lead_to_published_files(path):
    ignored = []
    for target in re.findall(r"\]\((?!https?:|#|mailto:)([^)#]+)", path.read_text(encoding="utf-8")):
        file = (path.parent / target.replace("%20", " ")).resolve()
        assert file.exists(), f"{path.name} : lien mort vers {target}"
        ignored += [target] if subprocess.run(["git", "check-ignore", "-q", str(file)], cwd=ROOT).returncode == 0 else []
    assert not ignored, f"{path.name} : lien vers un fichier qui n'est pas publié {ignored}"


def test_every_message_is_documented():
    session = CODE[ROOT / "server" / "session.py"]
    handlers = set(re.findall(r"async def on_(\w+)\(self, msg", session))
    sent = set(re.findall(r'"type": "(\w+)"', session + CODE[ROOT / "server" / "pacing.py"]))
    assert not (handlers | sent) - in_backticks(ARCHI)


def test_every_log_event_is_documented():
    events = {e for text in CODE.values() for e in re.findall(r'\blog\(\s*"(\w+)"', text)}
    missing = events - in_backticks(ARCHI) - {"request_label", "wizard", "watch_model", "onboarding", "profile_edit"}
    assert not missing


def test_files_and_functions_named_in_the_map_exist():
    everything = "\n".join(CODE.values())
    for name in in_backticks(ARCHI):
        if re.fullmatch(r"(server|web|tools)/[\w.]+", name):
            assert (ROOT / name).exists(), name
    where = ARCHI.split("### Je cherche…")[1].split("### Tous les fichiers")[0]
    for name in in_backticks(where):
        if re.fullmatch(r"[\w.]+", name) and "." not in name.replace("ReaderState.", ""):
            assert re.search(rf"(def|class|function|const) {name.split('.')[-1]}\b|^{name}\b", everything, re.M), name


def test_names_used_in_the_recipes_exist():
    everything = "\n".join(CODE.values())
    guide = (ROOT / "docs" / "GUIDE_DEVELOPPEMENT.md").read_text(encoding="utf-8")
    names = {n for n in in_backticks(guide.split("## 4. Recettes")[1]) if re.fullmatch(r"[A-Z][A-Z_]{2,}|\w+\._?\w+|on[A-Z]\w+", n)}
    names = {n.split(".")[-1] for n in names if not n.endswith((".md", ".py", ".js"))} - {"READFLOW_ECO"}
    assert len(names) > 12
    for name in names:
        assert re.search(rf"\b{name}\b", everything), name
