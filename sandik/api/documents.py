# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Devis, factures, avoirs et tableau de bord."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..models import Client, Document, EmailLog
from ..schemas import ActionIn, DocumentIn, EmailIn, dump_document
from ..services import documents as svc
from ..services.settings_store import get_setting
from .auth import require_user

router = APIRouter(prefix="/api", tags=["documents"], dependencies=[Depends(require_user)])


def _get(db: Session, doc_id: int) -> Document:
    doc = db.get(Document, doc_id, options=[selectinload(Document.lines), selectinload(Document.client)])
    if not doc:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Document introuvable."})
    return doc


def _payload(data: DocumentIn) -> dict:
    payload = data.model_dump(exclude_unset=True, exclude={"type"})
    if data.lines is not None:
        payload["lines"] = [line.model_dump() for line in data.lines]
    return payload


@router.get("/documents")
def list_documents(type: str | None = None, status: str | None = None, client_id: int | None = None,
                   q: str = "", db: Session = Depends(get_db)):
    stmt = select(Document).options(selectinload(Document.client)).order_by(Document.id.desc())
    if type:
        stmt = stmt.where(Document.type == type)
    if status:
        stmt = stmt.where(Document.status == status)
    if client_id:
        stmt = stmt.where(Document.client_id == client_id)
    if q:
        like = f"%{q.strip().lower()}%"
        stmt = stmt.join(Client).where(or_(func.lower(Document.number).like(like),
                                           func.lower(Document.title).like(like),
                                           func.lower(Client.name).like(like)))
    return [dump_document(d, full=False) for d in db.scalars(stmt).unique()]


@router.post("/documents", status_code=201)
def create_document(data: DocumentIn, request: Request, db: Session = Depends(get_db)):
    if not data.type:
        raise HTTPException(status_code=422, detail={"code": "doc.unknown_type", "message": "Type de document manquant."})
    doc = svc.create_document(db, request.app.state.edition, data.type, _payload(data))
    db.flush()
    request.app.state.modules.emit("document.created", db=db, document=doc)
    db.commit()
    return dump_document(doc)


@router.get("/documents/{doc_id}")
def get_document(doc_id: int, db: Session = Depends(get_db)):
    return dump_document(_get(db, doc_id))


@router.put("/documents/{doc_id}")
def update_document(doc_id: int, data: DocumentIn, request: Request, db: Session = Depends(get_db)):
    doc = svc.update_document(db, request.app.state.edition, _get(db, doc_id), _payload(data))
    request.app.state.modules.emit("document.updated", db=db, document=doc)
    db.commit()
    return dump_document(doc)


@router.delete("/documents/{doc_id}")
def delete_document(doc_id: int, db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    if "delete" not in svc.allowed_actions(doc):
        raise HTTPException(status_code=409, detail={"code": "doc.not_deletable", "message": "Un document émis ne peut pas être supprimé."})
    db.delete(doc)
    db.commit()
    return {"deleted": True}


@router.post("/documents/{doc_id}/actions/{action}")
def document_action(doc_id: int, action: str, request: Request, data: ActionIn | None = None,
                    db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    params = data.model_dump() if data else {}
    result = svc.run_action(db, request.app.state.edition, doc, action, params, request.app.state.modules)
    db.commit()
    return dump_document(_get(db, result.id))


def _pdf_context(request: Request, db: Session) -> dict:
    from .edition import _logo_path

    ed = request.app.state.edition
    settings = {k: get_setting(db, ed, k) for k in ("company", "documents", "appearance")}
    accent = settings["appearance"].get("document_accent") or next(
        (th.get("primary_strong") for th in ed.themes if th.get("mode") == "light" and th.get("primary_strong")), "#0b8079")
    return {"settings": settings, "accent": accent, "logo": _logo_path(request)}


def _facturx_wanted(doc: Document) -> bool:
    return doc.type in {"invoice", "credit_note"} and doc.status != "draft"


def _xml_for(db: Session, doc: Document, ctx: dict) -> bytes:
    from ..services.facturx import build_xml

    source = dump_document(_get(db, doc.source_id)) if doc.type == "credit_note" and doc.source_id else None
    return build_xml(dump_document(doc), ctx["settings"]["company"], ctx["settings"], source)


def _field_mentions(request: Request, db: Session, doc: Document, lang: str) -> list[str]:
    """Champs personnalisés marqués « afficher sur le PDF » (document et client)."""
    from ..models import CustomField

    specs = [(f.entity, f.key, f.label, f.type) for f in db.scalars(
        select(CustomField).where(CustomField.show_on_pdf.is_(True)).order_by(CustomField.position, CustomField.id))]
    specs += [(f.entity, f.key, f.label, f.type) for f in request.app.state.modules.fields if f.show_on_pdf]
    client_extra = (doc.client_snapshot or {}).get("extra") or (doc.client.extra if doc.client else {}) or {}
    out = []
    for entity, key, label, ftype in specs:
        source = doc.extra if entity == "document" else client_extra if entity == "client" else None
        value = (source or {}).get(key)
        if value in (None, "", False, []):
            continue
        if isinstance(label, dict):
            label = label.get(lang) or label.get("en") or label.get("fr") or key
        if value is True:
            value = {"fr": "oui", "tr": "evet"}.get(lang, "yes")
        out.append(f"{label} : {value}")
    return out


def build_pdf(request: Request, db: Session, doc: Document, lang: str) -> tuple[bytes, str]:
    """PDF du document et son nom de fichier. Facture ou avoir émis : PDF/A-3 Factur-X (EN 16931)."""
    from ..services.pdf import Labels, render_pdf

    ctx = _pdf_context(request, db)
    data = dump_document(doc)
    labels = Labels(lang)
    title = f"{labels('types.' + doc.type)} {doc.number or ''}".strip()
    if doc.type == "invoice" and (doc.extra or {}).get("kind") == "deposit":
        title = f"{labels('types.deposit')} {doc.number or ''}".strip()
    signature = None
    if doc.type == "quote" and doc.status == "accepted":
        from ..services.signatures import proof_for_pdf, signed_request

        signature = proof_for_pdf(signed_request(db, doc))
    mentions = _field_mentions(request, db, doc, labels.lang) + request.app.state.modules.mentions(doc, db, ctx["settings"], labels.lang)
    pdf = render_pdf(data, ctx["settings"]["company"], ctx["settings"], lang=labels.lang, accent=ctx["accent"],
                     logo=ctx["logo"], title=title, mentions_extra=mentions, signature=signature)
    if _facturx_wanted(doc):
        from ..services.facturx import make_facturx  # noqa: F811

        try:
            pdf = make_facturx(pdf, _xml_for(db, doc, ctx), title=title,
                               author=(data.get("issuer") or {}).get("name") or "", lang=labels.lang)
        except Exception as exc:  # XML refusé par le contrôle XSD : on le signale clairement
            raise svc.BusinessError("facturx.invalid", f"Factur-X : {exc}") from exc
    return pdf, f"{title.replace(' ', '-') or 'document'}.pdf"


@router.get("/documents/{doc_id}/pdf")
def document_pdf(doc_id: int, request: Request, lang: str = "fr", download: bool = False,
                 db: Session = Depends(get_db)):
    """PDF du document. Facture ou avoir émis : PDF/A-3 Factur-X (profil EN 16931)."""
    pdf, name = build_pdf(request, db, _get(db, doc_id), lang)
    disposition = "attachment" if download else "inline"
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": f"{disposition}; filename=\"{name.encode('ascii', 'replace').decode()}\"; "
                               f"filename*=UTF-8''{quote(name)}",
        "Cache-Control": "no-store",
    })


@router.get("/documents/{doc_id}/facturx.xml")
def document_facturx_xml(doc_id: int, request: Request, db: Session = Depends(get_db)):
    """Données Factur-X (XML CII EN 16931) d'une facture ou d'un avoir émis — pour contrôle."""
    doc = _get(db, doc_id)
    if not _facturx_wanted(doc):
        raise HTTPException(status_code=409, detail={"code": "facturx.not_issued",
                                                     "message": "Disponible pour les factures et avoirs émis."})
    return Response(_xml_for(db, doc, _pdf_context(request, db)), media_type="application/xml")


def _dump_log(log: EmailLog) -> dict:
    return {"id": log.id, "recipients": log.recipients, "subject": log.subject, "attachment": log.attachment,
            "status": log.status, "error": log.error, "sent_at": log.sent_at}


@router.get("/documents/{doc_id}/emails")
def document_emails(doc_id: int, db: Session = Depends(get_db)):
    _get(db, doc_id)
    logs = db.scalars(select(EmailLog).where(EmailLog.document_id == doc_id).order_by(EmailLog.id.desc()))
    return [_dump_log(x) for x in logs]


@router.post("/documents/{doc_id}/email")
def send_document(doc_id: int, data: EmailIn, request: Request, db: Session = Depends(get_db)):
    """Envoie le document par e-mail (PDF ou Factur-X en pièce jointe) ; un devis brouillon passe « envoyé »."""
    from ..services import mailer

    doc = _get(db, doc_id)
    cfg = get_setting(db, request.app.state.edition, "email")
    try:
        if not mailer.configured(cfg):
            raise mailer.MailError("email.not_configured")
        to, cc = mailer.parse_addresses(data.to), mailer.parse_addresses(data.cc)
        attachments = []
        if data.attach_pdf:
            pdf, name = build_pdf(request, db, doc, data.lang)
            attachments.append((name, pdf, "application/pdf"))
    except mailer.MailError as exc:
        raise svc.BusinessError(exc.code, exc.message) from exc
    log = EmailLog(document_id=doc.id, recipients=", ".join(to + cc), subject=data.subject,
                   attachment=attachments[0][0] if attachments else "")
    try:
        mailer.send(cfg, to=to, cc=cc, subject=data.subject, body=data.body, attachments=attachments)
    except mailer.MailError as exc:
        log.status, log.error = "error", exc.message
        db.add(log)
        db.commit()
        raise svc.BusinessError(exc.code, exc.message, params={"error": exc.message}) from exc
    db.add(log)
    if doc.type == "quote" and doc.status == "draft":
        svc.run_action(db, request.app.state.edition, doc, "send", {}, request.app.state.modules)
    db.commit()
    return {"log": _dump_log(log), "document": dump_document(_get(db, doc.id))}


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db)):
    today = date.today()
    year_start = date(today.year, 1, 1)
    docs = list(db.scalars(select(Document).options(selectinload(Document.client))))

    def total(items, attr="total_ht") -> str:
        return format(sum((getattr(d, attr) for d in items), Decimal("0")), "f")

    quotes_open = [d for d in docs if d.type == "quote" and d.status in {"draft", "sent"}]
    quotes_won = [d for d in docs if d.type == "quote" and d.status == "accepted"
                  and d.decided_at and d.decided_at.date() >= year_start]
    unpaid = [d for d in docs if d.type == "invoice" and d.status == "issued"]
    overdue = [d for d in unpaid if d.due_date and d.due_date < today]
    invoiced = [d for d in docs if d.type == "invoice" and d.status in {"issued", "paid"}
                and d.issue_date and d.issue_date >= year_start]
    credits = [d for d in docs if d.type == "credit_note" and d.status == "issued"
               and d.issue_date and d.issue_date >= year_start]
    revenue = sum((d.total_ht for d in invoiced), Decimal("0")) - sum((d.total_ht for d in credits), Decimal("0"))
    recent = sorted(docs, key=lambda d: d.updated_at, reverse=True)[:8]
    return {
        "year": today.year,
        "revenue_ht": format(revenue, "f"),
        "quotes_open": {"count": len(quotes_open), "total_ht": total(quotes_open)},
        "quotes_won": {"count": len(quotes_won), "total_ht": total(quotes_won)},
        "unpaid": {"count": len(unpaid), "total_ttc": total(unpaid, "total_ttc")},
        "overdue": {"count": len(overdue), "total_ttc": total(overdue, "total_ttc")},
        "recent": [dump_document(d, full=False) for d in recent],
    }
