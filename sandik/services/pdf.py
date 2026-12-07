# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""PDF des devis, factures et avoirs (A4), produit par le serveur.

Même mise en page que l'aperçu d'impression de l'interface. Les polices (Inter, Montserrat) sont
intégrées au fichier, condition du format PDF/A exigé par Factur-X (voir services/facturx.py).

Arabe et ouïghour : police DejaVu Sans (lettres arabes et latines), lettres liées (arabic-reshaper),
ordre d'affichage de droite à gauche (python-bidi) et mise en page en miroir.
"""

from __future__ import annotations

import html
import io
import json
import re
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

try:  # écritures de droite à gauche (algorithme bidi en pur Python : il inverse aussi les parenthèses)
    import arabic_reshaper
    from bidi.algorithm import get_display as _bidi_display
except Exception:  # pragma: no cover - installation incomplète : le PDF reste lisible en ordre logique
    arabic_reshaper = None
    _bidi_display = None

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
                       ("Inter-Bold", "Inter-Bold.ttf"), ("Montserrat-Bold", "Montserrat-Bold.ttf"),
                       ("DejaVu", "DejaVuSans.ttf"), ("DejaVu-Bold", "DejaVuSans-Bold.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(FONTS / file)))
    pdfmetrics.registerFontFamily("Inter", normal="Inter", bold="Inter-Bold", italic="Inter", boldItalic="Inter-Bold")
    pdfmetrics.registerFontFamily("DejaVu", normal="DejaVu", bold="DejaVu-Bold", italic="DejaVu",
                                  boldItalic="DejaVu-Bold")


RTL_LANGS = {"ar", "ug"}
# Polices par rôle : texte, demi-gras, gras, titres.
FONTSETS = {
    "ltr": {"regular": "Inter", "semibold": "Inter-SemiBold", "bold": "Inter-Bold", "title": "Montserrat-Bold"},
    "rtl": {"regular": "DejaVu", "semibold": "DejaVu-Bold", "bold": "DejaVu-Bold", "title": "DejaVu-Bold"},
}


# ---------------------------------------------------------------- droite à gauche
def base_direction(text: str) -> str:
    """Sens d'un paragraphe : celui de sa première lettre (« R » pour l'arabe, « L » sinon)."""
    for ch in text:
        kind = unicodedata.bidirectional(ch)
        if kind in ("R", "AL"):
            return "R"
        if kind == "L":
            return "L"
    return "L"


def visual(text: str, base_dir: str | None = None) -> str:
    """Texte logique → texte à dessiner (lettres arabes liées, ordre de droite à gauche)."""
    if not text or arabic_reshaper is None or _bidi_display is None:
        return text
    return _bidi_display(arabic_reshaper.reshape(text), base_dir=base_dir or base_direction(text))


_TAG = re.compile(r"<[^>]+>")
_MIRROR_ALIGN = {TA_LEFT: TA_RIGHT, TA_RIGHT: TA_LEFT}


class RtlParagraph(Paragraph):
    """Paragraphe de droite à gauche.

    Le texte est coupé en lignes dans l'ordre logique (la largeur n'est connue qu'à la mise en page),
    puis chaque ligne est mise en forme pour l'affichage. L'alignement est inversé (miroir).
    Le balisage en ligne est simplifié : un paragraphe contenant du gras est entièrement en gras.
    """

    def __init__(self, markup: str, style: ParagraphStyle, bold_font: str = "DejaVu-Bold"):
        plain = _TAG.sub("", markup.replace("<br/>", "\n"))
        self._logical = html.unescape(plain)
        font = bold_font if "<b>" in markup else style.fontName
        self._rtl_style = ParagraphStyle(f"{style.name}-rtl", parent=style, fontName=font,
                                         alignment=_MIRROR_ALIGN.get(style.alignment, style.alignment))
        self._dir = base_direction(self._logical)
        super().__init__(escape(visual(self._logical, self._dir)).replace("\n", "<br/>"), self._rtl_style)

    def _lines(self, width: float) -> list[str]:
        st, d = self._rtl_style, self._dir
        out: list[str] = []
        for hard in self._logical.split("\n"):
            current = ""
            for word in hard.split(" "):
                candidate = f"{current} {word}" if current else word
                if current and pdfmetrics.stringWidth(visual(candidate, d), st.fontName, st.fontSize) > width:
                    out.append(current)
                    current = word
                else:
                    current = candidate
            out.append(current)
        return [visual(line, d) for line in out]

    def wrap(self, availWidth, availHeight):  # noqa: N803 (API reportlab)
        lines = self._lines(max(availWidth - 1, 10))
        Paragraph.__init__(self, "<br/>".join(escape(x) for x in lines), self._rtl_style)
        return super().wrap(availWidth, availHeight)


def _mirror_cmds(cmds: list[tuple], ncols: int) -> list[tuple]:
    """Commandes de style d'un tableau, colonnes inversées (gauche ↔ droite)."""
    swap = {"LEFTPADDING": "RIGHTPADDING", "RIGHTPADDING": "LEFTPADDING", "LINEBEFORE": "LINEAFTER",
            "LINEAFTER": "LINEBEFORE"}
    out = []
    for cmd in cmds:
        name, (c0, r0), (c1, r1), *rest = cmd
        c0, c1 = (c0 if c0 >= 0 else ncols + c0), (c1 if c1 >= 0 else ncols + c1)
        if name == "ALIGN" and rest:
            rest = [{"LEFT": "RIGHT", "RIGHT": "LEFT"}.get(rest[0], rest[0]), *rest[1:]]
        out.append((swap.get(name, name), (ncols - 1 - c1, r0), (ncols - 1 - c0, r1), *rest))
    return out


def make_table(data: list[list[Any]], col_widths: list[Any], cmds: list[tuple] | None = None, *,
               rtl: bool = False, **kw: Any) -> Table:
    """Tableau ; en droite à gauche, colonnes et styles en miroir (cellules fusionnées comprises)."""
    cmds = list(cmds or [])
    if rtl and col_widths:
        n = len(col_widths)
        data = [list(reversed(row)) for row in data]
        col_widths = list(reversed(col_widths))
        cmds = _mirror_cmds(cmds, n)
        for name, (c0, r0), (c1, _r1), *_ in cmds:
            if name == "SPAN" and c0 != c1:
                # le contenu d'une cellule fusionnée est celui de sa première case
                data[r0][c0], data[r0][c1] = data[r0][c1], data[r0][c0]
    table = Table(data, colWidths=col_widths, **kw)
    if cmds:
        table.setStyle(TableStyle(cmds))
    return table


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

    def unit(self, code: Any) -> str:
        """Unité dans la langue du document (« forfait » → « lump sum »…) ; une unité libre reste telle quelle."""
        code = str(code or "")
        for d in self._chain:
            units = d.get("units") or {}
            if code in units:
                return units[code]
        return code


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


# ---------------------------------------------------------------- pied de page « Page x / y » + filigrane
def _canvas_factory(legal: str, page_label: str, watermark: str | None, rtl: bool = False):
    fs = FONTSETS["rtl" if rtl else "ltr"]
    shown = visual if rtl else (lambda s: s)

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
                self.setFont(fs["bold"], 80)
                self.setFillColor(colors.Color(0.78, 0.16, 0.16, alpha=0.08))
                self.translate(width / 2, A4[1] / 2)
                self.rotate(30)
                self.drawCentredString(0, -20, shown(watermark))
                self.rotate(-30)
                self.translate(-width / 2, -A4[1] / 2)
            self.setStrokeColor(LINE)
            self.setLineWidth(0.5)
            self.line(15 * mm, 14 * mm, width - 15 * mm, 14 * mm)
            self.setFont(fs["regular"], 7)
            self.setFillColor(MUTED)
            self.drawCentredString(width / 2, 10 * mm, shown(legal[:190]))
            page = shown(f"{page_label} {self._pageNumber} / {total}")
            if rtl:
                self.drawString(15 * mm, 6 * mm, page)
            else:
                self.drawRightString(width - 15 * mm, 6 * mm, page)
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
    rtl = lang in RTL_LANGS
    fs = FONTSETS["rtl" if rtl else "ltr"]

    def P(markup: str, style: ParagraphStyle) -> Paragraph:  # noqa: N802
        return RtlParagraph(markup, style, fs["bold"]) if rtl else Paragraph(markup, style)

    def p(text: Any, style: ParagraphStyle) -> Paragraph:
        """Texte saisi par l'utilisateur (échappé, retours à la ligne conservés)."""
        return P(escape(str(text or "")).replace("\n", "<br/>"), style)

    def T(data: list[list[Any]], col_widths: list[Any], cmds: list[tuple] | None = None, **kw: Any) -> Table:  # noqa: N802
        return make_table(data, col_widths, cmds, rtl=rtl, **kw)

    base = ParagraphStyle("base", fontName=fs["regular"], fontSize=9.5, leading=13, textColor=INK)
    small = ParagraphStyle("small", parent=base, fontSize=8.5, leading=11.5, textColor=MUTED)
    tiny = ParagraphStyle("tiny", parent=base, fontSize=7.5, leading=10, textColor=MUTED)
    bold = ParagraphStyle("bold", parent=base, fontName=fs["semibold"])
    label = ParagraphStyle("label", parent=base, fontName=fs["semibold"], fontSize=7.5, leading=10, textColor=MUTED)
    right = ParagraphStyle("right", parent=base, alignment=TA_RIGHT)
    big_title = ParagraphStyle("title", parent=base, fontName=fs["title"], fontSize=22, leading=26,
                               textColor=acc, alignment=TA_RIGHT)
    head = ParagraphStyle("head", parent=base, fontName=fs["semibold"], fontSize=8, leading=10,
                          textColor=colors.white)
    head_r = ParagraphStyle("head_r", parent=head, alignment=TA_RIGHT)
    num = ParagraphStyle("num", parent=base, alignment=TA_RIGHT)
    section = ParagraphStyle("section", parent=base, fontName=fs["bold"], textColor=acc)

    story: list[Any] = []
    width = A4[0] - 30 * mm

    # --- en-tête : émetteur (gauche) / titre, numéro, dates (droite)
    left: list[Any] = []
    if logo and logo.is_file() and settings.get("appearance", {}).get("show_logo_on_documents", True):
        try:
            img = Image(str(logo))
            ratio = min(52 * mm / img.imageWidth, 22 * mm / img.imageHeight)
            img.drawWidth, img.drawHeight = img.imageWidth * ratio, img.imageHeight * ratio
            img.hAlign = "RIGHT" if rtl else "LEFT"
            left += [img, Spacer(1, 3 * mm)]
        except Exception:  # image illisible : le document reste utilisable
            pass
    left.append(P(escape(issuer.get("name") or ""), ParagraphStyle("n", parent=bold, fontSize=12, leading=15)))
    for line in (issuer.get("address_line1"), issuer.get("address_line2"),
                 " ".join(x for x in (issuer.get("postal_code"), issuer.get("city")) if x),
                 issuer.get("phone"), issuer.get("email")):
        if line:
            left.append(p(line, base))

    kind = (doc.get("extra") or {}).get("kind")
    title_key = "deposit" if dtype == "invoice" and kind == "deposit" else dtype
    meta = [[P(t(f"print.title.{title_key}"), big_title)],
            [P(f"<b>{escape(t('print.number'))} {escape(doc.get('number') or '')}</b>"
                       if doc.get("number") else escape(t("print.draft")), right)]]
    dates = []
    if doc.get("issue_date"):
        dates.append((t("print.date"), f.date(doc["issue_date"])))
    if dtype == "quote" and doc.get("valid_until"):
        dates.append((t("print.valid_until"), f.date(doc["valid_until"])))
    if dtype == "invoice" and doc.get("due_date"):
        dates.append((t("print.due_date"), f.date(doc["due_date"])))
    for k, v in dates:
        meta.append([P(f'<font color="#66737d">{escape(k)}</font>  <b>{escape(v)}</b>', right)])
    meta_table = T(meta, [85 * mm], [("ALIGN", (0, 0), (-1, -1), "RIGHT"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                     ("RIGHTPADDING", (0, 0), (-1, -1), 0)])
    head_table = T([[left, meta_table]], [width - 85 * mm, 85 * mm],
                   [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0)])
    story += [head_table, Spacer(1, 8 * mm)]

    # --- client (et adresse d'intervention)
    def box(title: str, rows: list[Any]) -> Table:
        return T([[""] + [[P(escape(title.upper()), label)] + rows]], [1.3 * mm, 78 * mm],
                 [("BACKGROUND", (0, 0), (0, 0), acc), ("BACKGROUND", (1, 0), (1, 0), SOFT),
                  ("LEFTPADDING", (1, 0), (1, 0), 4 * mm), ("TOPPADDING", (1, 0), (1, 0), 3 * mm),
                  ("BOTTOMPADDING", (1, 0), (1, 0), 3 * mm), ("VALIGN", (0, 0), (-1, -1), "TOP")])

    crow = [P(escape(client.get("name") or ""), bold)]
    if client.get("contact_name"):
        crow.append(p(client["contact_name"], base))
    for line in (client.get("address_line1"), client.get("address_line2")):
        if line:
            crow.append(p(line, base))
    city = " ".join(x for x in (client.get("postal_code"), client.get("city")) if x)
    if client.get("country") and client.get("country") != "FR":
        city += f" — {client['country']}"
    if city:
        crow.append(p(city, base))
    if client.get("siren"):
        crow.append(p(f"SIREN {client['siren']}", small))
    if client.get("vat_number"):
        crow.append(p(f"{t('print.vat_number')} {client['vat_number']}", small))
    boxes = [box(t("print.client"), crow)]
    if doc.get("delivery_address"):
        boxes.insert(0, box(t("print.delivery_address"), [p(doc["delivery_address"], base)]))
    pcmds = [("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0),
             ("VALIGN", (0, 0), (-1, -1), "TOP")]
    if len(boxes) == 1:
        parties = T([["", boxes[0]]], [width - 80 * mm, 80 * mm], pcmds)
    else:
        parties = T([boxes], [width / 2, width / 2], pcmds)
    story += [parties, Spacer(1, 6 * mm)]

    if doc.get("title"):
        story.append(P(escape(doc["title"]), ParagraphStyle("subj", parent=bold, fontName=fs["title"],
                                                                     fontSize=12, leading=16)))
    if doc.get("intro"):
        story += [Spacer(1, 1.5 * mm), p(doc["intro"], base)]
    story.append(Spacer(1, 4 * mm))

    # --- lignes
    lines = doc.get("lines") or []
    has_disc = any(ln["kind"] == "item" and _dec(ln.get("discount_percent")) > 0 for ln in lines)
    cols = [t("print.description"), t("print.qty"), t("print.unit"), t("print.unit_price")]
    widths = [None, 16 * mm, 20 * mm, 24 * mm]
    if has_disc:
        cols.append(t("print.discount"))
        widths.append(16 * mm)
    cols += [t("print.vat"), t("print.total_ht")]
    widths += [16 * mm, 26 * mm]
    widths[0] = width - sum(w for w in widths[1:])
    data = [[P(escape(c), head if i in (0, 2) else head_r) for i, c in enumerate(cols)]]
    style: list[tuple] = [
        ("BACKGROUND", (0, 0), (-1, 0), acc), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINE), ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for ln in lines:
        r = len(data)
        if ln["kind"] == "section":
            data.append([P(escape(ln.get("label") or ""), section)] + [""] * (len(cols) - 1))
            style += [("SPAN", (0, r), (-1, r)), ("BACKGROUND", (0, r), (-1, r), SOFT)]
        elif ln["kind"] == "text":
            data.append([p(ln.get("description"), small)] + [""] * (len(cols) - 1))
            style.append(("SPAN", (0, r), (-1, r)))
        else:
            desc = [P(escape(ln.get("label") or ""), bold)]
            if ln.get("description"):
                desc.append(p(ln["description"], small))
            row = [desc, P(f.qty(ln.get("quantity")), num), p(t.unit(ln.get("unit")), base),
                   P(f.money(ln.get("unit_price")), num)]
            if has_disc:
                d = _dec(ln.get("discount_percent"))
                row.append(P(f.percent(d) if d else "", num))
            row += [P(f.percent(ln.get("vat_rate")), num), P(f.money(ln.get("total_ht")), num)]
            data.append(row)
    table = T(data, widths, style, repeatRows=1)
    story += [table, Spacer(1, 5 * mm)]

    # --- mentions (gauche) + totaux (droite)
    mentions = [p(f"{t('print.operation')} : {t('nature.' + (doc.get('operation_nature') or 'services'))}", small)]
    if doc.get("vat_on_debits"):
        mentions.append(p(t("print.vat_debits"), small))
    if doc.get("vat_exemption_text"):
        mentions.append(P(f"<b>{escape(doc['vat_exemption_text'])}</b>", small))
    if issuer.get("insurance"):
        mentions.append(p(f"{t('print.insurance')} : {issuer['insurance']}", small))
    for text in mentions_extra or []:
        mentions.append(p(text, small))
    total_rows = [[P(escape(t("print.total_ht")), base), P(f.money(doc.get("total_ht")), num)]]
    for b in doc.get("vat_breakdown") or []:
        total_rows.append([P(escape(t("print.vat_line", rate=f.percent(b["rate"]), base=f.money(b["base"]))), small),
                           P(f.money(b["vat"]), ParagraphStyle("nr", parent=small, alignment=TA_RIGHT))])
    ttc_label = t("print.total_credit") if dtype == "credit_note" else t("print.total_ttc")
    big = ParagraphStyle("big", parent=base, fontName=fs["bold"], fontSize=12, leading=15, textColor=acc)
    total_rows.append([P(escape(ttc_label), big),
                       P(f.money(doc.get("total_ttc")), ParagraphStyle("bigr", parent=big, alignment=TA_RIGHT))])
    retention = (doc.get("extra") or {}).get("retention") or {}
    ret_pct = _dec(retention.get("percent"))
    if dtype == "invoice" and ret_pct > 0:
        ttc = _dec(doc.get("total_ttc"))
        held = (ttc * ret_pct / Decimal(100)).quantize(Decimal("0.01"))
        label_ret = retention.get("label") or t("print.retention", percent=f.percent(ret_pct))
        total_rows.append([P(escape(label_ret), small),
                           P("− " + f.money(held), ParagraphStyle("nr2", parent=small, alignment=TA_RIGHT))])
        total_rows.append([P(escape(t("print.net_to_pay")), bold),
                           P(f.money(ttc - held), ParagraphStyle("nb", parent=bold, alignment=TA_RIGHT))])
    ttc_row = len(total_rows) - 1 - (2 if dtype == "invoice" and ret_pct > 0 else 0)
    totals = T(total_rows, [46 * mm, 30 * mm],
               [("LINEABOVE", (0, ttc_row), (-1, ttc_row), 1, acc), ("TOPPADDING", (0, 0), (-1, -1), 2.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                ("RIGHTPADDING", (0, 0), (-1, -1), 2)])
    bottom = T([[mentions, totals]], [width - 80 * mm, 80 * mm],
               [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0)])
    story += [KeepTogether([bottom]), Spacer(1, 5 * mm)]

    if doc.get("notes"):
        story += [p(doc["notes"], base), Spacer(1, 3 * mm)]
    if dtype != "quote" and doc.get("terms"):
        story += [p(doc["terms"], small), Spacer(1, 3 * mm)]
    if dtype == "invoice" and issuer.get("iban"):
        bank = " · ".join(x for x in (issuer.get("bank_name"), f"IBAN {issuer['iban']}",
                                      f"BIC {issuer['bic']}" if issuer.get("bic") else "") if x)
        story += [P(f"<b>{escape(t('print.bank'))}</b> — {escape(bank)}", small), Spacer(1, 3 * mm)]
    if dtype == "quote" and signature:
        cell: list[Any] = [P(f"<b>{escape(t('print.signed_accept'))}</b>", small)]
        image = _signature_image(signature.get("image"), rtl)
        if image is not None:
            cell.append(image)
        who = t("print.signed_by", name=signature.get("name") or "")
        if signature.get("quality"):
            who += f" ({signature['quality']})"
        cell += [p(who, small), p(t("print.signed_on", date=_datetime(f, signature.get("signed_at"))), tiny),
                 p(f"{t('print.cert_proof')} : {(signature.get('proof_hash') or '')[:24]}…", tiny)]
        sign = T([[cell]], [80 * mm], [("BOX", (0, 0), (-1, -1), 0.6, acc), ("LEFTPADDING", (0, 0), (-1, -1), 6),
                                       ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)])
        sign.hAlign = "LEFT" if rtl else "RIGHT"
        story += [Spacer(1, 3 * mm), KeepTogether([sign])]
    elif dtype == "quote":
        sign = T([[P(escape(t("print.signature")), small)], [""]], [80 * mm],
                 [("BOX", (0, 1), (0, 1), 0.6, colors.HexColor("#9aa6ae")), ("LEFTPADDING", (0, 0), (-1, -1), 0)],
                 rowHeights=[None, 26 * mm])
        sign.hAlign = "LEFT" if rtl else "RIGHT"
        story += [Spacer(1, 3 * mm), KeepTogether([sign])]
    footer = (settings.get("documents") or {}).get("quote_footer" if dtype == "quote" else "invoice_footer")
    if footer:
        story += [Spacer(1, 4 * mm), p(footer, tiny)]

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
        story += _certificate(doc, signature, t, f, base, small, bold, big_title, acc, P, T, rtl)

    buf = io.BytesIO()
    pdf = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=15 * mm, bottomMargin=20 * mm,
        title=title or f"{t('types.' + dtype)} {doc.get('number') or ''}".strip(),
        author=issuer.get("name") or "", subject=doc.get("title") or "", creator="sandik",
    )
    pdf.build(story, canvasmaker=_canvas_factory(legal, t("print.page"), watermark, rtl))
    return buf.getvalue()


def _signature_image(data: str | None, rtl: bool = False) -> Image | None:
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
        img.hAlign = "RIGHT" if rtl else "LEFT"
        return img
    except Exception:
        return None


def _certificate(doc: dict[str, Any], sig: dict[str, Any], t: "Labels", f: "Fmt", base, small, bold,
                 big_title, acc, P=Paragraph, T=None, rtl: bool = False) -> list[Any]:  # noqa: N803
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
    data = [[P(f"<b>{escape(k)}</b>", small), P(escape(str(v)), small)] for k, v in rows if v]
    table = (T or make_table)(data, [55 * mm, 125 * mm],
                              [("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#d5dde2")),
                               ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)])
    out: list[Any] = [PageBreak(), P(escape(t("print.certificate")), heading), Spacer(1, 3 * mm),
                      P(escape(t("print.cert_intro", number=doc.get("number") or "")), base), Spacer(1, 5 * mm),
                      table, Spacer(1, 5 * mm)]
    image = _signature_image(sig.get("image"), rtl)
    if image is not None:
        out += [P(f"<b>{escape(t('print.signed_accept'))}</b>", small), Spacer(1, 2 * mm), image]
    if sig.get("comment"):
        out += [Spacer(1, 3 * mm), P(escape(sig["comment"]), small)]
    return out
