# SPDX-License-Identifier: AGPL-3.0-or-later
"""Application sandik de test avec tous les modules du dépôt installés depuis leurs archives."""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SENT: list = []


class FakeSMTP:
    def __init__(self, host, port, timeout=None, context=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ehlo(self):
        pass

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        pass

    def send_message(self, msg, **kw):
        SENT.append(msg)


EMAIL = {"smtp_host": "smtp.exemple.fr", "smtp_port": 587, "smtp_security": "starttls", "smtp_user": "moi",
         "smtp_password": "secret", "from_name": "Atelier", "from_email": "contact@atelier.fr"}


@pytest.fixture(scope="session")
def archives():
    import build

    build.build()
    return sorted((ROOT / "dist").glob("*.zip"))


@pytest.fixture()
def client(tmp_path, archives, monkeypatch):
    from sandik.app import create_app
    from sandik.config import load_settings
    from sandik.editions import load_edition
    from sandik.modules import install_archive
    from sandik.services import mailer

    SENT.clear()
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    modules = tmp_path / "modules"
    modules.mkdir()
    for archive in archives:
        install_archive(archive.read_bytes(), modules, load_edition("sandik"))
    with TestClient(create_app(load_settings(data_dir=tmp_path, auth=False))) as c:
        c.put("/api/settings/company", json={"name": "Atelier Démo", "siren": "123456789", "address_line1": "1 rue A",
                                             "postal_code": "57000", "city": "Metz", "email": "contact@atelier.fr"})
        yield c


@pytest.fixture()
def customer(client):
    return client.post("/api/clients", json={"name": "Client SARL", "siren": "987654321", "email": "client@exemple.fr",
                                             "address_line1": "2 rue X", "postal_code": "57070", "city": "Metz"}).json()
