# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Essai en conditions réelles d'une installation de sandik qui tourne (installateurs, paquets, Docker).

    python packaging/smoke/e2e.py http://127.0.0.1:8461 [--mailpit http://127.0.0.1:8025 --smtp 127.0.0.1:1025]

Parcours : compte administrateur, entreprise, client, devis, facture émise, PDF en français et en arabe,
Factur-X validé (schéma XSD EN 16931), e-mail réel vers Mailpit avec la facture jointe.
Dépendances facultatives : facturx et pypdf (contrôles plus poussés quand elles sont installées).
"""

from __future__ import annotations

import argparse
import http.cookiejar
import io
import json
import sys
import time
import urllib.error
import urllib.request


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):  # console Windows (cp1252) : ✔ et lettres accentuées
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--mailpit", help="adresse de l'interface Mailpit (contrôle de l'e-mail envoyé)")
    ap.add_argument("--smtp", help="hôte:port du serveur SMTP vu par sandik (ex. 127.0.0.1:1025)")
    ap.add_argument("--wait", type=int, default=180, help="secondes d'attente du démarrage")
    args = ap.parse_args()
    base = args.url.rstrip("/")
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(method: str, path: str, body=None, raw: bool = False, url: str | None = None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request((url or base) + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"} if data else {})
        try:
            with opener.open(req, timeout=120) as res:
                content = res.read()
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"{method} {path} → {exc.code} : {exc.read()[:500]!r}") from exc
        return content if raw else (json.loads(content) if content else None)

    deadline = time.time() + args.wait
    while True:
        try:
            health = call("GET", "/api/health")
            break
        except (urllib.error.URLError, ConnectionError, OSError, SystemExit):
            if time.time() > deadline:
                raise SystemExit(f"{base} ne répond pas après {args.wait} s")
            time.sleep(2)
    assert health["status"] == "ok", health
    print(f"✔ démarrage : {health['edition']} {health['version']}")

    status = call("GET", "/api/auth/status")
    if status.get("auth_enabled"):
        if status.get("needs_setup", True):
            call("POST", "/api/auth/setup", {"name": "Essai", "email": "admin@exemple.fr", "password": "motdepasse-essai"})
        else:
            call("POST", "/api/auth/login", {"email": "admin@exemple.fr", "password": "motdepasse-essai"})
        print("✔ compte administrateur")
    call("PUT", "/api/settings/setup", {"done": True, "location_done": True})
    call("PUT", "/api/settings/company", {"name": "Entreprise Essai", "legal_form": "SARL", "siren": "123456789",
                                          "address_line1": "11 rue des Lanterniers",
                                          "postal_code": "57070", "city": "Metz", "country": "FR"})
    client = call("POST", "/api/clients", {"name": "Client Essai", "siren": "987654321", "email": "client@exemple.fr",
                                           "address_line1": "2 rue de la Gare", "postal_code": "57000", "city": "Metz"})
    lines = [{"label": "Mur en agglos de 20", "quantity": "24", "unit": "m²", "unit_price": "58", "vat_rate": "10"},
             {"label": "Mise en place du chantier", "quantity": "1", "unit": "forfait", "unit_price": "350", "vat_rate": "20"}]
    quote = call("POST", "/api/documents", {"type": "quote", "client_id": client["id"], "title": "Extension", "lines": lines})
    call("POST", f"/api/documents/{quote['id']}/actions/accept", {})
    invoice = call("POST", f"/api/documents/{quote['id']}/actions/to_invoice", {"lang": "fr"})
    invoice = call("POST", f"/api/documents/{invoice['id']}/actions/issue", {})
    assert invoice["status"] == "issued" and invoice["number"], invoice
    assert invoice["total_ttc"] == "1951.20", invoice["total_ttc"]  # 1392 + 139,20 TVA + 350 + 70 TVA
    print(f"✔ facture émise : {invoice['number']} — {invoice['total_ttc']} TTC")

    for lang in ("fr", "ar", "kk"):
        pdf = call("GET", f"/api/documents/{invoice['id']}/pdf?lang={lang}", raw=True)
        assert pdf[:5] == b"%PDF-" and len(pdf) > 10_000, lang
    print("✔ PDF (français, arabe, kazakh)")
    try:
        import facturx
    except ImportError:
        print("· facturx absent : validation XSD sautée")
    else:
        pdf = call("GET", f"/api/documents/{invoice['id']}/pdf?lang=fr", raw=True)
        _, xml = facturx.get_xml_from_pdf(io.BytesIO(pdf), check_xsd=True)
        assert xml and b"urn:cen.eu:en16931:2017" in xml, "profil EN 16931 absent"
        print("✔ Factur-X : XML intégré au PDF, schéma XSD EN 16931 valide")
    try:
        from pypdf import PdfReader
    except ImportError:
        pass
    else:
        text = PdfReader(io.BytesIO(call("GET", f"/api/documents/{invoice['id']}/pdf?lang=en", raw=True))).pages[0].extract_text()
        assert "lump" in text and invoice["number"] in text, "PDF anglais : unité ou numéro manquant"
        print("✔ PDF anglais : unités traduites")

    if args.mailpit and args.smtp:
        host, port = args.smtp.rsplit(":", 1)
        call("PUT", "/api/settings/email", {"smtp_host": host, "smtp_port": int(port), "smtp_security": "none",
                                            "smtp_user": "", "smtp_password": "", "from_name": "Entreprise Essai",
                                            "from_email": "factures@exemple.fr"})
        subject = f"Facture {invoice['number']}"
        call("POST", f"/api/documents/{invoice['id']}/email",
             {"to": "client@exemple.fr", "subject": subject, "body": "Bonjour, veuillez trouver la facture.", "lang": "fr"})
        for _ in range(30):
            msgs = call("GET", "/api/v1/messages", url=args.mailpit.rstrip("/"))
            found = [m for m in msgs.get("messages", []) if m.get("Subject") == subject]
            if found:
                break
            time.sleep(1)
        else:
            raise SystemExit("e-mail non reçu par Mailpit")
        assert found[0].get("Attachments", 0) >= 1, found[0]
        print("✔ e-mail reçu par Mailpit avec la facture jointe")
    print("Tout est bon.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
