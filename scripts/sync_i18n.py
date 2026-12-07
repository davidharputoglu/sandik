# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Copie les libellés des documents (« print », types, natures, e-mails, unités) de l'interface vers le serveur.

Les PDF sont produits par le serveur : il a besoin des mêmes libellés que l'aperçu d'impression.
Usage : python scripts/sync_i18n.py   (à relancer après toute modification des traductions)
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "frontend" / "src" / "i18n"
DST = ROOT / "sandik" / "i18n" / "documents.json"


def extract(d: dict) -> dict:
    return {"print": d.get("print", {}), "types": d.get("doc", {}).get("types", {}),
            "nature": d.get("doc", {}).get("nature", {}), "mail": d.get("mail", {}), "units": d.get("units", {}),
            "lines": d.get("lines", {})}


def build() -> dict:
    return {f.stem: extract(json.loads(f.read_text(encoding="utf-8"))) for f in sorted(SRC.glob("*.json"))}


if __name__ == "__main__":
    DST.parent.mkdir(exist_ok=True)
    DST.write_text(json.dumps(build(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{DST.relative_to(ROOT)} : {', '.join(build())}")
