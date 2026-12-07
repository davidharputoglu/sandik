# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Module « Factures récurrentes ».

Un modèle reprend un client, des lignes et une fréquence. Chaque heure, l'application crée les factures
arrivées à échéance : en brouillon (à vérifier), ou émises directement, et envoyées par e-mail si demandé.
"""

from __future__ import annotations

import calendar
import logging
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from sandik.models import Client, Document
from sandik.modules import Module, ModuleError, ModuleTexts
from sandik.services import documents as svc
from sandik.services.pdf import Fmt

log = logging.getLogger("sandik.recurrence")
FREQUENCIES = {"weekly": 0, "monthly": 1, "quarterly": 3, "semiannual": 6, "yearly": 12}


def add_period(day: date, frequency: str, anchor: int) -> date:
    """Prochaine échéance ; ``anchor`` = jour du mois voulu (le 31 devient le 30, le 28…)."""
    if frequency == "weekly":
        return day + timedelta(days=7)
    months = FREQUENCIES.get(frequency, 1)
    m = day.month - 1 + months
    year, month = day.year + m // 12, m % 12 + 1
    return date(year, month, min(anchor, calendar.monthrange(year, month)[1]))


class LineIn(BaseModel):
    kind: str = "item"
    label: str = ""
    description: str = ""
    quantity: Decimal = Decimal(1)
    unit: str = "u"
    unit_price: Decimal = Decimal(0)
    vat_rate: Decimal = Decimal(20)


class TemplateIn(BaseModel):
    name: str = Field(min_length=1)
    client_id: int
    title: str = ""
    lines: list[LineIn] = Field(min_length=1)
    frequency: str = Field(default="monthly", pattern="^(weekly|monthly|quarterly|semiannual|yearly)$")
    next_date: date
    end_date: date | None = None
    mode: str = Field(default="draft", pattern="^(draft|issue|email)$")  # brouillon | émise | émise + e-mail
    period_label: bool = True   # ajoute la période au titre (ex. « décembre 2026 »)
    active: bool = True
    lang: str = "fr"            # langue des titres et des e-mails des factures créées


TX = ModuleTexts(Path(__file__).parent)


class Recurrence(Module):
    def setup(self, ctx) -> None:
        templates = ctx.store("modeles")
        router = APIRouter()

        def out(db, t: dict) -> dict:
            client = db.get(Client, t.get("client_id") or 0)
            ht = sum(Decimal(str(ln.get("quantity", 0))) * Decimal(str(ln.get("unit_price", 0)))
                     for ln in t.get("lines", []) if ln.get("kind", "item") == "item")
            return {**t, "client_name": client.name if client else "?", "total_ht": str(ht.quantize(Decimal("0.01")))}

        def generate(db, t: dict, today: date | None = None) -> list[int]:
            """Crée toutes les factures échues du modèle ; renvoie leurs identifiants."""
            today = today or date.today()
            created: list[int] = []
            due = date.fromisoformat(t["next_date"])
            anchor = int(t.get("anchor_day") or due.day)
            end = date.fromisoformat(t["end_date"]) if t.get("end_date") else None
            while t.get("active", True) and due <= today and (end is None or due <= end) and len(created) < 24:
                lang = t.get("lang") or "fr"
                title = t.get("title") or t["name"]
                if t.get("period_label", True):
                    if t["frequency"] != "weekly":
                        title += TX.get("period_month", lang, month=TX.get("months", lang)[due.month - 1], year=due.year)
                    else:
                        title += TX.get("period_week", lang, date=Fmt(lang).date(due))
                doc = svc.create_document(db, ctx.edition, "invoice", {
                    "client_id": t["client_id"], "title": title,
                    "lines": [{**ln, "quantity": Decimal(str(ln["quantity"])), "unit_price": Decimal(str(ln["unit_price"])),
                               "vat_rate": Decimal(str(ln["vat_rate"]))} for ln in t["lines"]],
                    "extra": {"recurrence": t["id"], "period": due.isoformat(), "lang": lang},
                })
                db.flush()
                ctx.emit("document.created", db=db, document=doc)
                if t.get("mode") in ("issue", "email"):
                    svc.run_action(db, ctx.edition, doc, "issue", {"issue_date": today}, ctx)
                db.commit()
                if t.get("mode") == "email":
                    send(db, doc)
                created.append(doc.id)
                due = add_period(due, t["frequency"], anchor)
            if created or due.isoformat() != t["next_date"]:
                history = (t.get("history") or [])[-50:] + [{"date": today.isoformat(), "documents": created}]
                templates.update(db, t["id"], {"next_date": due.isoformat(), "anchor_day": anchor, "history": history,
                                               "active": t.get("active", True) and (end is None or due <= end)})
            return created

        def send(db, doc: Document) -> None:
            from sandik.api.documents import build_pdf
            from sandik.models import EmailLog
            from sandik.services import mailer
            from sandik.services.settings_store import get_setting

            cfg = get_setting(db, ctx.edition, "email")
            to = (doc.client.email or "").strip()
            if not mailer.configured(cfg) or not to:
                log.warning("Facture %s : envoi impossible (e-mail non configuré ou client sans adresse)", doc.number)
                return
            company = get_setting(db, ctx.edition, "company").get("name") or ctx.edition.name
            lang = (doc.extra or {}).get("lang") or "fr"
            pdf, name = build_pdf(SimpleNamespace(app=ctx.app), db, doc, lang)
            params = {"number": doc.number, "title": doc.title, "company": company, "total": Fmt(lang).money(doc.total_ttc)}
            subject = TX.get("email_subject", lang, **params)
            body = TX.get("email_body", lang, **params)
            try:
                mailer.send(cfg, to=[to], cc=[], subject=subject, body=body, attachments=[(name, pdf, "application/pdf")])
                db.add(EmailLog(document_id=doc.id, recipients=to, subject=subject, attachment=name))
                svc.run_action(db, ctx.edition, doc, "send", {}, ctx) if "send" in svc.allowed_actions(doc) else None
            except mailer.MailError as exc:
                db.add(EmailLog(document_id=doc.id, recipients=to, subject=subject, attachment=name, status="error",
                                error=exc.message))
            db.commit()

        def job(db) -> None:
            for t in templates.list(db, where=lambda t: t.get("active", True)):
                try:
                    generate(db, t)
                except Exception:
                    db.rollback()
                    log.exception("Modèle récurrent %s en erreur", t.get("id"))

        @router.get("/templates")
        def list_templates():
            with ctx.sessionmaker() as db:
                return [out(db, t) for t in templates.list(db)]

        @router.post("/templates")
        def add_template(data: TemplateIn):
            with ctx.sessionmaker() as db:
                if db.get(Client, data.client_id) is None:
                    raise HTTPException(404)
                body = data.model_dump(mode="json") | {"anchor_day": data.next_date.day, "history": []}
                return out(db, templates.add(db, body))

        @router.put("/templates/{tid}")
        def put_template(tid: int, data: TemplateIn):
            with ctx.sessionmaker() as db:
                t = templates.update(db, tid, data.model_dump(mode="json") | {"anchor_day": data.next_date.day})
                if t is None:
                    raise HTTPException(404)
                return out(db, t)

        @router.delete("/templates/{tid}")
        def del_template(tid: int):
            with ctx.sessionmaker() as db:
                return {"deleted": templates.delete(db, tid)}

        @router.post("/templates/{tid}/run")
        def run_now(tid: int):
            """Crée maintenant les factures échues de ce modèle."""
            with ctx.sessionmaker() as db:
                t = templates.get(db, tid)
                if t is None:
                    raise HTTPException(404)
                created = generate(db, t)
                if not created:
                    raise ModuleError("Aucune facture à créer : la prochaine échéance n'est pas encore arrivée.", "not_due")
                return {"created": created}

        @router.get("/from-invoice/{doc_id}")
        def from_invoice(doc_id: int):
            """Pré-remplit un modèle à partir d'une facture existante."""
            with ctx.sessionmaker() as db:
                d = db.get(Document, doc_id)
                if d is None:
                    raise HTTPException(404)
                return {"client_id": d.client_id, "title": d.title,
                        "lines": [{"kind": ln.kind, "label": ln.label, "description": ln.description, "quantity": str(ln.quantity),
                                   "unit": ln.unit, "unit_price": str(ln.unit_price), "vat_rate": str(ln.vat_rate)}
                                  for ln in d.lines if ln.kind in ("item", "section", "text")]}

        @router.get("/choices")
        def choices():
            with ctx.sessionmaker() as db:
                clients = [{"id": c.id, "name": c.name} for c in
                           db.scalars(select(Client).where(Client.archived.is_(False)).order_by(Client.name))]
                invoices = [{"id": d.id, "number": d.number, "title": d.title, "client": d.client.name} for d in
                            db.scalars(select(Document).where(Document.type == "invoice").order_by(Document.id.desc()).limit(100))]
                return {"clients": clients, "invoices": invoices}

        ctx.every(3600, job)
        ctx.add_router(router)
        url = ctx.add_static(Path(__file__).parent / "static")
        ctx.add_menu(TX.label("menu"), f"{url}/", icon="repeat")
        self.generate = generate  # pour les tests
