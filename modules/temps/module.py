# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Module « Suivi du temps » : saisie des heures par client, puis facture en brouillon."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from sandik.models import Client, Document
from sandik.modules import Module, ModuleError, ModuleTexts
from sandik.services import documents as svc
from sandik.services.pdf import Fmt


class EntryIn(BaseModel):
    date: date
    client_id: int
    description: str = Field(min_length=1)
    hours: Decimal = Field(gt=0, le=24)
    rate: Decimal = Field(ge=0)
    vat_rate: Decimal = Decimal(20)
    project: str = ""


class InvoiceIn(BaseModel):
    entry_ids: list[int] = Field(min_length=1)
    group: bool = False  # une ligne par jour (False) ou une ligne par projet (True)
    lang: str = "fr"     # langue des libellés de la facture


TX = ModuleTexts(Path(__file__).parent)


class Temps(Module):
    def setup(self, ctx) -> None:
        entries = ctx.store("entrees")
        router = APIRouter()

        def out(db, e: dict) -> dict:
            client = db.get(Client, e.get("client_id") or 0)
            inv = db.get(Document, e["invoice_id"]) if e.get("invoice_id") else None
            if e.get("invoice_id") and inv is None:  # facture brouillon supprimée : de nouveau facturable
                entries.update(db, e["id"], {"invoice_id": None})
                e["invoice_id"] = None
            amount = Decimal(str(e.get("hours", 0))) * Decimal(str(e.get("rate", 0)))
            return {**e, "client_name": client.name if client else "?", "amount": str(amount.quantize(Decimal("0.01"))),
                    "invoice_number": inv.number if inv else None}

        @router.get("/entries")
        def list_entries():
            with ctx.sessionmaker() as db:
                items = [out(db, e) for e in entries.list(db)]
                return sorted(items, key=lambda e: (e["date"], e["id"]), reverse=True)

        @router.post("/entries")
        def add_entry(data: EntryIn):
            with ctx.sessionmaker() as db:
                if db.get(Client, data.client_id) is None:
                    raise HTTPException(404)
                return out(db, entries.add(db, data.model_dump(mode="json") | {"invoice_id": None}))

        @router.put("/entries/{eid}")
        def put_entry(eid: int, data: EntryIn):
            with ctx.sessionmaker() as db:
                cur = entries.get(db, eid)
                if cur is None:
                    raise HTTPException(404)
                if cur.get("invoice_id"):
                    raise ModuleError("Ce temps est déjà facturé.", "already_invoiced")
                return out(db, entries.update(db, eid, data.model_dump(mode="json")))

        @router.delete("/entries/{eid}")
        def del_entry(eid: int):
            with ctx.sessionmaker() as db:
                cur = entries.get(db, eid)
                if cur and cur.get("invoice_id") and db.get(Document, cur["invoice_id"]):
                    raise ModuleError("Ce temps est déjà facturé.", "already_invoiced")
                return {"deleted": entries.delete(db, eid)}

        @router.post("/invoice")
        def invoice(data: InvoiceIn):
            """Crée une facture brouillon avec les temps choisis (un seul client)."""
            with ctx.sessionmaker() as db:
                chosen = [entries.get(db, i) for i in data.entry_ids]
                if any(e is None for e in chosen):
                    raise HTTPException(404)
                chosen = [out(db, e) for e in chosen]
                if any(e.get("invoice_id") for e in chosen):
                    raise ModuleError("Certaines saisies sont déjà facturées.", "some_invoiced")
                clients = {e["client_id"] for e in chosen}
                if len(clients) != 1:
                    raise ModuleError("Choisissez les temps d'un seul client.", "one_client")
                chosen.sort(key=lambda e: e["date"])
                f = Fmt(data.lang)
                lines = []
                if data.group:
                    groups: dict[tuple, list] = {}
                    for e in chosen:
                        groups.setdefault((e.get("project") or e["description"], e["rate"], e["vat_rate"]), []).append(e)
                    for (label, rate, vat), items in groups.items():
                        hours = sum(Decimal(str(i["hours"])) for i in items)
                        detail = "\n".join(f"{f.date(i['date'])} : {i['description']} ({i['hours']} h)" for i in items)
                        lines.append({"kind": "item", "label": label, "description": detail, "quantity": hours, "unit": "h",
                                      "unit_price": Decimal(str(rate)), "vat_rate": Decimal(str(vat))})
                else:
                    for e in chosen:
                        d = f.date(e["date"])
                        lines.append({"kind": "item", "label": f"{d} — {e['description']}", "quantity": Decimal(str(e["hours"])),
                                      "unit": "h", "unit_price": Decimal(str(e["rate"])), "vat_rate": Decimal(str(e["vat_rate"]))})
                doc = svc.create_document(db, ctx.edition, "invoice", {
                    "client_id": clients.pop(), "lines": lines, "operation_nature": "services",
                    "title": TX.get("invoice_title", data.lang, start=f.date(chosen[0]["date"]),
                                    end=f.date(chosen[-1]["date"]))})
                db.flush()
                ctx.emit("document.created", db=db, document=doc)
                for e in chosen:
                    entries.update(db, e["id"], {"invoice_id": doc.id})
                return {"invoice_id": doc.id}

        @router.get("/clients")
        def clients():
            from sqlalchemy import select

            with ctx.sessionmaker() as db:
                return [{"id": c.id, "name": c.name} for c in
                        db.scalars(select(Client).where(Client.archived.is_(False)).order_by(Client.name))]

        ctx.add_router(router)
        url = ctx.add_static(Path(__file__).parent / "static")
        ctx.add_menu(TX.label("menu"), f"{url}/", icon="clock")
