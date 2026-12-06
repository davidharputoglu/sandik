# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
import smtplib

import pytest

from sandik.services import mailer

SENT: list = []


class FakeSMTP:
    """Serveur SMTP factice : enregistre les messages au lieu de les envoyer."""

    fail_login = False

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.tls, self.user = host, port, False, None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ehlo(self):
        pass

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
        self.user = (user, password)

    def send_message(self, msg, from_addr=None, to_addrs=None):
        SENT.append({"msg": msg, "from": from_addr, "to": to_addrs, "tls": self.tls, "user": self.user, "host": self.host})


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    SENT.clear()
    FakeSMTP.fail_login = False
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTP)


EMAIL = {"smtp_host": "smtp.exemple.fr", "smtp_port": 587, "smtp_security": "starttls", "smtp_user": "moi",
         "smtp_password": "secret", "from_name": "Atelier Démo", "from_email": "contact@atelier-demo.fr",
         "bcc_self": True}
COMPANY = {"name": "Atelier Démo", "siren": "123456789", "address_line1": "1 rue A", "postal_code": "57000", "city": "Metz"}


def setup(client):
    client.put("/api/settings/company", json=COMPANY)
    client.put("/api/settings/email", json=EMAIL)
    return client.post("/api/clients", json={"name": "Client SARL", "siren": "987654321", "email": "client@exemple.fr",
                                             "address_line1": "2 rue X", "postal_code": "57070", "city": "Metz"}).json()


def test_password_never_returned(client):
    setup(client)
    s = client.get("/api/settings").json()
    assert s["email"]["smtp_password"] == "••••••••"
    # renvoyer le masque ne remplace pas le vrai mot de passe
    client.put("/api/settings/email", json={**s["email"], "from_name": "Nouveau nom"})
    client.post("/api/system/email/test", json={"to": "moi@exemple.fr"})
    assert SENT[-1]["user"] == ("moi", "secret")


def test_dyndns_token_masked_in_settings(client):
    client.put("/api/system/network", json={"duckdns_subdomain": "monentreprise", "duckdns_token": "tok"})
    assert client.get("/api/settings").json()["network"]["duckdns_token"] == "••••••••"


def test_send_quote_with_pdf(client):
    cl = setup(client)
    q = client.post("/api/documents", json={"type": "quote", "client_id": cl["id"], "title": "Extension",
                                            "lines": [{"label": "Mur", "quantity": "2", "unit_price": "100"}]}).json()
    assert q["status"] == "draft"
    r = client.post(f"/api/documents/{q['id']}/email", json={
        "to": "client@exemple.fr", "cc": "associe@exemple.fr", "subject": f"Devis {q['number']}",
        "body": "Bonjour,\nVoici notre devis.", "attach_pdf": True, "lang": "fr"})
    assert r.status_code == 200, r.text
    sent = SENT[-1]
    assert sent["tls"] and sent["host"] == "smtp.exemple.fr"
    assert sent["to"] == ["client@exemple.fr", "associe@exemple.fr", "contact@atelier-demo.fr"]  # copie à soi
    msg = sent["msg"]
    assert msg["Subject"] == f"Devis {q['number']}" and "Atelier Démo" in msg["From"]
    files = [p for p in msg.iter_attachments()]
    assert files[0].get_filename() == f"Devis-{q['number']}.pdf"
    assert files[0].get_content().startswith(b"%PDF")
    assert r.json()["document"]["status"] == "sent"  # le devis passe « envoyé »
    logs = client.get(f"/api/documents/{q['id']}/emails").json()
    assert logs[0]["status"] == "sent" and "client@exemple.fr" in logs[0]["recipients"]


def test_send_issued_invoice_attaches_facturx(client):
    cl = setup(client)
    inv = client.post("/api/documents", json={"type": "invoice", "client_id": cl["id"],
                                              "lines": [{"label": "Mur", "quantity": "1", "unit_price": "100"}]}).json()
    inv = client.post(f"/api/documents/{inv['id']}/actions/issue").json()
    r = client.post(f"/api/documents/{inv['id']}/email", json={"to": "client@exemple.fr", "subject": "Facture"})
    assert r.status_code == 200
    import io

    import facturx

    pdf = next(SENT[-1]["msg"].iter_attachments()).get_content()
    name, xml = facturx.get_xml_from_pdf(io.BytesIO(pdf), check_xsd=True)
    assert name == "factur-x.xml" and inv["number"].encode() in xml


def test_errors(client):
    cl = client.post("/api/clients", json={"name": "C", "address_line1": "x", "city": "y"}).json()
    q = client.post("/api/documents", json={"type": "quote", "client_id": cl["id"]}).json()
    r = client.post(f"/api/documents/{q['id']}/email", json={"to": "a@b.fr", "subject": "x"})
    assert r.json()["detail"]["code"] == "email.not_configured"
    client.put("/api/settings/email", json=EMAIL)
    r = client.post(f"/api/documents/{q['id']}/email", json={"to": "pas-une-adresse", "subject": "x"})
    assert r.json()["detail"]["code"] == "email.bad_address"
    FakeSMTP.fail_login = True
    r = client.post(f"/api/documents/{q['id']}/email", json={"to": "a@b.fr", "subject": "x"})
    assert r.json()["detail"]["code"] == "email.auth_failed"
    assert client.get(f"/api/documents/{q['id']}/emails").json()[0]["status"] == "error"
    assert client.get(f"/api/documents/{q['id']}").json()["status"] == "draft"  # pas d'envoi : statut inchangé
