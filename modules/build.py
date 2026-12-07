# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Construit les archives .zip des modules et le catalogue lu par l'application (dist/catalog.json).

    python modules/build.py

Le catalogue est publié à l'adresse
https://raw.githubusercontent.com/davidharputoglu/sandik/main/modules/dist/catalog.json
(Paramètres → Modules → Catalogue des modules, dans sandik).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

ROOT = Path(__file__).parent
DIST = ROOT / "dist"
FIXED_TIME = (2026, 1, 1, 0, 0, 0)  # archives reproductibles : même contenu → même empreinte


LANG_ORDER = ["fr", "en", "tr"]  # puis les autres langues par ordre alphabétique


def _ordered(langs: dict) -> dict:
    keys = [k for k in LANG_ORDER if k in langs] + sorted(k for k in langs if k not in LANG_ORDER)
    return {k: langs[k] for k in keys}


def generated(folder: Path) -> dict[Path, str]:
    """Fichiers déduits des traductions i18n/<langue>.json : static/i18n.js et noms dans module.toml."""
    files = sorted((folder / "i18n").glob("*.json"))
    if not files:
        return {}
    langs = _ordered({f.stem: json.loads(f.read_text(encoding="utf-8")) for f in files})
    out: dict[Path, str] = {}
    if (folder / "static").is_dir():
        ui = {lang: d.get("ui", {}) for lang, d in langs.items()}
        out[folder / "static" / "i18n.js"] = (
            "// Textes de la page du module, générés par modules/build.py depuis i18n/<langue>.json : ne pas modifier.\n"
            "window.MODULE_I18N = " + json.dumps(ui, ensure_ascii=False, indent=1) + "\n")
    manifest = folder / "module.toml"
    text = manifest.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^(names|descriptions) = \{.*\}\n", "", text)
    text = re.sub(r"\n*\[module\.(names|descriptions)\]\n(?:[^\[\n].*\n?)*", "\n", text).rstrip() + "\n"
    for table, field in (("names", "name"), ("descriptions", "description")):
        rows = [f"{lang} = {json.dumps(d[field], ensure_ascii=False)}" for lang, d in langs.items()
                if lang != "fr" and d.get(field)]
        if rows:
            text += f"\n[module.{table}]\n" + "\n".join(rows) + "\n"
    out[manifest] = text
    return out


def sync() -> list[Path]:
    """Écrit les fichiers générés qui ont changé ; renvoie leur liste."""
    changed = []
    for manifest in sorted(ROOT.glob("*/module.toml")):
        for path, content in generated(manifest.parent).items():
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                path.write_text(content, encoding="utf-8")
                changed.append(path)
    return changed


def build() -> list[dict]:
    for path in sync():
        print(f"↻ {path.relative_to(ROOT)}")
    DIST.mkdir(exist_ok=True)
    for old in DIST.glob("*.zip"):
        old.unlink()
    catalog = []
    for manifest in sorted(ROOT.glob("*/module.toml")):
        folder = manifest.parent
        meta = tomllib.loads(manifest.read_text(encoding="utf-8"))["module"]
        if meta["id"] != folder.name:
            raise SystemExit(f"{folder.name} : l'identifiant du module doit être le nom du dossier")
        archive = DIST / f"{meta['id']}-{meta['version']}.zip"
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
            for path in sorted(folder.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                    info = zipfile.ZipInfo(f"{meta['id']}/{path.relative_to(folder).as_posix()}", FIXED_TIME)
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.external_attr = 0o644 << 16
                    z.writestr(info, path.read_bytes())
        data = archive.read_bytes()
        catalog.append({k: v for k, v in meta.items() if k != "entry"} | {
            "file": archive.name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
        print(f"✔ {archive.name}")
    (DIST / "catalog.json").write_text(json.dumps({"version": 1, "modules": catalog}, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8")
    return catalog


if __name__ == "__main__":
    build()
