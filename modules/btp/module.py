# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Module « Bâtiment & travaux » pour sandik.

* Ouvrages à prix composés (fournitures, main-d'œuvre, matériel, coefficient de vente),
  ajoutés au catalogue d'articles en un clic.
* Situations de travaux : factures d'avancement cumulé à partir d'un devis accepté.
* Métré : calcul des quantités (longueur × largeur × hauteur × nombre) ajoutées à un devis.
* Retenue de garantie (5 % par défaut) sur les situations.
* Sous-traitance BTP : autoliquidation de la TVA (art. 283-2 nonies du CGI) pour les clients concernés.
* Mentions : assurance décennale (art. L243-2 du Code des assurances) et attestation du client pour
  les taux réduits de TVA de 10 % et 5,5 % (art. 279-0 bis et 278-0 bis A du CGI).
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from sandik.models import Article, Document
from sandik.modules import Module, ModuleError, ModuleTexts
from sandik.schemas import dump_document
from sandik.services import documents as svc
from sandik.services.settings_store import get_setting

TX = ModuleTexts(Path(__file__).parent)
# Textes par défaut des mentions légales : traduits (i18n/<langue>.json), modifiables dans les réglages.
TEXT_DEFAULTS = ("decennale_area", "reduced_vat_text", "autoliquidation_text")
DEFAULTS: dict[str, Any] = {
    "decennale_insurer": "",
    "decennale_policy": "",
    "decennale_on_quotes": True,
    "decennale_on_invoices": True,
    "reduced_vat_mention": True,
    "retention_percent": "5",
    "default_coefficient": "1.35",
}
CENT = Decimal("0.01")


def dec(value: Any, default: str = "0") -> Decimal:
    try:
        return Decimal(str(value if value not in (None, "") else default))
    except InvalidOperation:
        return Decimal(default)


def price_of(ouvrage: dict) -> dict[str, str]:
    """Déboursé sec par nature, prix de vente HT (déboursé × coefficient) et marge."""
    totals = {"fourniture": Decimal(0), "main_oeuvre": Decimal(0), "materiel": Decimal(0)}
    for comp in ouvrage.get("components") or []:
        kind = comp.get("kind") if comp.get("kind") in totals else "fourniture"
        totals[kind] += dec(comp.get("qty")) * dec(comp.get("cost"))
    cost = sum(totals.values())
    sale = (cost * dec(ouvrage.get("coefficient"), "1")).quantize(CENT, rounding=ROUND_HALF_UP)
    return {**{k: str(v.quantize(CENT, rounding=ROUND_HALF_UP)) for k, v in totals.items()},
            "cost": str(cost.quantize(CENT, rounding=ROUND_HALF_UP)), "price": str(sale),
            "margin": str((sale - cost).quantize(CENT, rounding=ROUND_HALF_UP))}


class Component(BaseModel):
    label: str = ""
    kind: str = "fourniture"  # fourniture | main_oeuvre | materiel
    qty: str = "1"
    unit: str = ""
    cost: str = "0"


class OuvrageIn(BaseModel):
    code: str = ""
    label: str = Field(min_length=1)
    unit: str = "u"
    vat_rate: str = "10"
    coefficient: str = "1.35"
    description: str = ""
    components: list[Component] = []


class SituationIn(BaseModel):
    percents: dict[str, Decimal]
    retention_percent: Decimal | None = None
    lang: str = "fr"  # langue des libellés de la facture de situation


class MetreIn(BaseModel):
    document_id: int
    label: str = Field(min_length=1)
    unit: str = "m²"
    quantity: Decimal
    unit_price: Decimal = Decimal(0)
    vat_rate: Decimal = Decimal(10)
    detail: str = ""


class Btp(Module):
    def setup(self, ctx) -> None:
        ouvrages = ctx.store("ouvrages")
        history = ctx.store("situations")
        router = APIRouter()

        def config(db, lang: str | None = "fr") -> dict:
            """Réglages ; les mentions non personnalisées sont données dans la langue demandée."""
            return {**DEFAULTS, **{k: TX.get(k, lang) for k in TEXT_DEFAULTS}, **ctx.get_config(db)}

        # ---------------------------------------------------------------- réglages
        @router.get("/config")
        def get_config(lang: str = "fr"):
            with ctx.sessionmaker() as db:
                return config(db, lang)

        @router.put("/config")
        def put_config(data: dict, lang: str = "fr"):
            with ctx.sessionmaker() as db:
                ctx.set_config(db, {k: v for k, v in data.items() if k in DEFAULTS or k in TEXT_DEFAULTS})
                return config(db, lang)

        # ---------------------------------------------------------------- ouvrages
        @router.get("/ouvrages")
        def list_ouvrages():
            with ctx.sessionmaker() as db:
                return [{**o, **price_of(o)} for o in ouvrages.list(db)]

        @router.post("/ouvrages")
        def add_ouvrage(data: OuvrageIn):
            with ctx.sessionmaker() as db:
                o = ouvrages.add(db, data.model_dump())
                return {**o, **price_of(o)}

        @router.put("/ouvrages/{oid}")
        def put_ouvrage(oid: int, data: OuvrageIn):
            with ctx.sessionmaker() as db:
                o = ouvrages.update(db, oid, data.model_dump())
                if o is None:
                    raise HTTPException(404)
                return {**o, **price_of(o)}

        @router.delete("/ouvrages/{oid}")
        def del_ouvrage(oid: int):
            with ctx.sessionmaker() as db:
                return {"deleted": ouvrages.delete(db, oid)}

        @router.post("/ouvrages/{oid}/catalogue")
        def to_catalogue(oid: int, lang: str = "fr"):
            """Crée ou met à jour l'article du catalogue correspondant (prix de vente calculé)."""
            with ctx.sessionmaker() as db:
                o = ouvrages.get(db, oid)
                if o is None:
                    raise HTTPException(404)
                art = db.get(Article, o["article_id"]) if o.get("article_id") else None
                if art is None:
                    art = Article(label=o["label"])
                    db.add(art)
                names = {k: TX.get(f"kind_{k}", lang) for k in ("fourniture", "main_oeuvre", "materiel")}
                detail = "\n".join(f"{names.get(c.get('kind'), '')} : {c.get('label')} ({c.get('qty')} {c.get('unit') or ''})".strip()
                                   for c in o.get("components") or [] if c.get("label"))
                art.reference, art.label, art.unit = o.get("code") or "", o["label"], o.get("unit") or "u"
                art.unit_price, art.vat_rate, art.nature = dec(price_of(o)["price"]), dec(o.get("vat_rate"), "10"), "service"
                art.description = o.get("description") or detail
                art.extra = {**(art.extra or {}), "btp_ouvrage": oid}
                art.archived = False
                db.flush()
                ouvrages.update(db, oid, {"article_id": art.id})
                return {"article_id": art.id, "price": str(art.unit_price)}

        # ---------------------------------------------------------------- situations de travaux
        def done_situations(db, quote_id: int) -> list[dict]:
            out = []
            for s in history.list(db, where=lambda s: s.get("quote_id") == quote_id):
                inv = db.get(Document, s.get("invoice_id") or 0)
                if inv is not None:  # brouillon supprimé : la situation ne compte plus
                    out.append({**s, "invoice_number": inv.number, "invoice_status": inv.status,
                                "total_ttc": str(inv.total_ttc)})
            return sorted(out, key=lambda s: s.get("number", 0))

        def get_quote(db, quote_id: int) -> Document:
            q = db.get(Document, quote_id)
            if q is None or q.type != "quote":
                raise HTTPException(404)
            return q

        @router.get("/situations")
        def quotes_for_situations():
            with ctx.sessionmaker() as db:
                quotes = db.scalars(select(Document).where(Document.type == "quote", Document.status == "accepted")
                                    .order_by(Document.id.desc()))
                out = []
                for q in quotes:
                    done = done_situations(db, q.id)
                    out.append({"id": q.id, "number": q.number, "title": q.title, "client_name": q.client.name,
                                "total_ht": str(q.total_ht), "situations": len(done),
                                "progress": done[-1].get("progress", "0") if done else "0"})
                return out

        @router.get("/situations/{quote_id}")
        def situation_state(quote_id: int):
            with ctx.sessionmaker() as db:
                q = get_quote(db, quote_id)
                done = done_situations(db, q.id)
                previous = done[-1].get("percents", {}) if done else {}
                lines = [{"id": ln.id, "kind": ln.kind, "label": ln.label, "quantity": str(ln.quantity), "unit": ln.unit,
                          "unit_price": str(ln.unit_price), "vat_rate": str(ln.vat_rate), "total_ht": str(ln.total_ht),
                          "previous": str(previous.get(str(ln.id), "0"))} for ln in q.lines]
                return {"quote": dump_document(q, full=False), "lines": lines, "history": done,
                        "retention_percent": config(db)["retention_percent"]}

        @router.post("/situations/{quote_id}")
        def create_situation(quote_id: int, data: SituationIn):
            with ctx.sessionmaker() as db:
                q = get_quote(db, quote_id)
                if q.status != "accepted":
                    raise ModuleError("Le devis doit être accepté avant de facturer une situation.", "not_accepted")
                done = done_situations(db, q.id)
                previous = done[-1].get("percents", {}) if done else {}
                lines, cumul, base, billed = [], {}, Decimal(0), Decimal(0)
                for ln in q.lines:
                    if ln.kind == "section":
                        lines.append({"kind": "section", "label": ln.label})
                        continue
                    if ln.kind != "item":
                        continue
                    prev = dec(previous.get(str(ln.id)))
                    pct = data.percents.get(str(ln.id), prev)
                    if pct < prev or pct > 100:
                        raise ModuleError(f"« {ln.label} » : l'avancement doit être compris entre {prev} % et 100 %.",
                                          "progress_range", label=ln.label, prev=prev.normalize())
                    cumul[str(ln.id)] = str(pct)
                    base += ln.total_ht
                    billed += ln.total_ht * pct / 100
                    delta = pct - prev
                    if delta == 0:
                        continue
                    lines.append({
                        "kind": "item", "label": TX.get("situation_line", data.lang, label=ln.label, pct=f"{pct.normalize():f}",
                                                        prev=f"{prev.normalize():f}"),
                        "reference": ln.reference, "quantity": delta, "unit": "%",
                        "unit_price": (ln.total_ht / 100).quantize(Decimal("0.0001")), "vat_rate": ln.vat_rate,
                    })
                if not any(x["kind"] == "item" for x in lines):
                    raise ModuleError("Aucun avancement nouveau à facturer.", "nothing_new")
                number = (done[-1]["number"] + 1) if done else 1
                extra: dict[str, Any] = {"kind": "situation", "situation": number, "quote_number": q.number}
                retention = data.retention_percent if data.retention_percent is not None else dec(config(db)["retention_percent"])
                if retention > 0:
                    extra["retention"] = {"percent": format(retention.normalize(), "f")}
                if (q.extra or {}).get("btp_chantier"):
                    extra["btp_chantier"] = q.extra["btp_chantier"]
                doc = svc.create_document(db, ctx.edition, "invoice", {
                    "client_id": q.client_id, "lines": lines,
                    "title": TX.get("situation_title", data.lang, number=number, title=q.title or q.number),
                    "operation_nature": q.operation_nature, "vat_on_debits": q.vat_on_debits,
                    "vat_exemption_text": q.vat_exemption_text, "delivery_address": q.delivery_address, "extra": extra,
                    "notes": TX.get("situation_notes", data.lang, number=number, quote=q.number,
                                    progress=f"{(billed / base * 100 if base else 0):.1f}"),
                })
                doc.source_id = q.id
                db.flush()
                ctx.emit("document.created", db=db, document=doc)
                progress = (billed / base * 100).quantize(Decimal("0.1")) if base else Decimal(0)
                history.add(db, {"quote_id": q.id, "number": number, "invoice_id": doc.id, "percents": cumul,
                                 "progress": str(progress), "date": date.today().isoformat()})
                return {"invoice_id": doc.id, "number": number}

        # ---------------------------------------------------------------- métré
        @router.get("/drafts")
        def drafts():
            with ctx.sessionmaker() as db:
                docs = db.scalars(select(Document).where(Document.status.in_(("draft", "sent")))
                                  .order_by(Document.id.desc()).limit(200))
                return [{"id": d.id, "type": d.type, "number": d.number, "title": d.title, "client_name": d.client.name}
                        for d in docs if svc.is_editable(d)]

        @router.post("/metre")
        def add_metre(data: MetreIn):
            with ctx.sessionmaker() as db:
                doc = db.get(Document, data.document_id)
                if doc is None or not svc.is_editable(doc):
                    raise ModuleError("Ce document ne peut plus être modifié.", "not_editable")
                lines = [{f: getattr(ln, f) for f in svc.LINE_FIELDS} for ln in doc.lines]
                lines.append({"kind": "item", "label": data.label, "description": data.detail, "unit": data.unit,
                              "quantity": data.quantity.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP),
                              "unit_price": data.unit_price, "vat_rate": data.vat_rate})
                svc.set_lines(doc, lines, get_setting(db, ctx.edition, "vat"))
                ctx.emit("document.updated", db=db, document=doc)
                db.commit()
                return {"document_id": doc.id, "lines": len(doc.lines)}

        ctx.add_router(router)
        url = ctx.add_static(Path(__file__).parent / "static")
        ctx.add_menu(TX.label("menu"), f"{url}/", icon="hammer")
        ctx.add_field("client", "btp_autoliquidation", TX.label("field_autoliquidation"), type="boolean")
        ctx.add_field("document", "btp_chantier", TX.label("field_chantier"), show_on_pdf=True)

        # ---------------------------------------------------------------- autoliquidation (sous-traitance)
        def reverse_charge(client) -> bool:
            return bool(client is not None and (client.extra or {}).get("btp_autoliquidation"))

        def apply_reverse_charge(db, document):
            if document.type == "credit_note" or not svc.is_editable(document) or not reverse_charge(document.client):
                return
            for ln in document.lines:
                if ln.kind == "item" and ln.vat_rate != 0:
                    ln.vat_rate = Decimal(0)
            if not document.vat_exemption_text:
                document.vat_exemption_text = config(db)["autoliquidation_text"]
            svc.refresh_totals(document)

        def check_reverse_charge(db, document):
            if reverse_charge(document.client) and any(ln.kind == "item" and ln.vat_rate != 0 for ln in document.lines):
                raise ModuleError("Sous-traitance BTP : la TVA doit être à 0 % avec la mention d'autoliquidation.",
                                  "reverse_charge_vat")

        ctx.on("document.created", apply_reverse_charge)
        ctx.on("document.updated", apply_reverse_charge)
        ctx.on("document.before_issue", check_reverse_charge)

        # ---------------------------------------------------------------- mentions sur les PDF
        def decennale(document, db, settings, lang=None):
            c = config(db, lang)
            wanted = (document.type == "quote" and c["decennale_on_quotes"]) or \
                     (document.type == "invoice" and c["decennale_on_invoices"])
            if not wanted or not c["decennale_insurer"]:
                return None
            parts = [TX.get("decennale_insurer", lang, insurer=c["decennale_insurer"])]
            if c["decennale_policy"]:
                parts.append(TX.get("decennale_policy", lang, policy=c["decennale_policy"]))
            if c["decennale_area"]:
                parts.append(TX.get("decennale_area_label", lang, area=c["decennale_area"]))
            return ", ".join(parts) + "."

        def reduced_vat(document, db, settings, lang=None):
            c = config(db, lang)
            if not c["reduced_vat_mention"] or document.type not in ("quote", "invoice") or reverse_charge(document.client):
                return None
            rates = {ln.vat_rate.normalize() for ln in document.lines if ln.kind == "item"}
            if rates & {Decimal("10"), Decimal("5.5")}:
                return c["reduced_vat_text"]
            return None

        ctx.add_pdf_mention(decennale)
        ctx.add_pdf_mention(reduced_vat)
