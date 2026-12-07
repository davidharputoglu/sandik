# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Migrations, utilisateurs, acomptes, signature en ligne, HTTPS intégré, outils des modules."""

import base64
import io
import sqlite3

import pytest
from fastapi.testclient import TestClient

from sandik.app import create_app
from sandik.config import load_settings
from sandik.services import mailer

from test_email import EMAIL, SENT, FakeSMTP  # noqa: F401  (serveur SMTP factice)

COMPANY = {"name": "Atelier Démo", "siren": "123456789", "address_line1": "1 rue A", "postal_code": "57000",
           "city": "Metz", "email": "contact@atelier-demo.fr"}
LINES = [
    {"label": "Agglos", "quantity": "10", "unit": "m²", "unit_price": "45", "vat_rate": "10"},
    {"label": "Main d'œuvre", "quantity": "5", "unit": "h", "unit_price": "40", "vat_rate": "20"},
]


@pytest.fixture(autouse=True)
def fake_smtp(monkeypatch):
    SENT.clear()
    FakeSMTP.fail_login = False
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTP)


def _client(c):
    c.put("/api/settings/company", json=COMPANY)
    return c.post("/api/clients", json={"name": "Client SARL", "siren": "987654321", "email": "client@exemple.fr",
                                        "contact_name": "Jeanne Martin", "address_line1": "2 rue X",
                                        "postal_code": "57070", "city": "Metz"}).json()


def _png() -> str:
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (300, 100), (255, 255, 255, 0))
    ImageDraw.Draw(img).line([(10, 80), (90, 20), (180, 70), (280, 30)], fill=(20, 30, 40, 255), width=4)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- migrations
def test_migration_adds_missing_columns_and_backup(tmp_path):
    db = tmp_path / "sandik.db"
    with TestClient(create_app(load_settings(data_dir=tmp_path, database_url=f"sqlite:///{db}", auth=False))) as c:
        _client(c)
    # base « ancienne » : colonnes retirées et version effacée
    con = sqlite3.connect(db)
    con.execute("ALTER TABLE users DROP COLUMN language")
    con.execute("ALTER TABLE clients DROP COLUMN extra")
    con.execute("DROP TABLE signature_requests")
    con.execute("DELETE FROM settings WHERE key = '_schema'")
    con.commit()
    con.close()
    with TestClient(create_app(load_settings(data_dir=tmp_path, database_url=f"sqlite:///{db}", auth=False))) as c:
        clients = c.get("/api/clients").json()
        assert clients[0]["name"] == "Client SARL"
    con = sqlite3.connect(db)
    cols = {r[1] for r in con.execute("PRAGMA table_info(clients)")}
    assert "extra" in cols
    assert con.execute("SELECT extra FROM clients").fetchone()[0] == "{}"
    assert "signature_requests" in {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    con.close()
    assert list((tmp_path / "backups").glob("sandik-maj-*.db"))


# ---------------------------------------------------------------- utilisateurs
def test_users_roles(client):
    r = client.post("/api/users", json={"name": "Léa", "email": "lea@exemple.fr", "role": "user", "password": "motdepasse2"})
    assert r.status_code == 201, r.text
    r = client.post("/api/users", json={"name": "Compta", "email": "compta@exemple.fr", "role": "viewer",
                                        "password": "motdepasse3"})
    viewer_id = r.json()["id"]
    assert client.post("/api/users", json={"name": "X", "email": "LEA@exemple.fr", "password": "motdepasse4"}).json()[
        "detail"]["code"] == "users.email_taken"
    users = client.get("/api/users").json()
    assert {u["role"] for u in users} == {"admin", "user", "viewer"}
    admin_id = next(u["id"] for u in users if u["role"] == "admin")
    # le dernier administrateur ne peut pas perdre ses droits ni se supprimer
    r = client.put(f"/api/users/{admin_id}", json={"name": "Admin", "email": "admin@exemple.fr", "role": "user"})
    assert r.json()["detail"]["code"] == "users.last_admin"
    assert client.delete(f"/api/users/{admin_id}").json()["detail"]["code"] == "users.self_delete"

    app = client.app
    with TestClient(app) as other:
        assert other.post("/api/auth/login", json={"email": "compta@exemple.fr", "password": "motdepasse3"}).status_code == 200
        assert other.get("/api/clients").status_code == 200           # lecture : oui
        r = other.post("/api/clients", json={"name": "Nouveau"})        # écriture : non
        assert r.status_code == 403 and r.json()["detail"]["code"] == "read_only"
        assert other.get("/api/users").status_code == 403
        # mon compte : changement de mot de passe (lecture seule autorisée pour son propre compte)
        r = other.put("/api/auth/me", json={"current_password": "faux", "new_password": "nouveaumdp1"})
        assert r.json()["detail"]["code"] == "users.wrong_password"
        assert other.put("/api/auth/me", json={"current_password": "motdepasse3", "new_password": "nouveaumdp1",
                                               "language": "tr"}).json()["user"]["language"] == "tr"
    with TestClient(app) as user:
        user.post("/api/auth/login", json={"email": "lea@exemple.fr", "password": "motdepasse2"})
        assert user.post("/api/clients", json={"name": "Nouveau"}).status_code == 201
        assert user.put("/api/settings/company", json={"name": "Piratage"}).status_code == 403  # réservé à l'admin
    assert client.put(f"/api/users/{viewer_id}", json={"name": "Compta", "email": "compta@exemple.fr",
                                                       "role": "viewer", "active": False}).json()["active"] is False
    assert client.delete(f"/api/users/{viewer_id}").json() == {"ok": True}


# ---------------------------------------------------------------- acomptes
def test_deposit_and_final_invoice(client):
    cl = _client(client)
    q = client.post("/api/documents", json={"type": "quote", "client_id": cl["id"], "lines": LINES}).json()
    assert q["total_ht"] == "650.00" and q["total_ttc"] == "735.00"  # 450 + 45 TVA ; 200 + 40 TVA
    q = client.post(f"/api/documents/{q['id']}/actions/accept").json()
    assert "deposit" in q["actions"]
    dep = client.post(f"/api/documents/{q['id']}/actions/deposit", json={"percent": "30"}).json()
    assert dep["kind"] == "deposit" and dep["total_ht"] == "195.00" and dep["total_ttc"] == "220.50"
    assert len(dep["lines"]) == 2 and dep["source_id"] == q["id"]
    dep = client.post(f"/api/documents/{dep['id']}/actions/issue").json()
    assert dep["status"] == "issued"
    pdf = client.get(f"/api/documents/{dep['id']}/pdf")
    assert pdf.status_code == 200
    import facturx

    _, xml = facturx.get_xml_from_pdf(pdf.content, check_xsd=False)
    assert b"<ram:TypeCode>386</ram:TypeCode>" in xml

    final = client.post(f"/api/documents/{q['id']}/actions/to_invoice").json()
    assert final["kind"] == "final"
    assert final["total_ht"] == "455.00"   # 650 − 195
    assert final["total_ttc"] == "514.50"  # 735 − 220.50
    assert any("Déduction de l'acompte" in ln["label"] for ln in final["lines"])
    final = client.post(f"/api/documents/{final['id']}/actions/issue").json()
    xml_ok = client.get(f"/api/documents/{final['id']}/facturx.xml")
    assert xml_ok.status_code == 200 and b"380" in xml_ok.content


def test_retention_on_pdf(client):
    cl = _client(client)
    inv = client.post("/api/documents", json={"type": "invoice", "client_id": cl["id"], "lines": LINES,
                                              "extra": {"retention": {"percent": "5"}}}).json()
    inv = client.post(f"/api/documents/{inv['id']}/actions/issue").json()
    r = client.get(f"/api/documents/{inv['id']}/pdf")
    assert r.status_code == 200
    import facturx

    _, xml = facturx.get_xml_from_pdf(r.content, check_xsd=False)
    assert "Retenue de garantie".encode() in xml


# ---------------------------------------------------------------- signature en ligne
def test_online_signature_flow(client):
    cl = _client(client)
    client.put("/api/settings/email", json=EMAIL)
    q = client.post("/api/documents", json={"type": "quote", "client_id": cl["id"], "lines": LINES}).json()
    r = client.post(f"/api/documents/{q['id']}/signature", json={"to": "client@exemple.fr", "lang": "fr"})
    assert r.status_code == 200, r.text
    url = r.json()["url"]
    token = url.split("/#/signer/")[1]
    assert r.json()["document"]["status"] == "sent"
    msg = SENT[-1]["msg"]
    assert url in msg.get_body().get_content()
    assert "à signer" in msg["Subject"]

    anon = TestClient(client.app)  # le client n'a pas de compte
    page = anon.get(f"/api/sign/{token}").json()
    assert page["state"] == "pending" and page["document"]["number"] == q["number"]
    assert page["suggested"]["name"] == "Jeanne Martin"
    assert "integrity_hash" not in page["document"]
    assert anon.get(f"/api/sign/{token}/pdf").headers["content-type"] == "application/pdf"
    assert anon.get("/api/sign/inconnu").status_code == 404

    r = anon.post(f"/api/sign/{token}", json={"name": "Jeanne Martin", "signature": _png(), "accept": False})
    assert r.json()["detail"]["code"] == "sign.consent_required"
    r = anon.post(f"/api/sign/{token}", json={"name": "Jeanne Martin", "quality": "Gérante", "signature": _png(),
                                              "accept": True}, headers={"user-agent": "Navigateur de test"})
    assert r.status_code == 200, r.text
    assert len(r.json()["proof_hash"]) == 64
    assert anon.get(f"/api/sign/{token}").json()["state"] == "signed"
    r = anon.post(f"/api/sign/{token}", json={"name": "Autre", "signature": _png(), "accept": True})
    assert r.json()["detail"]["code"] == "sign.signed"

    doc = client.get(f"/api/documents/{q['id']}").json()
    assert doc["status"] == "accepted" and doc["signed"] is True
    reqs = client.get(f"/api/documents/{q['id']}/signatures").json()
    assert reqs[0]["status"] == "signed" and reqs[0]["signer_quality"] == "Gérante"
    # notifications : entreprise + signataire (devis signé joint)
    subjects = [m["msg"]["Subject"] for m in SENT]
    assert any("signé par Jeanne Martin" in s for s in subjects)
    assert any(s.startswith("Votre accord") for s in subjects)
    pdf = client.get(f"/api/documents/{q['id']}/pdf").content
    from pypdf import PdfReader

    text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    assert "Certificat de signature" in text and "Jeanne Martin" in text


def test_signature_link_invalid_after_change(client):
    cl = _client(client)
    q = client.post("/api/documents", json={"type": "quote", "client_id": cl["id"], "lines": LINES}).json()
    r = client.post(f"/api/documents/{q['id']}/signature", json={"send_email": False}).json()
    token = r["url"].split("/#/signer/")[1]
    client.put(f"/api/documents/{q['id']}", json={"lines": LINES[:1]})  # devis modifié après l'envoi
    anon = TestClient(client.app)
    assert anon.get(f"/api/sign/{token}").json()["state"] == "changed"
    r = anon.post(f"/api/sign/{token}/refuse", json={"comment": "trop cher"})
    assert r.json()["detail"]["code"] == "sign.changed"
    # nouveau lien : l'ancien est annulé, refus possible
    r2 = client.post(f"/api/documents/{q['id']}/signature", json={"send_email": False}).json()
    token2 = r2["url"].split("/#/signer/")[1]
    assert anon.post(f"/api/sign/{token2}/refuse", json={"comment": "trop cher"}).json() == {"state": "refused"}
    assert client.get(f"/api/documents/{q['id']}").json()["status"] == "refused"


# ---------------------------------------------------------------- HTTPS intégré
def test_caddyfile_modes(tmp_path):
    from sandik.services.https import caddyfile, check

    auto = caddyfile({"https_mode": "auto", "https_domain": "demo.duckdns.org", "https_port": 443, "http_port": 80,
                      "acme_email": "moi@exemple.fr"}, 8460, tmp_path)
    assert "demo.duckdns.org {" in auto and "reverse_proxy 127.0.0.1:8460" in auto and "email moi@exemple.fr" in auto
    assert "disable_redirects" not in auto
    dns = caddyfile({"https_mode": "auto", "https_domain": "demo.duckdns.org", "https_port": 5761,
                     "acme_dns": "duckdns", "duckdns_token": "abc"}, 8460, tmp_path)
    assert "demo.duckdns.org:5761 {" in dns and "dns duckdns abc" in dns and "disable_redirects" in dns
    internal = caddyfile({"https_mode": "internal", "https_port": 8443}, 8460, tmp_path)
    assert "https://:8443" in internal and "on_demand" in internal
    assert check({"https_mode": "auto"}) == ["https.domain_required"]
    assert "https.cert_file_missing" in check({"https_mode": "custom", "https_domain": "a.fr", "cert_file": "/nope"})
    assert check({"https_mode": "auto", "https_domain": "a.fr", "acme_dns": "duckdns"}) == ["https.duckdns_token_required"]


def test_https_settings_api(client):
    r = client.put("/api/system/network", json={"https_mode": "auto"})
    assert r.status_code == 422 and "https.domain_required" in r.json()["detail"]["details"]
    r = client.put("/api/system/network", json={"https_mode": "auto", "https_domain": "demo.duckdns.org",
                                                "https_port": 5761, "acme_dns": "duckdns", "duckdns_token": "abc"})
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["https_mode"] == "auto" and info["public_url"] == "https://demo.duckdns.org:5761"
    assert "available" in info["https"]
    client.put("/api/system/network", json={"https_mode": "off"})


# ---------------------------------------------------------------- outils des modules
MODULE = '''
from fastapi import APIRouter
from sandik.modules import Module


class Demo(Module):
    def setup(self, ctx):
        store = ctx.store("notes")
        router = APIRouter()

        @router.post("/notes")
        def add(data: dict):
            with ctx.sessionmaker() as db:
                return store.add(db, data)

        @router.get("/notes")
        def all_notes():
            with ctx.sessionmaker() as db:
                return store.list(db)

        ctx.add_router(router)
        ctx.add_pdf_mention(lambda doc, db, settings: "Mention du module démo")
        ctx.every(3600, lambda db: None)
'''


def _zip(module_id: str, version: str) -> bytes:
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{module_id}/module.toml",
                    f'[module]\nid = "{module_id}"\nname = "Démo"\nversion = "{version}"\nentry = "module:Demo"\n')
        zf.writestr(f"{module_id}/module.py", MODULE)
    return buf.getvalue()


def test_module_store_mentions_and_restart(tmp_path):
    from sandik.host import AppHost

    settings = load_settings(data_dir=tmp_path, auth=False)
    host = AppHost(lambda: create_app(settings))
    with TestClient(host) as c:
        assert c.post("/api/modules-admin/import", content=_zip("demo", "1.0.0")).status_code == 200
        assert c.get("/api/modules/demo/notes").status_code == 404  # pas encore chargé
        assert c.post("/api/system/restart").json() == {"restarted": True}
        import time

        for _ in range(50):
            if c.get("/api/modules/demo/notes").status_code == 200:
                break
            time.sleep(0.1)
        assert c.post("/api/modules/demo/notes", json={"text": "bonjour"}).json()["text"] == "bonjour"
        assert c.get("/api/modules/demo/notes").json()[0]["id"] >= 1
        assert c.get("/sdk/module.js").status_code == 200
        cl = _client(c)
        inv = c.post("/api/documents", json={"type": "invoice", "client_id": cl["id"], "lines": LINES}).json()
        from pypdf import PdfReader

        pdf = c.get(f"/api/documents/{inv['id']}/pdf").content
        assert "Mention du module démo" in "".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)


def test_bundled_modules(tmp_path):
    from sandik.editions import load_edition
    from sandik.modules import install_bundled

    ed = load_edition("sandik")
    fake = tmp_path / "edition"
    (fake / "modules").mkdir(parents=True)
    (fake / "modules" / "demo.zip").write_bytes(_zip("demo", "1.0.0"))
    import dataclasses

    ed = dataclasses.replace(ed, directory=fake)
    target = tmp_path / "modules"
    target.mkdir()
    assert install_bundled(ed, target) == ["demo"]
    assert install_bundled(ed, target) == []  # déjà à jour
    (fake / "modules" / "demo.zip").write_bytes(_zip("demo", "1.1.0"))
    assert install_bundled(ed, target) == ["demo"]  # mise à jour
    (target / ".removed-demo").write_text("")
    (fake / "modules" / "demo.zip").write_bytes(_zip("demo", "2.0.0"))
    assert install_bundled(ed, target) == []  # retiré par l'utilisateur : respecté


def test_catalog(client, monkeypatch, tmp_path):
    import hashlib
    import json

    from sandik.api import extensions

    archive = _zip("demo", "1.0.0")
    catalog = {"modules": [
        {"id": "demo", "name": "Démo", "version": "1.0.0", "file": "demo-1.0.0.zip",
         "sha256": hashlib.sha256(archive).hexdigest()},
        {"id": "prive", "name": "Privé", "version": "1.0.0", "file": "prive.zip", "editions": ["batipilot"]},
    ]}

    def fake_download(url, limit):
        return json.dumps(catalog).encode() if url.endswith("catalog.json") else archive

    monkeypatch.setattr(extensions, "_download", fake_download)
    items = client.get("/api/modules-admin/catalog").json()["modules"]
    assert [i["id"] for i in items] == ["demo"]  # module d'une autre édition masqué
    assert items[0]["download"].endswith("/dist/demo-1.0.0.zip")
    r = client.post("/api/modules-admin/catalog/demo/install")
    assert r.status_code == 200 and r.json()["restart_required"] is True
    assert client.get("/api/modules-admin/catalog").json()["modules"][0]["installed_version"] == "1.0.0"


def test_generated_lines_and_units_follow_language(client):
    """Lignes produites par l'application (acompte, solde) et unités : dans la langue de l'utilisateur."""
    cl = _client(client)
    q = client.post("/api/documents", json={"type": "quote", "client_id": cl["id"], "lines": LINES}).json()
    client.post(f"/api/documents/{q['id']}/actions/accept")
    dep = client.post(f"/api/documents/{q['id']}/actions/deposit", json={"percent": "30", "lang": "en"}).json()
    assert dep["lines"][0]["label"].startswith(f"Deposit of 30% on quote {q['number']}")
    assert dep["lines"][0]["unit"] == "forfait"  # code enregistré, traduit à l'affichage
    client.post(f"/api/documents/{dep['id']}/actions/issue")
    final = client.post(f"/api/documents/{q['id']}/actions/to_invoice", json={"lang": "tr"}).json()
    labels = [ln["label"] for ln in final["lines"]]
    assert "Faturalanmış avanslar" in labels and any("numaralı avansın düşülmesi" in s for s in labels)

    from sandik.services.pdf import Labels

    assert Labels("en").unit("forfait") == "lump sum" and Labels("kk").unit("u") == "дана"
    assert Labels("fr").unit("forfait") == "forfait" and Labels("en").unit("m²") == "m²"
    assert Labels("en").unit("palette") == "palette"  # unité libre : inchangée
