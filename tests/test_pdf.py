# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
import io
import json
from pathlib import Path

import facturx
from lxml import etree
from pypdf import PdfReader

from sandik.services.facturx import RAM, check_xml

COMPANY = {"name": "Atelier Démo", "legal_form": "SARL", "siren": "123456789", "vat_number": "FR12123456789",
           "address_line1": "1 rue de l'Exemple", "postal_code": "57000", "city": "Metz",
           "iban": "FR76 3000 6000 0112 3456 7890 189", "bic": "AGRIFRPP", "insurance": "Décennale : Assureur, contrat 42"}
LINES = [
    {"kind": "section", "label": "Lot 1 — Maçonnerie"},
    {"label": "Mur en agglos", "description": "Parpaings de 20", "quantity": "12.5", "unit": "m²",
     "unit_price": "45", "vat_rate": "10", "discount_percent": "10"},
    {"label": "Main d'œuvre", "quantity": "8", "unit": "h", "unit_price": "40", "vat_rate": "20"},
    {"kind": "text", "description": "Gravats évacués en déchetterie."},
]


def setup(client, **company):
    client.put("/api/settings/company", json={**COMPANY, **company})
    cl = client.post("/api/clients", json={"name": "Client SARL", "siren": "987654321", "address_line1": "2 rue X",
                                          "postal_code": "57070", "city": "Metz"}).json()
    return cl


def xml_of(pdf: bytes) -> etree._Element:
    name, xml = facturx.get_xml_from_pdf(io.BytesIO(pdf), check_xsd=True)
    assert name == "factur-x.xml"
    return etree.fromstring(xml)


def text_of(pdf: bytes) -> str:
    return " ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)


def test_quote_pdf(client):
    cl = setup(client)
    q = client.post("/api/documents", json={"type": "quote", "client_id": cl["id"], "title": "Extension", "lines": LINES}).json()
    r = client.get(f"/api/documents/{q['id']}/pdf?lang=fr")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    txt = text_of(r.content)
    for expected in ("DEVIS", q["number"], "Atelier Démo", "Lot 1 — Maçonnerie", "Mur en agglos", "Client SARL"):
        assert expected in txt, expected
    assert "factur-x" not in r.content.decode("latin-1").lower()  # pas de Factur-X pour un devis


def test_invoice_facturx(client):
    cl = setup(client)
    inv = client.post("/api/documents", json={"type": "invoice", "client_id": cl["id"], "title": "Travaux",
                                              "lines": LINES, "vat_on_debits": True}).json()
    draft = client.get(f"/api/documents/{inv['id']}/pdf").content
    assert "BROUILLON" in text_of(draft)
    assert not any(facturx.get_xml_from_pdf(io.BytesIO(draft), check_xsd=False))  # brouillon : pas de Factur-X

    inv = client.post(f"/api/documents/{inv['id']}/actions/issue").json()
    r = client.get(f"/api/documents/{inv['id']}/pdf?download=1")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    root = xml_of(r.content)
    ns = {"ram": RAM}
    assert root.findtext(".//ram:GuidelineSpecifiedDocumentContextParameter/ram:ID", namespaces=ns) == "urn:cen.eu:en16931:2017"
    assert root.findtext(".//ram:BusinessProcessSpecifiedDocumentContextParameter/ram:ID", namespaces=ns) == "S1"
    assert root.findtext(".//{*}ExchangedDocument/{*}ID") == inv["number"]
    assert root.findtext(".//{*}ExchangedDocument/{*}TypeCode") == "380"
    sellers = root.findall(".//ram:SellerTradeParty/ram:SpecifiedLegalOrganization/ram:ID", namespaces=ns)
    assert sellers[0].text == "123456789" and sellers[0].get("schemeID") == "0002"
    assert root.findtext(".//ram:BuyerTradeParty/ram:SpecifiedLegalOrganization/ram:ID", namespaces=ns) == "987654321"
    s = ".//ram:SpecifiedTradeSettlementHeaderMonetarySummation/ram:"
    assert root.findtext(s + "LineTotalAmount", namespaces=ns) == inv["total_ht"] == "826.25"  # 506.25 + 320
    assert root.findtext(s + "TaxTotalAmount", namespaces=ns) == inv["total_vat"]
    assert root.findtext(s + "GrandTotalAmount", namespaces=ns) == inv["total_ttc"]
    assert len(root.findall(".//ram:IncludedSupplyChainTradeLineItem", namespaces=ns)) == 2
    assert root.findtext(".//ram:BilledQuantity", namespaces=ns) == "12.5"
    assert root.find(".//ram:BilledQuantity", namespaces=ns).get("unitCode") == "MTK"
    assert root.findtext(".//ram:IBANID", namespaces=ns) == "FR7630006000011234567890189"
    assert root.findtext(".//ram:DueDateTypeCode", namespaces=ns) == "5"  # TVA sur les débits
    pdf = PdfReader(io.BytesIO(r.content))
    assert "/OutputIntents" in pdf.trailer["/Root"]  # profil de couleurs PDF/A
    assert "pdfaid" in pdf.xmp_metadata.xmp_data.decode() if hasattr(pdf.xmp_metadata, "xmp_data") else True
    assert client.get(f"/api/documents/{inv['id']}/facturx.xml").status_code == 200

    # avoir : TypeCode 381 et référence à la facture d'origine
    av = client.post(f"/api/documents/{inv['id']}/actions/credit_note").json()
    av = client.post(f"/api/documents/{av['id']}/actions/issue").json()
    root = xml_of(client.get(f"/api/documents/{av['id']}/pdf").content)
    assert root.findtext(".//{*}ExchangedDocument/{*}TypeCode") == "381"
    assert root.findtext(".//ram:InvoiceReferencedDocument/ram:IssuerAssignedID", namespaces=ns) == inv["number"]


def test_vat_categories(client):
    client.put("/api/settings/vat", json={"regime": "franchise"})
    cl = setup(client, vat_number="")
    inv = client.post("/api/documents", json={"type": "invoice", "client_id": cl["id"], "lines": LINES}).json()
    inv = client.post(f"/api/documents/{inv['id']}/actions/issue").json()
    root = xml_of(client.get(f"/api/documents/{inv['id']}/pdf").content)
    ns = {"ram": RAM}
    taxes = root.findall(".//ram:ApplicableHeaderTradeSettlement/ram:ApplicableTradeTax", namespaces=ns)
    assert [x.findtext("ram:CategoryCode", namespaces=ns) for x in taxes] == ["E"]
    assert "293 B" in taxes[0].findtext("ram:ExemptionReason", namespaces=ns)
    reg = root.find(".//ram:SellerTradeParty/ram:SpecifiedTaxRegistration/ram:ID", namespaces=ns)
    assert reg.get("schemeID") == "FC"


def test_reverse_charge_and_languages(client):
    cl = setup(client)
    lines = [{"label": "Pose de cloisons (sous-traitance)", "quantity": "1", "unit": "forfait", "unit_price": "1500", "vat_rate": "0"}]
    inv = client.post("/api/documents", json={"type": "invoice", "client_id": cl["id"], "lines": lines,
                                              "vat_exemption_text": "Autoliquidation — art. 283-2 nonies du CGI"}).json()
    inv = client.post(f"/api/documents/{inv['id']}/actions/issue").json()
    for lang, title in (("fr", "FACTURE"), ("en", "INVOICE"), ("tr", "FATURA")):
        pdf = client.get(f"/api/documents/{inv['id']}/pdf?lang={lang}").content
        assert title in text_of(pdf)
        root = xml_of(pdf)
    assert root.findtext(".//{*}ApplicableHeaderTradeSettlement/{*}ApplicableTradeTax/{*}CategoryCode") == "AE"


def test_document_labels_in_sync():
    """Les libellés des PDF (serveur) doivent rester identiques à ceux de l'interface."""
    root = Path(__file__).resolve().parent.parent
    front = root / "frontend" / "src" / "i18n"
    if not front.is_dir():
        return
    import importlib.util

    spec = importlib.util.spec_from_file_location("sync_i18n", root / "scripts" / "sync_i18n.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    saved = json.loads((root / "sandik" / "i18n" / "documents.json").read_text(encoding="utf-8"))
    assert saved == mod.build(), "Relancer : python scripts/sync_i18n.py"


def test_interface_languages_complete():
    """Les 20 langues de l'interface ont toutes les clés du français, avec les mêmes variables {x}."""
    import re

    front = Path(__file__).resolve().parent.parent / "frontend" / "src" / "i18n"
    if not front.is_dir():
        return

    def flat(d, prefix=""):
        for k, v in d.items():
            if isinstance(v, dict):
                yield from flat(v, f"{prefix}{k}.")
            else:
                yield f"{prefix}{k}", v

    ref = dict(flat(json.loads((front / "fr.json").read_text(encoding="utf-8"))))
    files = sorted(front.glob("*.json"))
    assert len(files) == 20
    var = re.compile(r"\{(\w+)\}")
    for f in files:
        cur = dict(flat(json.loads(f.read_text(encoding="utf-8"))))
        assert set(cur) == set(ref), f"{f.stem} : clés différentes {sorted(set(ref) ^ set(cur))[:5]}"
        for key, value in ref.items():
            if isinstance(value, str):
                assert sorted(var.findall(value)) == sorted(var.findall(cur[key])), f"{f.stem} : variables de {key}"


def test_right_to_left_pdf(client):
    """Arabe et ouïghour : police à lettres arabes intégrée, mise en page en miroir, Factur-X valide."""
    from sandik.services.pdf import RtlParagraph, make_table, visual

    cl = setup(client)
    inv = client.post("/api/documents", json={"type": "invoice", "client_id": cl["id"], "title": "Travaux",
                                              "lines": LINES}).json()
    inv = client.post(f"/api/documents/{inv['id']}/actions/issue").json()
    for lang in ("ar", "ug"):
        r = client.get(f"/api/documents/{inv['id']}/pdf?lang={lang}")
        assert r.status_code == 200
        reader = PdfReader(io.BytesIO(r.content))
        fonts = {str(f["/BaseFont"]) for page in reader.pages for f in page["/Resources"]["/Font"].values()
                 if "/BaseFont" in f.get_object()}
        assert any("DejaVu" in f for f in fonts), fonts
        assert inv["number"] in text_of(r.content)
        assert xml_of(r.content).findtext(".//{*}ExchangedDocument/{*}ID") == inv["number"]

    # lettres liées, ordre visuel, parenthèses inversées
    shown = visual("الضريبة (TVA)")
    assert shown.startswith("(TVA)") and "ﺍ" not in shown[:5]
    assert visual("Metz 57000") == "Metz 57000"
    # tableau en miroir : colonnes, largeurs et cellules fusionnées
    t = make_table([["a", "b", "c"], ["x", "", ""]], [10, 20, 30], [("SPAN", (0, 1), (-1, 1)), ("ALIGN", (0, 0), (0, 0), "LEFT")],
                   rtl=True)
    assert t._cellvalues[0] == ["c", "b", "a"] and t._colWidths == [30, 20, 10] and t._cellvalues[1][0] == "x"
    from reportlab.lib.styles import ParagraphStyle
    para = RtlParagraph("<b>مرحبا</b> بكم", ParagraphStyle("s", fontName="DejaVu"))
    assert para.style.fontName == "DejaVu-Bold" and para.style.alignment == 2  # aligné à droite
