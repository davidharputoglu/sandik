# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Module « Packs métiers » : importe un catalogue d'articles type pour un métier.

Les prix sont indicatifs et se modifient ensuite dans le catalogue. Certains packs ajustent aussi un réglage :
« Formation » propose la mention d'exonération de TVA (art. 261-4-4° a du CGI), « Micro-entreprise »
passe en franchise en base de TVA (art. 293 B du CGI).
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from sandik.models import Article
from sandik.modules import Module
from sandik.services.settings_store import get_setting, set_setting

PACKS = json.loads((Path(__file__).parent / "packs.json").read_text(encoding="utf-8"))["packs"]
LANG_COLUMN = {"fr": 1, "en": 2, "tr": 3}


class ImportIn(BaseModel):
    lang: str = "fr"
    apply_settings: bool = True
    items: list[str] | None = None  # références choisies (toutes si absent)


class Metiers(Module):
    def setup(self, ctx) -> None:
        router = APIRouter()

        def pick(names: dict, lang: str) -> str:
            return names.get(lang) or names.get("en") or names.get("fr") or ""

        @router.get("/packs")
        def packs(lang: str = "fr"):
            with ctx.sessionmaker() as db:
                refs = {a.reference for a in db.scalars(select(Article))}
            col = LANG_COLUMN.get(lang, 2)
            return [{"id": p["id"], "category": p["category"], "name": pick(p["name"], lang),
                     "settings": list((p.get("settings") or {}).keys()),
                     "items": [{"reference": i[0], "label": i[col], "unit": i[4], "price": str(i[5]), "vat_rate": str(i[6]),
                                "nature": i[7], "exists": i[0] in refs} for i in p["items"]]} for p in PACKS]

        @router.post("/packs/{pack_id}/import")
        def import_pack(pack_id: str, data: ImportIn):
            pack = next((p for p in PACKS if p["id"] == pack_id), None)
            if pack is None:
                raise HTTPException(404, "Pack inconnu.")
            col = LANG_COLUMN.get(data.lang, 2)
            created, skipped = 0, 0
            with ctx.sessionmaker() as db:
                existing = {a.reference for a in db.scalars(select(Article))}
                for item in pack["items"]:
                    if data.items is not None and item[0] not in data.items:
                        continue
                    if item[0] in existing:
                        skipped += 1
                        continue
                    db.add(Article(reference=item[0], label=item[col], unit=item[4], unit_price=Decimal(str(item[5])),
                                   vat_rate=Decimal(str(item[6])), nature=item[7], extra={"pack": pack_id}))
                    created += 1
                units = get_setting(db, ctx.edition, "units")
                missing = [i[4] for i in pack["items"] if i[4] not in units["list"]]
                if missing:
                    set_setting(db, ctx.edition, "units", {"list": units["list"] + sorted(set(missing))})
                applied = []
                settings = pack.get("settings") or {}
                if data.apply_settings and settings.get("franchise"):
                    set_setting(db, ctx.edition, "vat", {"regime": "franchise"})
                    applied.append("franchise")
                if data.apply_settings and settings.get("exemption"):
                    ctx.set_config(db, {"exemption": pick(settings["exemption"], data.lang)})
                    applied.append("exemption")
                db.commit()
            return {"created": created, "skipped": skipped, "settings": applied}

        @router.get("/config")
        def get_config():
            with ctx.sessionmaker() as db:
                return {"exemption": "", **ctx.get_config(db)}

        @router.put("/config")
        def put_config(data: dict):
            with ctx.sessionmaker() as db:
                return ctx.set_config(db, {"exemption": str(data.get("exemption", ""))})

        def default_exemption(db, document):
            """Mention d'exonération par défaut pour les documents entièrement à 0 % (ex. formation)."""
            text = ctx.get_config(db).get("exemption")
            items = [ln for ln in document.lines if ln.kind == "item"]
            if text and items and not document.vat_exemption_text and all(ln.vat_rate == 0 for ln in items):
                document.vat_exemption_text = text

        ctx.on("document.created", default_exemption)
        ctx.on("document.updated", default_exemption)
        ctx.add_router(router)
        url = ctx.add_static(Path(__file__).parent / "static")
        ctx.add_menu({"fr": "Packs métiers", "en": "Trade packs", "tr": "Meslek paketleri"}, f"{url}/", icon="briefcase")
