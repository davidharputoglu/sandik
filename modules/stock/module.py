# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Module « Stock » : quantités par article, mouvements, inventaire et alertes.

Le stock d'un article est suivi dès qu'on lui donne une quantité. À l'émission d'une facture, les
quantités vendues sortent du stock ; un avoir les y remet.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from sandik.models import Article
from sandik.modules import Module, ModuleTexts

TX = ModuleTexts(Path(__file__).parent)


class MoveIn(BaseModel):
    article_id: int
    kind: str = "in"          # in (entrée) | out (sortie) | count (inventaire : quantité constatée)
    quantity: Decimal
    reason: str = ""


class SettingsIn(BaseModel):
    min_qty: Decimal | None = None
    location: str = ""


def num(value: Decimal) -> str:
    """Quantité lisible : 4 et non 4.000, 20 et non 2E+1."""
    return "0" if value == 0 else format(value.normalize(), "f")


def qty(article: Article) -> Decimal:
    return Decimal(str((article.extra or {}).get("stock", "0")))


def tracked(article: Article | None) -> bool:
    return article is not None and "stock" in (article.extra or {})


class Stock(Module):
    def setup(self, ctx) -> None:
        moves = ctx.store("mouvements")
        router = APIRouter()

        def set_qty(db, article: Article, new: Decimal, delta: Decimal, reason: str, document_id=None,
                    reason_key: str = "", number: str = ""):
            """Mouvement de stock. Motif saisi (reason) ou motif type (reason_key), traduit par la page."""
            article.extra = {**(article.extra or {}), "stock": num(new)}
            db.flush()
            moves.add(db, {"article_id": article.id, "date": date.today().isoformat(), "delta": num(delta),
                           "after": num(new), "reason": reason, "reason_key": reason_key, "number": number,
                           "document_id": document_id})

        def dump(a: Article) -> dict:
            extra = a.extra or {}
            q = qty(a)
            mini = Decimal(str(extra.get("stock_min", "0") or "0"))
            return {"id": a.id, "reference": a.reference, "label": a.label, "unit": a.unit, "nature": a.nature,
                    "unit_price": str(a.unit_price), "tracked": tracked(a), "quantity": num(q), "min_qty": num(mini),
                    "location": extra.get("stock_location", ""), "value": str((q * a.unit_price).quantize(Decimal("0.01"))),
                    "low": tracked(a) and q <= mini}

        @router.get("/articles")
        def articles():
            with ctx.sessionmaker() as db:
                items = db.scalars(select(Article).where(Article.archived.is_(False)).order_by(Article.label))
                return [dump(a) for a in items]

        @router.put("/articles/{aid}")
        def settings(aid: int, data: SettingsIn):
            with ctx.sessionmaker() as db:
                a = db.get(Article, aid)
                if a is None:
                    raise HTTPException(404)
                extra = {**(a.extra or {}), "stock_location": data.location}
                if data.min_qty is not None:
                    extra["stock_min"] = num(data.min_qty)
                extra.setdefault("stock", "0")
                a.extra = extra
                db.commit()
                return dump(a)

        @router.post("/moves")
        def move(data: MoveIn):
            with ctx.sessionmaker() as db:
                a = db.get(Article, data.article_id)
                if a is None:
                    raise HTTPException(404)
                current = qty(a)
                if data.kind == "count":
                    new = data.quantity
                elif data.kind == "out":
                    new = current - data.quantity
                else:
                    new = current + data.quantity
                set_qty(db, a, new, new - current, data.reason, reason_key="" if data.reason else data.kind)
                return dump(a)

        @router.get("/moves")
        def history(article_id: int | None = None):
            with ctx.sessionmaker() as db:
                items = moves.list(db, where=(lambda m: m["article_id"] == article_id) if article_id else None)
                labels = {a.id: a.label for a in db.scalars(select(Article))}
                return [{**m, "article": labels.get(m["article_id"], "?")} for m in reversed(items[-500:])]

        def on_issue(db, document):
            """Facture émise : sortie du stock ; avoir : retour en stock."""
            sign = {"invoice": -1, "credit_note": 1}.get(document.type)
            if sign is None:
                return
            for line in document.lines:
                if line.kind != "item" or not line.article_id:
                    continue
                a = db.get(Article, line.article_id)
                if not tracked(a):
                    continue
                delta = Decimal(sign) * line.quantity
                set_qty(db, a, qty(a) + delta, delta, "", document.id, reason_key=document.type, number=document.number)

        ctx.on("document.issued", on_issue)
        ctx.add_router(router)
        url = ctx.add_static(Path(__file__).parent / "static")
        ctx.add_menu(TX.label("menu"), f"{url}/", icon="stock")
