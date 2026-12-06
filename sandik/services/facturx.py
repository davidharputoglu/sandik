# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Factur-X : facture électronique = PDF/A-3 + données XML (CII, profil EN 16931).

Le XML suit la norme européenne EN 16931 (syntaxe UN/CEFACT CII D16B) avec les éléments demandés par la
réforme française : SIREN de l'émetteur et du client (schéma 0002), cadre de facturation (B1/S1/M1),
option pour la TVA sur les débits, mentions de pénalités et d'escompte.

Contrôle intégré : validation XSD (bibliothèque factur-x). Les règles métier détaillées (schematron
EN 16931 et règles françaises) sont vérifiées par la plateforme agréée lors du dépôt.
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from lxml import etree

RSM = "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"
RAM = "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"
UDT = "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100"
QDT = "urn:un:unece:uncefact:data:standard:QualifiedDataType:100"
NSMAP = {"rsm": RSM, "ram": RAM, "udt": UDT, "qdt": QDT}
ICC = Path(__file__).resolve().parent.parent / "fonts" / "sRGB.icc"

#: unités de l'application → codes UN/ECE recommandation 20
UNIT_CODES = {
    "u": "C62", "unité": "C62", "pce": "H87", "h": "HUR", "heure": "HUR", "j": "DAY", "jour": "DAY",
    "forfait": "LS", "lot": "LS", "m": "MTR", "ml": "MTR", "m²": "MTK", "m2": "MTK", "m³": "MTQ", "m3": "MTQ",
    "kg": "KGM", "t": "TNE", "l": "LTR", "L": "LTR", "km": "KTM", "mois": "MON",
}
#: nature des opérations → cadre de facturation (BT-23, réforme française)
BUSINESS_PROCESS = {"goods": "B1", "services": "S1", "mixed": "M1"}


def _el(parent, tag: str, text: Any = None, **attrs) -> etree._Element:
    prefix, name = tag.split(":")
    node = etree.SubElement(parent, f"{{{NSMAP[prefix]}}}{name}", **attrs)
    if text is not None:
        node.text = str(text)
    return node


def _date(parent, tag: str, value: Any, qualified: bool = False) -> None:
    d = value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
    holder = _el(parent, tag)
    _el(holder, "qdt:DateTimeString" if qualified else "udt:DateTimeString", d.strftime("%Y%m%d"), format="102")


def _amount(value: Any, places: int = 2) -> str:
    return format(Decimal(str(value or 0)).quantize(Decimal(1).scaleb(-places)), "f")


def _num(value: Any) -> str:
    return format(Decimal(str(value or 0)).normalize(), "f")


def _vat_category(rate: Decimal, exemption: str) -> tuple[str, str | None]:
    """Catégorie de TVA EN 16931 : S (taux normal ou réduit), AE (autoliquidation), E (exonération)."""
    text = (exemption or "").strip()
    if rate > 0:
        return "S", None
    if "autoliquidation" in text.lower() or "reverse" in text.lower():
        return "AE", text or "Autoliquidation"
    return "E", text or "Exonération de TVA"


def _party(parent, tag: str, p: dict[str, Any], *, seller: bool) -> None:
    party = _el(parent, tag)
    _el(party, "ram:Name", p.get("name") or "")
    siren = (p.get("siren") or "").replace(" ", "")
    if siren:
        legal = _el(party, "ram:SpecifiedLegalOrganization")
        _el(legal, "ram:ID", siren, schemeID="0002")
    addr = _el(party, "ram:PostalTradeAddress")
    if p.get("postal_code"):
        _el(addr, "ram:PostcodeCode", p["postal_code"])
    if p.get("address_line1"):
        _el(addr, "ram:LineOne", p["address_line1"])
    if p.get("address_line2"):
        _el(addr, "ram:LineTwo", p["address_line2"])
    if p.get("city"):
        _el(addr, "ram:CityName", p["city"])
    _el(addr, "ram:CountryID", (p.get("country") or "FR").upper())
    if p.get("email"):
        uri = _el(party, "ram:URIUniversalCommunication")
        _el(uri, "ram:URIID", p["email"], schemeID="EM")
    vat = (p.get("vat_number") or "").replace(" ", "")
    if vat:
        reg = _el(party, "ram:SpecifiedTaxRegistration")
        _el(reg, "ram:ID", vat, schemeID="VA")
    elif seller and siren:  # sans n° de TVA (franchise en base) : identifiant fiscal local (BT-32)
        reg = _el(party, "ram:SpecifiedTaxRegistration")
        _el(reg, "ram:ID", siren, schemeID="FC")


def build_xml(doc: dict[str, Any], company: dict[str, Any], settings: dict[str, Any],
              source: dict[str, Any] | None = None) -> bytes:
    """XML CII (Factur-X EN 16931) d'une facture (380), d'une facture d'acompte (386) ou d'un avoir (381) émis."""
    issuer = doc.get("issuer") or company
    client = doc.get("client") or {}
    docs_cfg = settings.get("documents") or {}
    exemption = doc.get("vat_exemption_text") or ""

    root = etree.Element(f"{{{RSM}}}CrossIndustryInvoice", nsmap=NSMAP)
    ctx = _el(root, "rsm:ExchangedDocumentContext")
    bp = _el(ctx, "ram:BusinessProcessSpecifiedDocumentContextParameter")
    _el(bp, "ram:ID", BUSINESS_PROCESS.get(doc.get("operation_nature") or "services", "S1"))
    guide = _el(ctx, "ram:GuidelineSpecifiedDocumentContextParameter")
    _el(guide, "ram:ID", "urn:cen.eu:en16931:2017")

    head = _el(root, "rsm:ExchangedDocument")
    _el(head, "ram:ID", doc.get("number") or "")
    kind = (doc.get("extra") or {}).get("kind")
    type_code = "381" if doc["type"] == "credit_note" else ("386" if kind == "deposit" else "380")
    _el(head, "ram:TypeCode", type_code)
    _date(head, "ram:IssueDateTime", doc.get("issue_date") or date.today())
    notes: list[tuple[str, str]] = []
    if doc.get("notes"):
        notes.append((doc["notes"], "AAI"))
    if docs_cfg.get("late_penalty_text"):
        notes.append((docs_cfg["late_penalty_text"], "PMD"))
    if client.get("kind") != "individual":
        notes.append(("Indemnité forfaitaire pour frais de recouvrement en cas de retard de paiement : 40 €.", "PMT"))
    if docs_cfg.get("early_payment_text"):
        notes.append((docs_cfg["early_payment_text"], "AAB"))
    if issuer.get("insurance"):
        notes.append((f"Assurance professionnelle : {issuer['insurance']}", "ABL"))
    retention = (doc.get("extra") or {}).get("retention") or {}
    if retention.get("percent") and Decimal(str(retention["percent"])) > 0:
        held = (Decimal(str(doc["total_ttc"])) * Decimal(str(retention["percent"])) / 100).quantize(Decimal("0.01"))
        notes.append((f"{retention.get('label') or 'Retenue de garantie'} de {retention['percent']} % : "
                      f"{held} {doc.get('currency') or 'EUR'} retenus sur le montant TTC "
                      f"(net à payer {Decimal(str(doc['total_ttc'])) - held}).", "AAI"))
    for content, code in notes:
        note = _el(head, "ram:IncludedNote")
        _el(note, "ram:Content", content)
        _el(note, "ram:SubjectCode", code)

    tx = _el(root, "rsm:SupplyChainTradeTransaction")
    breakdown: dict[tuple[str, Decimal], dict[str, Any]] = {}
    line_no = 0
    for ln in doc.get("lines") or []:
        if ln["kind"] != "item":
            continue
        line_no += 1
        rate = Decimal(str(ln.get("vat_rate") or 0))
        category, reason = _vat_category(rate, exemption)
        qty = Decimal(str(ln.get("quantity") or 0))
        unit_price = Decimal(str(ln.get("unit_price") or 0))
        discount = Decimal(str(ln.get("discount_percent") or 0))
        net_price = (unit_price * (Decimal(100) - discount) / Decimal(100)).quantize(Decimal("0.0001"))
        total = Decimal(str(ln.get("total_ht") or 0))

        item = _el(tx, "ram:IncludedSupplyChainTradeLineItem")
        _el(_el(item, "ram:AssociatedDocumentLineDocument"), "ram:LineID", line_no)
        product = _el(item, "ram:SpecifiedTradeProduct")
        if ln.get("reference"):
            _el(product, "ram:SellerAssignedID", ln["reference"])
        _el(product, "ram:Name", ln.get("label") or "—")
        if ln.get("description"):
            _el(product, "ram:Description", ln["description"])
        agreement = _el(item, "ram:SpecifiedLineTradeAgreement")
        if discount:
            gross = _el(agreement, "ram:GrossPriceProductTradePrice")
            _el(gross, "ram:ChargeAmount", _amount(unit_price, 4))
            allowance = _el(gross, "ram:AppliedTradeAllowanceCharge")
            _el(_el(allowance, "ram:ChargeIndicator"), "udt:Indicator", "false")
            _el(allowance, "ram:ActualAmount", _amount(unit_price - net_price, 4))
        _el(_el(agreement, "ram:NetPriceProductTradePrice"), "ram:ChargeAmount", _amount(net_price, 4))
        delivery = _el(item, "ram:SpecifiedLineTradeDelivery")
        _el(delivery, "ram:BilledQuantity", _num(qty), unitCode=UNIT_CODES.get((ln.get("unit") or "u").strip(), "C62"))
        settlement = _el(item, "ram:SpecifiedLineTradeSettlement")
        tax = _el(settlement, "ram:ApplicableTradeTax")
        _el(tax, "ram:TypeCode", "VAT")
        _el(tax, "ram:CategoryCode", category)
        _el(tax, "ram:RateApplicablePercent", _num(rate))
        _el(_el(settlement, "ram:SpecifiedTradeSettlementLineMonetarySummation"), "ram:LineTotalAmount", _amount(total))

        key = (category, rate)
        slot = breakdown.setdefault(key, {"base": Decimal(0), "reason": reason})
        slot["base"] += total

    agreement = _el(tx, "ram:ApplicableHeaderTradeAgreement")
    _party(agreement, "ram:SellerTradeParty", issuer, seller=True)
    _party(agreement, "ram:BuyerTradeParty", client, seller=False)

    delivery = _el(tx, "ram:ApplicableHeaderTradeDelivery")
    if doc.get("delivery_address"):
        parts = [x.strip() for x in str(doc["delivery_address"]).splitlines() if x.strip()]
        ship = _el(delivery, "ram:ShipToTradeParty")
        _el(ship, "ram:Name", client.get("name") or "")
        addr = _el(ship, "ram:PostalTradeAddress")
        if parts:
            _el(addr, "ram:LineOne", parts[0])
        if len(parts) > 1:
            _el(addr, "ram:LineTwo", " ".join(parts[1:]))
        _el(addr, "ram:CountryID", (client.get("country") or "FR").upper())

    settlement = _el(tx, "ram:ApplicableHeaderTradeSettlement")
    if doc.get("number"):
        _el(settlement, "ram:PaymentReference", doc["number"])
    _el(settlement, "ram:InvoiceCurrencyCode", "EUR")
    if doc["type"] == "invoice" and issuer.get("iban"):
        means = _el(settlement, "ram:SpecifiedTradeSettlementPaymentMeans")
        _el(means, "ram:TypeCode", "58")  # virement SEPA
        account = _el(means, "ram:PayeePartyCreditorFinancialAccount")
        _el(account, "ram:IBANID", issuer["iban"].replace(" ", ""))
        if issuer.get("bic"):
            bank = _el(means, "ram:PayeeSpecifiedCreditorFinancialInstitution")
            _el(bank, "ram:BICID", issuer["bic"].replace(" ", ""))
    tax_total = Decimal(0)
    for (category, rate), slot in sorted(breakdown.items(), key=lambda kv: (-kv[0][1], kv[0][0])):
        base = slot["base"].quantize(Decimal("0.01"))
        amount = (base * rate / Decimal(100)).quantize(Decimal("0.01"))
        tax_total += amount
        tax = _el(settlement, "ram:ApplicableTradeTax")
        _el(tax, "ram:CalculatedAmount", _amount(amount))
        _el(tax, "ram:TypeCode", "VAT")
        if slot["reason"]:
            _el(tax, "ram:ExemptionReason", slot["reason"])
        _el(tax, "ram:BasisAmount", _amount(base))
        _el(tax, "ram:CategoryCode", category)
        if category == "AE":
            _el(tax, "ram:ExemptionReasonCode", "VATEX-EU-AE")
        if doc.get("vat_on_debits") and category == "S":
            _el(tax, "ram:DueDateTypeCode", "5")  # option pour le paiement de la TVA d'après les débits
        _el(tax, "ram:RateApplicablePercent", _num(rate))
    if doc["type"] == "invoice":
        terms = _el(settlement, "ram:SpecifiedTradePaymentTerms")
        if doc.get("terms"):
            _el(terms, "ram:Description", doc["terms"])
        if doc.get("due_date"):
            _date(terms, "ram:DueDateDateTime", doc["due_date"])
    totals = _el(settlement, "ram:SpecifiedTradeSettlementHeaderMonetarySummation")
    _el(totals, "ram:LineTotalAmount", _amount(doc.get("total_ht")))
    _el(totals, "ram:TaxBasisTotalAmount", _amount(doc.get("total_ht")))
    _el(totals, "ram:TaxTotalAmount", _amount(doc.get("total_vat")), currencyID="EUR")
    _el(totals, "ram:GrandTotalAmount", _amount(doc.get("total_ttc")))
    _el(totals, "ram:DuePayableAmount", _amount(doc.get("total_ttc")))
    if source and source.get("number"):  # avoir : facture d'origine (BT-25 / BT-26)
        ref = _el(settlement, "ram:InvoiceReferencedDocument")
        _el(ref, "ram:IssuerAssignedID", source["number"])
        if source.get("issue_date"):
            _date(ref, "ram:FormattedIssueDateTime", source["issue_date"], qualified=True)

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _add_output_intent(pdf: bytes) -> bytes:
    """Ajoute le profil de couleurs sRGB (OutputIntent) exigé par le format PDF/A."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject, TextStringObject

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    icc = DecodedStreamObject()
    icc.set_data(ICC.read_bytes())
    icc[NameObject("/N")] = NumberObject(3)
    intent = DictionaryObject({
        NameObject("/Type"): NameObject("/OutputIntent"),
        NameObject("/S"): NameObject("/GTS_PDFA1"),
        NameObject("/OutputConditionIdentifier"): TextStringObject("sRGB"),
        NameObject("/Info"): TextStringObject("sRGB IEC61966-2.1"),
        NameObject("/DestOutputProfile"): writer._add_object(icc),
    })
    writer._root_object[NameObject("/OutputIntents")] = ArrayObject([writer._add_object(intent)])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def make_facturx(pdf: bytes, xml: bytes, *, title: str, author: str, lang: str = "fr") -> bytes:
    """Assemble le PDF/A-3 Factur-X (profil EN 16931) : XML intégré, métadonnées XMP, contrôle XSD."""
    import facturx

    return facturx.generate_from_binary(
        _add_output_intent(pdf), xml, flavor="factur-x", level="en16931", check_xsd=True,
        pdf_metadata={"author": author, "keywords": "Factur-X, facture", "title": title, "subject": title},
        lang={"fr": "fr-FR", "en": "en-GB", "tr": "tr-TR"}.get(lang, "fr-FR"),
    )


def check_xml(xml: bytes) -> bool:
    import facturx

    return facturx.xml_check_xsd(xml, flavor="factur-x", level="en16931")
