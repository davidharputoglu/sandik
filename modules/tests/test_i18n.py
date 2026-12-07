# SPDX-License-Identifier: AGPL-3.0-or-later
"""Traductions des modules : complètes dans les 20 langues, fichiers générés à jour, erreurs traduites."""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FRONT = ROOT.parent / "frontend" / "src" / "i18n"
LANGS = sorted(p.stem for p in FRONT.glob("*.json"))
MODULES = sorted(p.parent.parent.name for p in ROOT.glob("*/i18n/fr.json"))
VAR = re.compile(r"\{(\w+)\}")


def flat(d, prefix=""):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from flat(v, f"{prefix}{k}.")
        else:
            yield f"{prefix}{k}", v


def texts(module, lang):
    return dict(flat(json.loads((ROOT / module / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))))


def test_every_app_language_has_module_texts():
    assert len(LANGS) == 20 and MODULES
    for module in MODULES:
        have = {p.stem for p in (ROOT / module / "i18n").glob("*.json")}
        assert have == set(LANGS), f"{module} : langues manquantes {sorted(set(LANGS) - have)}"


@pytest.mark.parametrize("module", MODULES)
def test_module_texts_complete_and_variables_kept(module):
    ref = texts(module, "fr")
    for lang in LANGS:
        cur = texts(module, lang)
        missing = [k for k in ref if not cur.get(k)]
        assert not missing, f"{module}/{lang} : textes manquants {missing[:5]}"
        for key, value in ref.items():
            if isinstance(value, str):
                assert sorted(VAR.findall(value)) == sorted(VAR.findall(cur[key])), f"{module}/{lang} : variables de {key}"


def test_trade_packs_translated_everywhere():
    packs = json.loads((ROOT / "metiers" / "packs.json").read_text(encoding="utf-8"))["packs"]
    refs = {item[0] for pack in packs for item in pack["items"]}
    for lang in LANGS:
        if lang in ("fr", "en", "tr"):  # libellés dans packs.json
            continue
        server = json.loads((ROOT / "metiers" / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))["server"]
        assert refs <= set(server["items"]), f"metiers/{lang} : articles non traduits"
        assert {p["id"] for p in packs} <= set(server["packs"]), f"metiers/{lang} : packs non traduits"
        assert server["exemption"]


def test_generated_files_in_sync():
    import build

    for module in MODULES:
        for path, content in build.generated(ROOT / module).items():
            assert path.read_text(encoding="utf-8") == content, f"Relancer : python modules/build.py ({path.name})"


def test_module_texts_fallback(tmp_path):
    from sandik.modules import ModuleTexts

    (tmp_path / "i18n").mkdir()
    (tmp_path / "i18n" / "fr.json").write_text('{"name": "Essai", "server": {"hello": "Bonjour {n}", "only_fr": "fr"}}')
    (tmp_path / "i18n" / "en.json").write_text('{"name": "Test", "server": {"hello": "Hello {n}"}}')
    tx = ModuleTexts(tmp_path)
    assert tx.get("hello", "en", n=2) == "Hello 2"
    assert tx.get("hello", "kk", n=2) == "Hello 2"  # langue absente : anglais
    assert tx.get("only_fr", "en") == "fr"  # texte absent en anglais : français
    assert tx.get("unknown", "en") == "unknown"
    assert tx.label("hello") == {"fr": "Bonjour {n}", "en": "Hello {n}"}
    assert tx.names() == {"fr": "Essai", "en": "Test"}


def test_module_error_carries_translation_key(client, customer):
    q = client.post("/api/documents", json={"type": "quote", "client_id": customer["id"], "lines": [
        {"label": "Mur", "quantity": "1", "unit_price": "100", "vat_rate": "10"}]}).json()
    r = client.post(f"/api/modules/btp/situations/{q['id']}", json={"percents": {}, "lang": "en"})
    assert r.status_code in (400, 409, 422)
    detail = r.json()["detail"]
    assert detail["params"]["key"] == "not_accepted" and detail["message"]


def test_server_texts_follow_language(client):
    for lang, word in (("de", "Mur"), ("kk", "қабырға"), ("ar", "جدار")):
        packs = client.get(f"/api/modules/metiers/packs?lang={lang}").json()
        labels = " ".join(i["label"] for p in packs for i in p["items"])
        if lang == "de":  # langue inconnue : anglais
            assert "wall" in labels.lower()
        else:
            assert word in labels.lower() or word in labels


def test_module_pages_scripts_parse(tmp_path):
    """Les scripts des pages de modules sont du JavaScript valide (vérifié avec node s'il est installé)."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node absent")
    for page in sorted(ROOT.glob("*/static/*.html")):
        code = "\n".join(re.findall(r"<script>(.*?)</script>", page.read_text(encoding="utf-8"), re.S))
        target = tmp_path / f"{page.parent.parent.name}-{page.stem}.js"
        target.write_text(code, encoding="utf-8")
        for path in (target, *page.parent.glob("*.js")):
            res = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
            assert res.returncode == 0, f"{page.parent.parent.name} : {res.stderr[:400]}"
