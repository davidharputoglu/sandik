# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Signature en ligne des devis.

Le client reçoit un lien unique par e-mail. Il lit le devis, indique son nom, dessine sa signature et
coche « bon pour accord ». C'est une *signature électronique simple* au sens du règlement eIDAS
(n° 910/2014) et des articles 1366 et 1367 du Code civil : sa valeur repose sur les éléments de preuve
conservés (empreinte du devis présenté, date et heure, adresse IP, navigateur, adresse e-mail à laquelle
le lien a été envoyé). Ces éléments sont scellés par une empreinte SHA-256 et repris dans un certificat
ajouté au PDF du devis signé.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Document, SignatureRequest
from .documents import BusinessError, now

MAX_IMAGE = 400_000  # octets (PNG en base64)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def fingerprint(doc: Document) -> str:
    """Empreinte du contenu du devis présenté au client (toute modification invalide le lien)."""
    payload = {
        "number": doc.number, "issue_date": doc.issue_date, "valid_until": doc.valid_until,
        "client_id": doc.client_id, "title": doc.title, "intro": doc.intro, "notes": doc.notes,
        "terms": doc.terms, "delivery_address": doc.delivery_address,
        "lines": [[ln.kind, ln.reference, ln.label, ln.description, ln.quantity, ln.unit, ln.unit_price,
                   ln.discount_percent, ln.vat_rate] for ln in doc.lines],
        "total_ht": doc.total_ht, "total_vat": doc.total_vat, "total_ttc": doc.total_ttc,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def create_request(db: Session, doc: Document, email: str, days: int, created_by: str = "") -> tuple[SignatureRequest, str]:
    if doc.type != "quote":
        raise BusinessError("sign.only_quotes", "Seuls les devis peuvent être signés en ligne.")
    if doc.status not in {"draft", "sent"}:
        raise BusinessError("sign.not_open", "Ce devis n'est plus en attente de réponse.")
    if not doc.lines or not any(ln.kind == "item" for ln in doc.lines):
        raise BusinessError("sign.empty", "Le devis ne contient aucune ligne.")
    for old in db.scalars(select(SignatureRequest).where(SignatureRequest.document_id == doc.id,
                                                         SignatureRequest.status == "pending")):
        old.status = "cancelled"
    token = secrets.token_urlsafe(32)
    req = SignatureRequest(
        document_id=doc.id, token_hash=token_hash(token), email=email, status="pending",
        document_hash=fingerprint(doc), created_by=created_by,
        expires_at=now() + timedelta(days=max(1, int(days or 30))),
    )
    db.add(req)
    if doc.status == "draft":
        doc.status, doc.sent_at = "sent", now()
    return req, token


def find(db: Session, token: str) -> tuple[SignatureRequest, Document] | None:
    if not token or len(token) > 200:
        return None
    req = db.scalar(select(SignatureRequest).where(SignatureRequest.token_hash == token_hash(token)))
    if req is None:
        return None
    doc = db.get(Document, req.document_id)
    return (req, doc) if doc is not None else None


def state(req: SignatureRequest, doc: Document) -> str:
    """pending | signed | refused | cancelled | expired | changed"""
    if req.status != "pending":
        return req.status
    if _aware(req.expires_at) < now():
        return "expired"
    if doc.status not in {"draft", "sent"} or fingerprint(doc) != req.document_hash:
        return "changed"
    return "pending"


def _check_open(req: SignatureRequest, doc: Document) -> None:
    current = state(req, doc)
    if current != "pending":
        raise BusinessError(f"sign.{current}", "Ce lien de signature n'est plus utilisable.")


def _clean_image(data: str) -> str:
    if not data or len(data) > MAX_IMAGE:
        raise BusinessError("sign.image_required", "Dessinez votre signature.")
    raw_b64 = data.split(",", 1)[1] if data.startswith("data:") else data
    try:
        raw = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise BusinessError("sign.image_required", "Dessinez votre signature.") from exc
    if not raw.startswith(PNG_MAGIC) or len(raw) < 200:
        raise BusinessError("sign.image_required", "Dessinez votre signature.")
    return base64.b64encode(raw).decode()


def _proof(req: SignatureRequest) -> str:
    payload = {
        "document_id": req.document_id, "document_hash": req.document_hash, "email": req.email,
        "requested_at": req.created_at, "opened_at": req.opened_at, "signed_at": req.signed_at,
        "status": req.status, "signer_name": req.signer_name, "signer_email": req.signer_email,
        "signer_quality": req.signer_quality, "ip": req.ip, "user_agent": req.user_agent,
        "comment": req.comment,
        "image": hashlib.sha256(req.signature_image.encode()).hexdigest() if req.signature_image else "",
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def mark_opened(db: Session, req: SignatureRequest) -> None:
    if req.opened_at is None and req.status == "pending":
        req.opened_at = now()
        db.commit()


def sign(db: Session, req: SignatureRequest, doc: Document, *, name: str, quality: str, email: str,
         image: str, accept: bool, ip: str, user_agent: str, comment: str = "") -> SignatureRequest:
    _check_open(req, doc)
    if not accept:
        raise BusinessError("sign.consent_required", "Cochez la case « Bon pour accord » pour signer.")
    if not name or len(name.strip()) < 2:
        raise BusinessError("sign.name_required", "Indiquez vos nom et prénom.")
    req.signature_image = _clean_image(image)
    req.signer_name, req.signer_quality = name.strip()[:255], (quality or "").strip()[:255]
    req.signer_email = (email or req.email or "").strip()[:255]
    req.ip, req.user_agent, req.comment = ip[:64], user_agent[:500], (comment or "").strip()[:2000]
    req.signed_at, req.status = now(), "signed"
    if req.opened_at is None:
        req.opened_at = req.signed_at
    req.proof_hash = _proof(req)
    doc.status, doc.decided_at = "accepted", req.signed_at
    doc.extra = {**(doc.extra or {}), "signature": {
        "request_id": req.id, "name": req.signer_name, "signed_at": req.signed_at.isoformat()}}
    return req


def refuse(db: Session, req: SignatureRequest, doc: Document, *, comment: str, ip: str, user_agent: str) -> SignatureRequest:
    _check_open(req, doc)
    req.status, req.comment = "refused", (comment or "").strip()[:2000]
    req.ip, req.user_agent, req.signed_at = ip[:64], user_agent[:500], now()
    req.proof_hash = _proof(req)
    doc.status, doc.decided_at = "refused", req.signed_at
    return req


def signed_request(db: Session, doc: Document) -> SignatureRequest | None:
    return db.scalar(select(SignatureRequest).where(SignatureRequest.document_id == doc.id,
                                                    SignatureRequest.status == "signed")
                     .order_by(SignatureRequest.id.desc()))


def proof_for_pdf(req: SignatureRequest | None) -> dict[str, Any] | None:
    if req is None:
        return None
    iso = lambda v: _aware(v).isoformat() if v else ""  # noqa: E731
    return {
        "name": req.signer_name, "quality": req.signer_quality, "email": req.signer_email or req.email,
        "sent_to": req.email, "requested_at": iso(req.created_at), "opened_at": iso(req.opened_at),
        "signed_at": iso(req.signed_at), "ip": req.ip, "user_agent": req.user_agent, "image": req.signature_image,
        "document_hash": req.document_hash, "proof_hash": req.proof_hash, "comment": req.comment,
    }


def dump_request(req: SignatureRequest, doc: Document | None = None) -> dict[str, Any]:
    return {
        "id": req.id, "email": req.email, "status": state(req, doc) if doc is not None else req.status,
        "created_at": req.created_at, "expires_at": req.expires_at, "opened_at": req.opened_at,
        "signed_at": req.signed_at, "signer_name": req.signer_name, "signer_quality": req.signer_quality,
        "ip": req.ip, "comment": req.comment, "proof_hash": req.proof_hash, "created_by": req.created_by,
    }
