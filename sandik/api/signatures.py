# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Signature en ligne des devis : envoi du lien (connecté) et page publique du client (sans compte)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import EmailLog, SignatureRequest, User
from ..schemas import RefuseIn, SignIn, SignRequestIn, dump_document
from ..services import documents as svc
from ..services import signatures as sig
from ..services.settings_store import get_setting
from .auth import require_user
from .documents import _get, build_pdf

log = logging.getLogger("sandik.signatures")
router = APIRouter(prefix="/api", tags=["signature"], dependencies=[Depends(require_user)])
public = APIRouter(prefix="/api/sign", tags=["signature"])


def base_url(request: Request, db: Session) -> str:
    """Adresse publique de l'application (Paramètres → Réseau), sinon celle utilisée par l'utilisateur."""
    public_url = (get_setting(db, request.app.state.edition, "network").get("public_url") or "").strip()
    return (public_url or str(request.base_url)).rstrip("/")


def sign_link(request: Request, db: Session, token: str) -> str:
    return f"{base_url(request, db)}/#/signer/{token}"


def _labels(lang: str):
    from ..services.pdf import Fmt, Labels

    labels = Labels(lang)
    return labels, Fmt(labels.lang)


def _fill(text: str, **values: str) -> str:
    for k, v in values.items():
        text = text.replace("{" + k + "}", str(v))
    return text


# ---------------------------------------------------------------- côté entreprise (connecté)
@router.post("/documents/{doc_id}/signature")
def request_signature(doc_id: int, data: SignRequestIn, request: Request, db: Session = Depends(get_db),
                      user: User | None = Depends(require_user)):
    from ..services import mailer

    ed = request.app.state.edition
    cfg = get_setting(db, ed, "signature")
    if not cfg.get("enabled", True):
        raise svc.BusinessError("sign.disabled", "La signature en ligne est désactivée (Paramètres → Signature).")
    doc = _get(db, doc_id)
    mail_cfg = get_setting(db, ed, "email")
    to: list[str] = []
    try:
        if data.send_email:
            if not mailer.configured(mail_cfg):
                raise mailer.MailError("email.not_configured")
            to, cc = mailer.parse_addresses(data.to), mailer.parse_addresses(data.cc)
        else:
            cc = []
    except mailer.MailError as exc:
        raise svc.BusinessError(exc.code, exc.message) from exc
    req, token = sig.create_request(db, doc, ", ".join(to), int(cfg.get("validity_days") or 30),
                                    created_by=(user.email if user else ""))
    db.flush()
    link = sign_link(request, db, token)
    t, f = _labels(data.lang)
    if data.send_email:
        company = get_setting(db, ed, "company")
        values = {"link": link, "lien": link, "expires": f.date(req.expires_at.date()), "number": doc.number or "",
                  "company": company.get("name") or ed.name, "total": f.money(doc.total_ttc)}
        subject = _fill(data.subject or t("mail.sign_subject"), **values)
        body = _fill(data.body or t("mail.sign_body"), **values)
        if link not in body:
            body = f"{body.rstrip()}\n\n{link}\n"
        attachments = []
        if data.attach_pdf:
            pdf, name = build_pdf(request, db, doc, data.lang)
            attachments.append((name, pdf, "application/pdf"))
        entry = EmailLog(document_id=doc.id, recipients=", ".join(to + cc), subject=subject,
                         attachment=attachments[0][0] if attachments else "")
        try:
            mailer.send(mail_cfg, to=to, cc=cc, subject=subject, body=body, attachments=attachments)
        except mailer.MailError as exc:
            db.rollback()
            entry.status, entry.error = "error", exc.message
            db.add(entry)
            db.commit()
            raise svc.BusinessError(exc.code, exc.message, params={"error": exc.message}) from exc
        db.add(entry)
    db.commit()
    return {"url": link, "request": sig.dump_request(req, doc), "document": dump_document(_get(db, doc.id))}


@router.get("/documents/{doc_id}/signatures")
def list_signatures(doc_id: int, db: Session = Depends(get_db)):
    doc = _get(db, doc_id)
    reqs = db.scalars(select(SignatureRequest).where(SignatureRequest.document_id == doc_id)
                      .order_by(SignatureRequest.id.desc()))
    return [sig.dump_request(r, doc) for r in reqs]


@router.delete("/documents/{doc_id}/signatures/{req_id}")
def cancel_signature(doc_id: int, req_id: int, db: Session = Depends(get_db)):
    req = db.get(SignatureRequest, req_id)
    if req is None or req.document_id != doc_id:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Demande introuvable."})
    if req.status == "pending":
        req.status = "cancelled"
        db.commit()
    return sig.dump_request(req)


# ---------------------------------------------------------------- page publique du client
def _open(db: Session, token: str):
    found = sig.find(db, token)
    if found is None:
        raise HTTPException(status_code=404, detail={"code": "sign.not_found", "message": "Lien inconnu.",
                                                     "details": [], "params": {}})
    return found


def _public_doc(doc) -> dict:
    data = dump_document(doc)
    for key in ("integrity_hash", "actions", "editable", "extra", "issuer", "source_id", "created_at", "updated_at"):
        data.pop(key, None)
    return data


@public.get("/{token}")
def sign_page(token: str, request: Request, db: Session = Depends(get_db)):
    from .edition import _logo_path

    req, doc = _open(db, token)
    ed = request.app.state.edition
    company = get_setting(db, ed, "company")
    cfg = get_setting(db, ed, "signature")
    sig.mark_opened(db, req)
    client = doc.client
    return {
        "state": sig.state(req, doc),
        "expires_at": req.expires_at,
        "signed_at": req.signed_at,
        "signer_name": req.signer_name,
        "ask_quality": bool(cfg.get("ask_quality", True)),
        "consent_text": cfg.get("consent_text") or "",
        "company": {k: company.get(k, "") for k in ("name", "legal_form", "siren", "address_line1", "address_line2",
                                                    "postal_code", "city", "email", "phone", "website")}
        | {"has_logo": _logo_path(request) is not None},
        "suggested": {"name": client.contact_name or (client.name if client.kind == "individual" else ""),
                      "email": req.email or client.email},
        "document": _public_doc(doc),
    }


@public.get("/{token}/logo")
def sign_logo(token: str, request: Request, db: Session = Depends(get_db)):
    from .edition import _logo_path

    _open(db, token)
    path = _logo_path(request)
    if path is None:
        raise HTTPException(status_code=404)
    return FileResponse(path)


@public.get("/{token}/pdf")
def sign_pdf(token: str, request: Request, lang: str = "fr", db: Session = Depends(get_db)):
    req, doc = _open(db, token)
    pdf, name = build_pdf(request, db, doc, lang)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{name}"', "Cache-Control": "no-store"})


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _notify(request: Request, db: Session, doc, req: SignatureRequest, lang: str) -> None:
    """Prévient l'entreprise (et le signataire, avec le devis signé) ; une erreur d'envoi ne bloque rien."""
    from ..services import mailer

    ed = request.app.state.edition
    mail_cfg = get_setting(db, ed, "email")
    if not mailer.configured(mail_cfg):
        return
    company = get_setting(db, ed, "company")
    t, f = _labels(lang)
    when = (req.signed_at.strftime("%d/%m/%Y %H:%M UTC") if req.signed_at else "")
    values = {"number": doc.number or "", "client": doc.client.name, "name": req.signer_name or "",
              "date": when, "total": f.money(doc.total_ttc), "comment": req.comment or "—",
              "company": company.get("name") or ed.name}
    attachments = []
    if req.status == "signed":
        try:
            pdf, name = build_pdf(request, db, doc, lang)
            attachments.append((name, pdf, "application/pdf"))
        except Exception:
            log.exception("PDF du devis signé impossible")
    notify_to = (get_setting(db, ed, "signature").get("notify_email") or mail_cfg.get("from_email") or "").strip()
    key = "signed" if req.status == "signed" else "refused"
    messages = []
    if notify_to:
        messages.append(([notify_to], t(f"mail.{key}_subject"), t(f"mail.{key}_body")))
    if req.status == "signed" and (req.signer_email or req.email):
        messages.append(([(req.signer_email or req.email).split(",")[0].strip()],
                         t("mail.confirm_subject"), t("mail.confirm_body")))
    for to, subject, body in messages:
        try:
            mailer.send(mail_cfg, to=to, cc=[], subject=_fill(subject, **values), body=_fill(body, **values),
                        attachments=attachments)
            db.add(EmailLog(document_id=doc.id, recipients=", ".join(to), subject=_fill(subject, **values),
                            attachment=attachments[0][0] if attachments else ""))
        except Exception as exc:  # pragma: no cover - dépend du serveur de messagerie
            log.warning("Notification de signature non envoyée : %s", exc)
    db.commit()


@public.post("/{token}")
def sign_document(token: str, data: SignIn, request: Request, db: Session = Depends(get_db)):
    req, doc = _open(db, token)
    sig.sign(db, req, doc, name=data.name, quality=data.quality, email=data.email, image=data.signature,
             accept=data.accept, ip=_client_ip(request), user_agent=request.headers.get("user-agent", ""),
             comment=data.comment)
    db.commit()
    request.app.state.modules.emit("document.signed", db=db, document=doc)
    db.commit()
    _notify(request, db, doc, req, data.lang)
    return {"state": "signed", "signed_at": req.signed_at, "proof_hash": req.proof_hash}


@public.post("/{token}/refuse")
def refuse_document(token: str, data: RefuseIn, request: Request, db: Session = Depends(get_db)):
    req, doc = _open(db, token)
    sig.refuse(db, req, doc, comment=data.comment, ip=_client_ip(request),
               user_agent=request.headers.get("user-agent", ""))
    db.commit()
    _notify(request, db, doc, req, data.lang)
    return {"state": "refused"}
