# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Module « Relances des impayés ».

Liste les factures émises dont l'échéance est dépassée et envoie des relances par e-mail, en trois
niveaux : rappel courtois, relance, mise en demeure (avec pénalités de retard et, pour un client
professionnel, l'indemnité forfaitaire de 40 € pour frais de recouvrement, art. L441-10 du Code de commerce).
Les relances peuvent partir toutes seules aux délais choisis.
"""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from sandik.models import Document, EmailLog
from sandik.modules import Module, ModuleError, ModuleTexts
from sandik.services.pdf import Fmt

log = logging.getLogger("sandik.relances")

TX = ModuleTexts(Path(__file__).parent)  # modèles de relance par langue : i18n/<langue>.json (server.templates)
DEFAULTS: dict[str, Any] = {"auto": False, "delays": [7, 15, 30], "attach_pdf": True, "language": "fr",
                            "templates": {}}


class RemindIn(BaseModel):
    level: int = Field(ge=1, le=3)
    to: str = ""
    subject: str = ""
    body: str = ""
    attach_pdf: bool = True


class Relances(Module):
    def setup(self, ctx) -> None:
        sent = ctx.store("envois")
        router = APIRouter()

        def config(db, lang: str | None = None) -> dict:
            """Réglages ; modèles = textes personnalisés, sinon ceux de la langue demandée."""
            cfg = {**DEFAULTS, **ctx.get_config(db)}
            base = TX.get("templates", lang or cfg.get("language") or "fr")
            custom = cfg.get("templates") or {}
            cfg["templates"] = {k: {**base[k], **{f: v for f, v in custom.get(k, {}).items() if v}} for k in base}
            return cfg

        def overdue(db, today: date | None = None) -> list[Document]:
            today = today or date.today()
            docs = db.scalars(select(Document).where(Document.type == "invoice", Document.status == "issued",
                                                     Document.due_date.is_not(None), Document.due_date < today)
                              .order_by(Document.due_date))
            return list(docs)

        def history(db, doc_id: int) -> list[dict]:
            return sorted(sent.list(db, where=lambda s: s.get("document_id") == doc_id), key=lambda s: s["id"])

        def values(db, doc: Document, today: date | None = None, lang: str = "fr") -> dict[str, str]:
            from sandik.services.settings_store import get_setting

            company = get_setting(db, ctx.edition, "company")
            f = Fmt(lang)
            pro = doc.client is not None and doc.client.kind != "individual"
            return {"numero": doc.number or "", "client": doc.client.name if doc.client else "",
                    "montant": f.money(doc.total_ttc), "date": f.date(doc.issue_date),
                    "echeance": f.date(doc.due_date),
                    "jours": str(((today or date.today()) - doc.due_date).days) if doc.due_date else "0",
                    "entreprise": company.get("name") or ctx.edition.name,
                    "indemnite": TX.get("indemnity", lang) if pro else ""}

        def fill(text: str, vals: dict[str, str]) -> str:
            for k, v in vals.items():
                text = text.replace("{" + k + "}", v)
            return text

        def deliver(db, doc: Document, level: int, to: str, subject: str, body: str, attach: bool, auto: bool) -> dict:
            from sandik.api.documents import build_pdf
            from sandik.services import mailer
            from sandik.services.settings_store import get_setting

            mail_cfg = get_setting(db, ctx.edition, "email")
            if not mailer.configured(mail_cfg):
                raise ModuleError("Configurez d'abord l'envoi des e-mails (Paramètres → E-mail).", "email_not_configured")
            recipients = mailer.parse_addresses(to or (doc.client.email if doc.client else ""))
            attachments = []
            if attach:
                pdf, name = build_pdf(SimpleNamespace(app=ctx.app), db, doc, "fr")
                attachments.append((name, pdf, "application/pdf"))
            entry = {"document_id": doc.id, "level": level, "date": date.today().isoformat(), "to": ", ".join(recipients),
                     "subject": subject, "auto": auto, "status": "sent", "error": ""}
            try:
                mailer.send(mail_cfg, to=recipients, cc=[], subject=subject, body=body, attachments=attachments)
                db.add(EmailLog(document_id=doc.id, recipients=entry["to"], subject=subject,
                                attachment=attachments[0][0] if attachments else ""))
            except mailer.MailError as exc:
                entry.update(status="error", error=exc.message)
            return sent.add(db, entry)

        def row(db, doc: Document) -> dict:
            hist = history(db, doc.id)
            ok = [h for h in hist if h["status"] == "sent"]
            return {"id": doc.id, "number": doc.number, "client": doc.client.name if doc.client else "",
                    "email": doc.client.email if doc.client else "", "total_ttc": str(doc.total_ttc),
                    "issue_date": doc.issue_date, "due_date": doc.due_date, "days": (date.today() - doc.due_date).days,
                    "level": max((h["level"] for h in ok), default=0), "last": ok[-1]["date"] if ok else None,
                    "history": hist}

        @router.get("/overdue")
        def list_overdue():
            with ctx.sessionmaker() as db:
                return [row(db, d) for d in overdue(db)]

        @router.get("/preview/{doc_id}/{level}")
        def preview(doc_id: int, level: int, lang: str = "fr"):
            with ctx.sessionmaker() as db:
                doc = db.get(Document, doc_id)
                if doc is None:
                    raise HTTPException(404)
                tpl = config(db, lang)["templates"][str(level)]
                vals = values(db, doc, lang=lang)
                return {"to": doc.client.email if doc.client else "", "subject": fill(tpl["subject"], vals),
                        "body": fill(tpl["body"], vals)}

        @router.post("/remind/{doc_id}")
        def remind(doc_id: int, data: RemindIn):
            with ctx.sessionmaker() as db:
                doc = db.get(Document, doc_id)
                if doc is None or doc.type != "invoice":
                    raise HTTPException(404)
                entry = deliver(db, doc, data.level, data.to, data.subject, data.body, data.attach_pdf, auto=False)
                if entry["status"] != "sent":
                    raise ModuleError(f"Envoi impossible : {entry['error']}", "send_failed", error=entry["error"])
                return entry

        @router.get("/config")
        def get_config(lang: str | None = None):
            with ctx.sessionmaker() as db:
                return config(db, lang)

        @router.put("/config")
        def put_config(data: dict):
            with ctx.sessionmaker() as db:
                clean = {k: v for k, v in data.items() if k in DEFAULTS}
                if "delays" in clean:
                    clean["delays"] = sorted(max(1, int(x)) for x in clean["delays"])[:3]
                ctx.set_config(db, clean)
                return config(db)

        def job(db) -> None:
            """Relances automatiques : au plus une par facture et par niveau."""
            cfg = config(db)
            if not cfg.get("auto"):
                return
            from sandik.services import mailer
            from sandik.services.settings_store import get_setting

            if not mailer.configured(get_setting(db, ctx.edition, "email")):
                return
            for doc in overdue(db):
                info = row(db, doc)
                if not info["email"]:
                    continue
                for level, delay in sorted(enumerate(cfg["delays"], start=1), reverse=True):
                    if info["days"] >= int(delay):
                        if info["level"] < level and not any(h["level"] == level for h in info["history"]):
                            tpl = cfg["templates"][str(level)]
                            vals = values(db, doc, lang=cfg.get("language") or "fr")
                            deliver(db, doc, level, "", fill(tpl["subject"], vals), fill(tpl["body"], vals),
                                    bool(cfg.get("attach_pdf", True)), auto=True)
                        break

        ctx.every(6 * 3600, job)
        ctx.add_router(router)
        url = ctx.add_static(Path(__file__).parent / "static")
        ctx.add_menu(TX.label("menu"), f"{url}/", icon="bell")
        self.job = job  # pour les tests
