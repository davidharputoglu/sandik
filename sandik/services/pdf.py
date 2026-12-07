# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""PDF des devis, factures et avoirs (A4), produit par le serveur.

Même mise en page que l'aperçu d'impression de l'interface. Les polices (Inter, Montserrat) sont
intégrées au fichier, condition du format PDF/A exigé par Factur-X (voir services/facturx.py).
"""

from __future__ import annotations

import io
import json
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

FONTS = Path(__file__).resolve().parent.parent / "fonts"
LABELS_FILE = Path(__file__).resolve().parent.parent / "i18n" / "documents.json"
INK = colors.HexColor("#1d262d")
MUTED = colors.HexColor("#5c6870")
LINE = colors.HexColor("#e1e7ea")
SOFT = colors.HexColor("#f2f6f7")


# ---------------------------------------------------------------- polices et libellés
@lru_cache(maxsize=1)
def _register_fonts() -> None:
    for name, file in (("Inter", "Inter-Regular.ttf"), ("Inter-SemiBold", "Inter-SemiBold.ttf"),
                       ("Inter-Bold", "Inter-Bold.ttf"), ("Montserrat-Bold", "Montserrat-Bold.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    pdfmetrics.registerFontFamily("Inter", normal="Inter", bold="Inter-Bold", italic="Inter", boldItalic="Inter-Bold")


@lru_cache(maxsize=1)
def _all_labels() -> dict[str, Any]:
    return json.loads(LABELS_FILE.read_text(encoding="utf-8"))


class Labels:
    """Libellés d'une langue, avec repli sur l'anglais puis le français."""

    def __init__(self, lang: str):
        data = _all_labels()
        self.lang = lang if lang in data else "fr"
        self._chain = [data.get(self.lang, {}), data.get("en", {}), data.get("fr", {})]

    def __call__(self, path: str, **params: Any) -> str:
        for d in self._chain:
            v: Any = d
            for part in path.split("."):
                v = v.get(part) if isinstance(v, dict) else None
            if isinstance(v, str):
                for k, val in params.items():
                    v = v.replace("{" + k + "}", str(val))
                return v
        return path


# ---------------------------------------------------------------- formats (nombres, montants, dates)
def _dec(value: Any) -> Decimal:
    try:
        return Decimal(str(value if value not in (None, "") else 0))
    except InvalidOperation:
        return Decimal(0)


def _group(digits: str, sep: str) -> str:
    out = []
    while len(digits) > 3:
        out.insert(0, digits[-3:])
        digits = digits[:-3]
    out.insert(0, digits)
    return sep.join(out)


TURKIC = {"tr", "az", "kk", "uz", "tk", "ky", "tt", "ba", "ug", "cv", "crh", "gag", "sah", "kaa"}
DOT_GROUP = {"tr", "az", "uz", "tk", "crh", "gag", "kaa", "es", "it"}   # 1.234,56
POINT_DECIMAL = {"en", "ar", "ug"}                                    # 1,234.56


class Fmt:
    """Nombres, montants, pourcentages et dates à la manière de chaque langue."""

    NBSP = "\u00a0"

    def __init__(self, lang: str):
        self.lang = lang
        if lang in POINT_DECIMAL:
            self.group, self.decimal = ",", "."
        elif lang in DOT_GROUP:
            self.group, self.decimal = ".", ","
        else:
            self.group, self.decimal = self.NBSP, ","

    def number(self, value: Any, places: int | None = 2, trim: bool = False) -> str:
        d = _dec(value)
        if places is not None:
            d = d.quantize(Decimal(1).scaleb(-places))
        sign = "-" if d < 0 else ""
        text = format(abs(d), "f")
        whole, _, frac = text.partition(".")
        if trim:
            frac = frac.rstrip("0")
        out = sign + _group(whole, self.group)
        return out + (self.decimal + frac if frac else "")

    def money(self, value: Any) -> str:
        n = self.number(value, 2)
        return f"€{n}" if self.lang in {"en", "tr"} else f"{n}{self.NBSP}€"

    def qty(self, value: Any) -> str:
        return self.number(_dec(value).normalize() if _dec(value) else 0, 3, trim=True)

    def percent(self, value: Any) -> str:
        n = self.number(_dec(value), 2, trim=True)
        if self.lang == "tr":
            return f"%{n}"
        return f"{n}%" if self.lang == "en" else f"{n}{self.NBSP}%"

    def date(self, value: Any) -> str:
        if not value:
            return ""
        d = value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
        return d.strftime("%d.%m.%Y" if self.lang in TURKIC - {"ug"} else "%d/%m/%Y")


def _p(text: Any, style: ParagraphStyle) -> Paragraph:
    """Paragraphe à partir d'un texte saisi par l'utilisateur (échappé, retours à la ligne conservés)."""
    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)


# ---------------------------------------------------------------- pied de page « Page x / y » + filigrane
def _canvas_factory(legal: str, page_label: str, watermark: str | None):
    class NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._pages: list[dict] = []

        def showPage(self):  # noqa: N802 (API reportlab)
            self._pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._pages)
            for state in self._pages:
                self.__dict__.update(state)
                self._decorate(total)
                super().showPage()
            super().save()

        def _decorate(self, total: int) -> None:
            width, _ = A4
            self.saveState()
            if watermark:
                self.setFont("Inter-Bold", 80)
                self.setFillColor(colors.Color(0.78, 0.16, 0.16, alpha=0.08))
                self.translate(width / 2, A4[1] / 2)
                self.rotate(30)
                self.drawCentredString(0, -20, watermark)
                self.rotate(-30)
                self.translate(-width / 2, -A4[1] / 2)
            self.setStrokeColor(LINE)
            self.setLineWidth(0.5)
            self.line(15 * mm, 14 * mm, width - 15 * mm, 14 * mm)
            self.setFont("Inter", 7)
            self.setFillColor(MUTED)
            self.drawCentredString(width / 2, 10 * mm, legal[:190])
            self.drawRightString(width - 15 * mm, 6 * mm, f"{page_label} {self._pageNumber} / {total}")
            self.restoreState()

    return NumberedCanvas


# ---------------------------------------------------------------- document
def _datetime(f: "Fmt", value: Any) -> str:
    """Date et heure (UTC) d'un horodatage ISO."""
    if not value:
        return ""
    text = str(value)
    return f"{f.date(text[:10])} {text[11:19]} UTC" if len(text) >= 19 else f.date(text[:10])


def render_pdf(doc: dict[str, Any], company: dict[str, Any], settings: dict[str, Any], *, lang: str = "fr",
               accent: str = "#0b8079", logo: Path | None = None, title: str | None = None,
               mentions_extra: list[str] | None = None, signature: dict[str, Any] | None = None) -> bytes:
    """Construit le PDF d'un document (dictionnaire produit par schemas.dump_document).

    ``mentions_extra`` : mentions ajoutées par les modules ; ``signature`` : preuve de signature en ligne d'un devis.
    """
    _register_fonts()
    t, f = Labels(lang), Fmt(lang)
    acc = colors.HexColor(accent)
    issuer = doc.get("issuer") or company
    client = doc.get("client") or {}
    dtype = doc["type"]

    base = ParagraphStyle("base", fontName="Inter", fontSize=9.5, leading=13, textColor=INK)
    small = ParagraphStyle("small", parent=base, fontSize=8.5, leading=11.5, textColor=MUTED)
    tiny = ParagraphStyle("tiny", parent=base, fontSize=7.5, leading=10, textColor=MUTED)
    bold = ParagraphStyle("bold", parent=base, fontName="Inter-SemiBold")
    label = ParagraphStyle("label", parent=base, fontName="Inter-SemiBold", fontSize=7.5, leading=10, textColor=MUTED)
    right = ParagraphStyle("right", parent=base, alignment=TA_RIGHT)
    big_title = ParagraphStyle("title", parent=base, fontName="Montserrat-Bold", fontSize=22, leading=26,
                               textColor=acc, alignment=TA_RIGHT)
    head = ParagraphStyle("head", parent=base, fontName="Inter-SemiBold", fontSize=8, leading=10,
                          textColor=colors.white)
    head_r = ParagraphStyle("head_r", parent=head, alignment=TA_RIGHT)
    num = ParagraphStyle("num", parent=base, alignment=TA_RIGHT)
    section = ParagraphStyle("section", parent=base, fontName="Inter-Bold", textColor=acc)

    story: list[Any] = []
    width = A4[0] - 30 * mm

    # --- en-tête : émetteur (gauche) / titre, numéro, dates (droite)
    left: list[Any] = []
    if logo and logo.is_file() and settings.get("appearance", {}).get("show_logo_on_documents", True):
        try:
            img = Image(str(logo))
            ratio = min(52 * mm / img.imageWidth, 22 * mm / img.imageHeight)
            img.drawWidth, img.drawHeight = img.imageWidth * ratio, img.imageHeight * ratio
            img.hAlign = "LEFT"
            left += [img, Spacer(1, 3 * mm)]
        except Exception:  # image illisible : le document reste utilisable
            pass
    left.append(Paragraph(escape(issuer.get("name") or ""), ParagraphStyle("n", parent=bold, fontSize=12, leading=15)))
    for line in (issuer.get("address_line1"), issuer.get("address_line2"),
                 " ".join(x for x in (issuer.get("postal_code"), issuer.get("city")) if x),
                 issuer.get("phone"), issuer.get("email")):
        if line:
            left.append(_p(line, base))

    kind = (doc.get("extra") or {}).get("kind")
    title_key = "deposit" if dtype == "invoice" and kind == "deposit" else dtype
    meta = [[Paragraph(t(f"print.title.{title_key}"), big_title)],
            [Paragraph(f"<b>{escape(t('print.number'))} {escape(doc.get('number') or '')}</b>"
                       if doc.get("number") else escape(t("print.draft")), right)]]
    dates = []
    if doc.get("issue_date"):
        dates.append((t("print.date"), f.date(doc["issue_date"])))
    if dtype == "quote" and doc.get("valid_until"):
        dates.append((t("print.valid_until"), f.date(doc["valid_until"])))
    if dtype == "invoice" and doc.get("due_date"):
        dates.append((t("print.due_date"), f.date(doc["due_date"])))
    for k, v in dates:
        meta.append([Paragraph(f'<font color="#66737d">{escape(k)}</font>  <b>{escape(v)}</b>', right)])
    head_table = Table([[left, Table(meta, colWidths=[85 * mm], style=[("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                                                                       ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                                                       ("RIGHTPADDING", (0, 0), (-1, -1), 0)])]],
                       colWidths=[width - 85 * mm, 85 * mm])
    head_table.setStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                         ("RIGHTPADDING", (0, 0), (-1, -1), 0)])
    story += [head_table, Spacer(1, 8 * mm)]

    # --- client (et adresse d'intervention)
    def box(title: str, rows: list[Any]) -> Table:
        tb = Table([[""] + [[Paragraph(escape(title.upper()), label)] + rows]], colWidths=[1.3 * mm, 78 * mm])
        tb.setStyle([("BACKGROUND", (0, 0), (0, 0), acc), ("BACKGROUND", (1, 0), (1, 0), SOFT),
                     ("LEFTPADDING", (1, 0), (1, 0), 4 * mm), ("TOPPADDING", (1, 0), (1, 0), 3 * mm),
                     ("BOTTOMPADDING", (1, 0), (1, 0), 3 * mm), ("VALIGN", (0, 0), (-1, -1), "TOP")])
        return tb

    crow = [Paragraph(escape(client.get("name") or ""), bold)]
    if client.get("contact_name"):
        crow.append(_p(client["contact_name"], base))
    for line in (client.get("address_line1"), client.get("address_line2")):
        if line:
            crow.append(_p(line, base))
    city = " ".join(x for x in (client.get("postal_code"), client.get("city")) if x)
    if client.get("country") and client.get("country") != "FR":
        city += f" — {client['country']}"
    if city:
        crow.append(_p(city, base))
    if client.get("siren"):
        crow.append(_p(f"SIREN {client['siren']}", small))
    if client.get("vat_number"):
        crow.append(_p(f"{t('print.vat_number')} {client['vat_number']}", small))
    boxes = [box(t("print.client"), crow)]
    if doc.get("delivery_address"):
        boxes.insert(0, box(t("print.delivery_address"), [_p(doc["delivery_address"], base)]))
    if len(boxes) == 1:
        parties = Table([["", boxes[0]]], colWidths=[width - 80 * mm, 80 * mm])
    else:
        parties = Table([boxes], colWidths=[width / 2, width / 2])
    parties.setStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                      ("VALIGN", (0, 0), (-1, -1), "TOP")])
    story += [parties, Spacer(1, 6 * mm)]

    if doc.get("title"):
        story.append(Paragraph(escape(doc["title"]), ParagraphStyle("subj", parent=bold, fontName="Montserrat-Bold",
                                                                     fontSize=12, leading=16)))
    if doc.get("intro"):
        story += [Spacer(1, 1.5 * mm), _p(doc["intro"], base)]
    story.append(Spacer(1, 4 * mm))

    # --- lignes
    lines = doc.get("lines") or []
    has_disc = any(ln["kind"] == "item" and _dec(ln.get("discount_percent")) > 0 for ln in lines)
    cols = [t("print.description"), t("print.qty"), t("print.unit"), t("print.unit_price")]
    widths = [None, 16 * mm, 16 * mm, 24 * mm]
    if has_disc:
        cols.append(t("print.discount"))
        widths.append(16 * mm)
    cols += [t("print.vat"), t("print.total_ht")]
    widths += [16 * mm, 26 * mm]
    widths[0] = width - sum(w for w in widths[1:])
    data = [[Paragraph(escape(c), head if i in (0, 2) else head_r) for i, c in enumerate(cols)]]
    style: list[tuple] = [
        ("BACKGROUND", (0, 0), (-1, 0), acc), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE), ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for ln in lines:
        r = len(data)
        if ln["kind"] == "section":
            data.append([Paragraph(escape(ln.get("label") or ""), section)] + [""] * (len(cols) - 1))
            style += [("SPAN", (0, r), (-1, r)), ("BACKGROUND", (0, r), (-1, r), SOFT)]
        elif ln["kind"] == "text":
            data.append([_p(ln.get("description"), small)] + [""] * (len(cols) - 1))
            style.append(("SPAN", (0, r), (-1, r)))
        else:
            desc = [Paragraph(escape(ln.get("label") or ""), bold)]
            if ln.get("description"):
                desc.append(_p(ln["description"], small))
            row = [desc, Paragraph(f.qty(ln.get("quantity")), num), _p(ln.get("unit"), base),
                   Paragraph(f.money(ln.get("unit_price")), num)]
            if has_disc:
                d = _dec(ln.get("discount_percent"))
                row.append(Paragraph(f.percent(d) if d else "", num))
            row += [Paragraph(f.percent(ln.get("vat_rate")), num), Paragraph(f.money(ln.get("total_ht")), num)]
            data.append(row)
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(TableStyle(style))
    story += [table, Spacer(1, 5 * mm)]

    # --- mentions (gauche) + totaux (droite)
    mentions = [_p(f"{t('print.operation')} : {t('nature.' + (doc.get('operation_nature') or 'services'))}", small)]
    if doc.get("vat_on_debits"):
        mentions.append(_p(t("print.vat_debits"), small))
    if doc.get("vat_exemption_text"):
        mentions.append(Paragraph(f"<b>{escape(doc['vat_exemption_text'])}</b>", small))
    if issuer.get("insurance"):
        mentions.append(_p(f"{t('print.insurance')} : {issuer['insurance']}", small))
    for text in mentions_extra or []:
        mentions.append(_p(text, small))
    total_rows = [[Paragraph(escape(t("print.total_ht")), base), Paragraph(f.money(doc.get("total_ht")), num)]]
    for b in doc.get("vat_breakdown") or []:
        total_rows.append([Paragraph(escape(t("print.vat_line", rate=f.percent(b["rate"]), base=f.money(b["base"]))), small),
                           Paragraph(f.money(b["vat"]), ParagraphStyle("nr", parent=small, alignment=TA_RIGHT))])
    ttc_label = t("print.total_credit") if dtype == "credit_note" else t("print.total_ttc")
    big = ParagraphStyle("big", parent=base, fontName="Inter-Bold", fontSize=12, leading=15, textColor=acc)
    total_rows.append([Paragraph(escape(ttc_label), big),
                       Paragraph(f.money(doc.get("total_ttc")), ParagraphStyle("bigr", parent=big, alignment=TA_RIGHT))])
    retention = (doc.get("extra") or {}).get("retention") or {}
    ret_pct = _dec(retention.get("percent"))
    if dtype == "invoice" and ret_pct > 0:
        ttc = _dec(doc.get("total_ttc"))
        held = (ttc * ret_pct / Decimal(100)).quantize(Decimal("0.01"))
        label_ret = retention.get("label") or t("print.retention", percent=f.percent(ret_pct))
        total_rows.append([Paragraph(escape(label_ret), small),
                           Paragraph("− " + f.money(held), ParagraphStyle("nr2", parent=small, alignment=TA_RIGHT))])
        total_rows.append([Paragraph(escape(t("print.net_to_pay")), bold),
                           Paragraph(f.money(ttc - held), ParagraphStyle("nb", parent=bold, alignment=TA_RIGHT))])
    totals = Table(total_rows, colWidths=[46 * mm, 30 * mm])
    ttc_row = len(total_rows) - 1 - (2 if dtype == "invoice" and ret_pct > 0 else 0)
    totals.setStyle([("LINEABOVE", (0, ttc_row), (-1, ttc_row), 1, acc), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                     ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                     ("RIGHTPADDING", (0, 0), (-1, -1), 2)])
    bottom = Table([[mentions, totals]], colWidths=[width - 80 * mm, 80 * mm])
    bottom.setStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                     ("RIGHTPADDING", (0, 0), (-1, -1), 0)])
    story += [KeepTogether([bottom]), Spacer(1, 5 * mm)]

    if doc.get("notes"):
        story += [_p(doc["notes"], base), Spacer(1, 3 * mm)]
    if dtype != "quote" and doc.get("terms"):
        story += [_p(doc["terms"], small), Spacer(1, 3 * mm)]
    if dtype == "invoice" and issuer.get("iban"):
        bank = " · ".join(x for x in (issuer.get("bank_name"), f"IBAN {issuer['iban']}",
                                      f"BIC {issuer['bic']}" if issuer.get("bic") else "") if x)
        story += [Paragraph(f"<b>{escape(t('print.bank'))}</b> — {escape(bank)}", small), Spacer(1, 3 * mm)]
    if dtype == "quote" and signature:
        cell: list[Any] = [Paragraph(f"<b>{escape(t('print.signed_accept'))}</b>", small)]
        image = _signature_image(signature.get("image"))
        if image is not None:
            cell.append(image)
        who = t("print.signed_by", name=signature.get("name") or "")
        if signature.get("quality"):
            who += f" ({signature['quality']})"
        cell += [_p(who, small), _p(t("print.signed_on", date=_datetime(f, signature.get("signed_at"))), tiny),
                 _p(f"{t('print.cert_proof')} : {(signature.get('proof_hash') or '')[:24]}…", tiny)]
        sign = Table([[cell]], colWidths=[80 * mm])
        sign.setStyle([("BOX", (0, 0), (-1, -1), 0.6, acc), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                       ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)])
        sign.hAlign = "RIGHT"
        story += [Spacer(1, 3 * mm), KeepTogether([sign])]
    elif dtype == "quote":
        sign = Table([[Paragraph(escape(t("print.signature")), small)], [""]], colWidths=[80 * mm],
                     rowHeights=[None, 26 * mm])
        sign.setStyle([("BOX", (0, 1), (0, 1), 0.6, colors.HexColor("#9aa6ae")), ("LEFTPADDING", (0, 0), (-1, -1), 0)])
        sign.hAlign = "RIGHT"
        story += [Spacer(1, 3 * mm), KeepTogether([sign])]
    footer = (settings.get("documents") or {}).get("quote_footer" if dtype == "quote" else "invoice_footer")
    if footer:
        story += [Spacer(1, 4 * mm), _p(footer, tiny)]

    legal = " · ".join(x for x in (
        f"{issuer.get('name')} — {issuer.get('legal_form')}" if issuer.get("name") and issuer.get("legal_form")
        else issuer.get("name"),
        t("print.capital", capital=issuer["capital"]) if issuer.get("capital") else "",
        f"SIREN {issuer['siren']}" if issuer.get("siren") else "", f"SIRET {issuer['siret']}" if issuer.get("siret") else "",
        f"RCS {issuer['rcs']}" if issuer.get("rcs") else "", f"APE {issuer['ape']}" if issuer.get("ape") else "",
        f"{t('print.vat_number')} {issuer['vat_number']}" if issuer.get("vat_number") else "",
    ) if x)
    watermark = t("print.draft") if doc.get("status") == "draft" and dtype != "quote" else None

    if dtype == "quote" and signature:
        story += _certificate(doc, signature, t, f, base, small, bold, big_title, acc)

    buf = io.BytesIO()
    pdf = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=20 * mm,
        title=title or f"{t('types.' + dtype)} {doc.get('number') or ''}".strip(),
        author=issuer.get("name") or "", subject=doc.get("title") or "", creator="sandik",
    )
    pdf.build(story, canvasmaker=_canvas_factory(legal, t("print.page"), watermark))
    return buf.getvalue()


def _signature_image(data: str | None) -> Image | None:
    """Signature dessinée (PNG en base64), à la bonne taille."""
    if not data:
        return None
    import base64

    try:
        raw = base64.b64decode(data.split(",", 1)[-1], validate=False)
        from reportlab.lib.utils import ImageReader

        reader = ImageReader(io.BytesIO(raw))
        w, h = reader.getSize()
        if not w or not h:
            return None
        scale = min(60 * mm / w, 24 * mm / h)
        img = Image(io.BytesIO(raw), width=w * scale, height=h * scale)
        img.hAlign = "LEFT"
        return img
    except Exception:
        return None


def _certificate(doc: dict[str, Any], sig: dict[str, Any], t: "Labels", f: "Fmt", base, small, bold,
                 big_title, acc) -> list[Any]:
    """Dernière page : certificat de signature électronique (éléments de preuve)."""
    heading = ParagraphStyle("cert", parent=big_title, fontSize=15, leading=19)
    rows = [
        (t("print.cert_document"), f"{t('types.quote')} {doc.get('number') or ''}"),
        (t("print.cert_document_hash"), sig.get("document_hash") or ""),
        (t("print.cert_sent"), " ".join(x for x in (_datetime(f, sig.get("requested_at")),
                                                    f"— {sig['sent_to']}" if sig.get("sent_to") else "") if x)),
        (t("print.cert_opened"), _datetime(f, sig.get("opened_at"))),
        (t("print.cert_signed"), _datetime(f, sig.get("signed_at"))),
        (t("print.cert_signer"), " — ".join(x for x in (sig.get("name"), sig.get("quality")) if x)),
        (t("print.cert_email"), sig.get("email") or ""),
        (t("print.cert_ip"), sig.get("ip") or ""),
        (t("print.cert_agent"), sig.get("user_agent") or ""),
        (t("print.cert_proof"), sig.get("proof_hash") or ""),
    ]
    data = [[Paragraph(f"<b>{escape(k)}</b>", small), Paragraph(escape(str(v)), small)] for k, v in rows if v]
    table = Table(data, colWidths=[55 * mm, 125 * mm])
    table.setStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#d5dde2")),
                    ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)])
    out: list[Any] = [PageBreak(), Paragraph(escape(t("print.certificate")), heading), Spacer(1, 3 * mm),
                      Paragraph(escape(t("print.cert_intro", number=doc.get("number") or "")), base), Spacer(1, 5 * mm),
                      table, Spacer(1, 5 * mm)]
    image = _signature_image(sig.get("image"))
    if image is not None:
        out += [Paragraph(f"<b>{escape(t('print.signed_accept'))}</b>", small), Spacer(1, 2 * mm), image]
    if sig.get("comment"):
        out += [Spacer(1, 3 * mm), Paragraph(escape(sig["comment"]), small)]
    return out
