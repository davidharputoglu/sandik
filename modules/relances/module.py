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
from sandik.modules import Module, ModuleError

log = logging.getLogger("sandik.relances")

TEMPLATES_FR = {
    "1": {"subject": "Rappel : facture {numero} arrivée à échéance",
          "body": "Bonjour,\n\nSauf erreur de notre part, la facture {numero} du {date} d'un montant de {montant} TTC, "
                  "arrivée à échéance le {echeance}, reste à régler.\n\nS'il s'agit d'un oubli, nous vous remercions de "
                  "procéder au règlement dès que possible. Si votre paiement est en cours, merci de ne pas tenir compte "
                  "de ce message.\n\nCordialement,\n{entreprise}"},
    "2": {"subject": "Relance : facture {numero} impayée",
          "body": "Bonjour,\n\nMalgré notre premier rappel, la facture {numero} d'un montant de {montant} TTC, échue "
                  "depuis le {echeance} ({jours} jours de retard), n'est toujours pas réglée.\n\nNous vous demandons de "
                  "bien vouloir procéder à son règlement sous huit jours.\n\nCordialement,\n{entreprise}"},
    "3": {"subject": "Mise en demeure de payer — facture {numero}",
          "body": "Madame, Monsieur,\n\nMalgré nos relances, la facture {numero} du {date} d'un montant de {montant} TTC, "
                  "échue le {echeance}, demeure impayée à ce jour ({jours} jours de retard).\n\nNous vous mettons en "
                  "demeure de régler cette somme sous quinze jours à compter de la réception du présent courrier. "
                  "Conformément à nos conditions de vente, des pénalités de retard sont exigibles{indemnite}.\n\n"
                  "À défaut de règlement dans ce délai, nous engagerons une procédure de recouvrement.\n\n{entreprise}"},
}
TEMPLATES_EN = {
    "1": {"subject": "Reminder: invoice {numero} is due",
          "body": "Hello,\n\nUnless we are mistaken, invoice {numero} dated {date} for {montant} incl. VAT, due on {echeance}, "
                  "is still unpaid.\n\nIf this is an oversight, please arrange payment as soon as possible. If your payment is "
                  "on its way, please disregard this message.\n\nKind regards,\n{entreprise}"},
    "2": {"subject": "Second reminder: invoice {numero} unpaid",
          "body": "Hello,\n\nDespite our first reminder, invoice {numero} for {montant} incl. VAT, due since {echeance} "
                  "({jours} days overdue), is still unpaid.\n\nPlease settle it within eight days.\n\nKind regards,\n{entreprise}"},
    "3": {"subject": "Formal notice to pay — invoice {numero}",
          "body": "Dear Sir or Madam,\n\nDespite our reminders, invoice {numero} dated {date} for {montant} incl. VAT, due on "
                  "{echeance}, remains unpaid ({jours} days overdue).\n\nWe hereby give you formal notice to pay this amount "
                  "within fifteen days. Under our terms of sale, late-payment penalties are due{indemnite}.\n\nFailing payment "
                  "within this period, we will start recovery proceedings.\n\n{entreprise}"},
}
TEMPLATES_TR = {
    "1": {"subject": "Hatırlatma: {numero} numaralı faturanın vadesi geldi",
          "body": "Merhaba,\n\nYanılmıyorsak, {echeance} vadeli, {date} tarihli ve {montant} (KDV dahil) tutarındaki {numero} "
                  "numaralı fatura henüz ödenmemiştir.\n\nBir unutkanlık söz konusuysa ödemenizi en kısa sürede yapmanızı rica "
                  "ederiz. Ödemeniz yoldaysa bu mesajı dikkate almayınız.\n\nSaygılarımızla,\n{entreprise}"},
    "2": {"subject": "İkinci hatırlatma: {numero} numaralı fatura ödenmedi",
          "body": "Merhaba,\n\nİlk hatırlatmamıza rağmen {echeance} vadeli ve {montant} (KDV dahil) tutarındaki {numero} "
                  "numaralı fatura ({jours} gün gecikme) hâlâ ödenmemiştir.\n\nSekiz gün içinde ödemenizi rica ederiz."
                  "\n\nSaygılarımızla,\n{entreprise}"},
    "3": {"subject": "Ödeme ihtarı — {numero} numaralı fatura",
          "body": "Sayın ilgili,\n\nHatırlatmalarımıza rağmen {date} tarihli, {echeance} vadeli ve {montant} (KDV dahil) tutarındaki "
                  "{numero} numaralı fatura bugün itibarıyla ödenmemiştir ({jours} gün gecikme).\n\nBu tutarı on beş gün içinde "
                  "ödemeniz için ihtar ederiz. Satış koşullarımız uyarınca gecikme faizi uygulanır{indemnite}.\n\nBu süre içinde "
                  "ödeme yapılmazsa tahsilat işlemlerini başlatacağız.\n\n{entreprise}"},
}
TEMPLATES = {"fr": TEMPLATES_FR, "en": TEMPLATES_EN, "tr": TEMPLATES_TR}
INDEMNITIES = {"fr": "", "en": ", together with the fixed 40 EUR recovery fee (French Commercial Code, art. L441-10)",
               "tr": " ve 40 EUR sabit tahsilat masrafı tazminatı talep edilir (Fransız Ticaret Kanunu md. L441-10)"}
DEFAULTS: dict[str, Any] = {"auto": False, "delays": [7, 15, 30], "attach_pdf": True, "language": "fr",
                            "templates": {}}
INDEMNITY = ", ainsi que l'indemnité forfaitaire pour frais de recouvrement de 40 € (art. L441-10 du Code de commerce)"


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
            base = TEMPLATES.get(lang or cfg.get("language") or "fr", TEMPLATES_FR)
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
            money = f"{doc.total_ttc:,.2f}".replace(",", " ").replace(".", ",") + " €"
            pro = doc.client is not None and doc.client.kind != "individual"
            return {"numero": doc.number or "", "client": doc.client.name if doc.client else "",
                    "montant": money, "date": doc.issue_date.strftime("%d/%m/%Y") if doc.issue_date else "",
                    "echeance": doc.due_date.strftime("%d/%m/%Y") if doc.due_date else "",
                    "jours": str(((today or date.today()) - doc.due_date).days) if doc.due_date else "0",
                    "entreprise": company.get("name") or ctx.edition.name,
                    "indemnite": (INDEMNITIES.get(lang) or INDEMNITY) if pro else ""}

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
                raise ModuleError("Configurez d'abord l'envoi des e-mails (Paramètres → E-mail).")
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
                    raise ModuleError(f"Envoi impossible : {entry['error']}")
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
        ctx.add_menu({"fr": "Relances", "en": "Reminders", "tr": "Hatırlatmalar"}, f"{url}/", icon="bell")
        self.job = job  # pour les tests
