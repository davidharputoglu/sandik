# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Mises à jour automatiques et métier choisi au premier lancement."""

import hashlib
import io
import json
import zipfile

import pytest

from sandik.services import updater as up

ASSETS = [{"name": n, "browser_download_url": f"https://example.org/{n}", "digest": "", "size": 1} for n in (
    "sandik-0.2.0-windows-x64-setup.exe", "sandik-0.2.0-x86_64.AppImage", "sandik-0.2.0-aarch64.AppImage",
    "sandik_0.2.0_amd64.deb", "sandik-0.2.0.x86_64.rpm", "sandik-0.2.0-py3-none-any.whl", "sandik-0.2.0-linux.sh",
    "caddy-linux-amd64")]


def test_versions():
    assert up.is_newer("0.2.0", "0.1.0") and up.is_newer("v1.0", "0.9.9") and not up.is_newer("0.1.0", "0.1.0")
    assert not up.is_newer("0.1.0", "0.1.1")


def test_pick_asset(monkeypatch):
    monkeypatch.setattr(up, "machine", lambda: "x86_64")
    assert up.pick_asset(ASSETS, "windows", "sandik")["name"].endswith("setup.exe")
    assert up.pick_asset(ASSETS, "appimage", "sandik")["name"] == "sandik-0.2.0-x86_64.AppImage"
    assert up.pick_asset(ASSETS, "pip", "sandik")["name"].endswith(".whl")
    assert up.pick_asset(ASSETS, "docker", "sandik") is None
    assert up.pick_asset(ASSETS, "windows", "batipilot") is None


def _release(tag="v0.2.0"):
    return json.dumps({"tag_name": tag, "name": f"sandik {tag}", "body": "Nouveautés", "html_url": "https://x",
                       "assets": ASSETS}).encode()


def test_check_and_api(client, monkeypatch):
    upd = client.app.state.updater
    monkeypatch.setattr(upd, "_get", lambda url, token="", accept="", limit=0: _release())
    upd.state["method"] = "windows"
    r = client.post("/api/system/updates/check").json()
    assert r["available"] is True and r["latest"]["version"] == "0.2.0" and r["silent"] is True
    assert r["latest"]["asset"]["name"].endswith("setup.exe")
    monkeypatch.setattr(upd, "_get", lambda url, token="", accept="", limit=0: _release("v0.1.0"))
    assert client.post("/api/system/updates/check").json()["available"] is False
    # Docker : jamais d'installation silencieuse, seulement une information
    monkeypatch.setattr(upd, "_get", lambda url, token="", accept="", limit=0: _release())
    upd.state["method"] = "docker"
    client.post("/api/system/updates/check")
    r = client.post("/api/system/updates/install")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "updates.manual_docker"


def test_download_checks_sha256(client, monkeypatch, tmp_path):
    upd = client.app.state.updater
    data = b"nouvelle version"
    monkeypatch.setattr(upd, "_get", lambda url, token="", accept="", limit=0: data)
    good = {"name": "x.whl", "browser_download_url": "https://e/x.whl", "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
    assert upd.download(good).read_bytes() == data
    with pytest.raises(RuntimeError, match="checksum"):
        upd.download({**good, "digest": "sha256:" + "0" * 64})


def test_token_setting_is_secret(client):
    client.put("/api/settings/updates", json={"token": "github_pat_secret", "auto_install": False})
    s = client.get("/api/settings").json()["updates"]
    assert s["token"] != "github_pat_secret" and s["auto_install"] is False


def _module_zip(module_id: str, version: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{module_id}/module.toml",
                    f'[module]\nid = "{module_id}"\nname = "{module_id}"\nversion = "{version}"\nentry = "module:M"\n')
        zf.writestr(f"{module_id}/module.py", "from sandik.modules import Module\n\nclass M(Module):\n    def setup(self, ctx):\n        pass\n")
    return buf.getvalue()


def _fake_catalog(monkeypatch, versions: dict[str, str]):
    from sandik.api import extensions

    zips = {mid: _module_zip(mid, v) for mid, v in versions.items()}
    catalog = {"modules": [{"id": mid, "name": mid, "version": v, "file": f"{mid}-{v}.zip",
                            "sha256": hashlib.sha256(zips[mid]).hexdigest()} for mid, v in versions.items()]}

    def fake(url, limit):
        if url.endswith("catalog.json"):
            return json.dumps(catalog).encode()
        return zips[url.rsplit("/", 1)[1].split("-")[0]]

    monkeypatch.setattr(extensions, "_download", fake)


def test_business_installs_modules(client, monkeypatch):
    _fake_catalog(monkeypatch, {"btp": "1.0.0", "relances": "1.0.0", "metiers": "1.0.0", "stock": "1.0.0"})
    choices = client.get("/api/system/business").json()
    assert "btp" in choices["choices"] and choices["fixed"] == ""
    r = client.post("/api/system/business", json={"type": "btp"}).json()
    assert sorted(r["installed"]) == ["btp", "metiers", "relances"] and r["restart_required"] is True
    assert client.get("/api/settings").json()["business"]["type"] == "btp"
    assert client.post("/api/system/business", json={"type": "inconnu"}).status_code == 422


def test_business_offline_then_retry(client, monkeypatch):
    from fastapi import HTTPException

    from sandik.api import extensions

    def offline(url, limit):
        raise HTTPException(status_code=502, detail="hors ligne")

    monkeypatch.setattr(extensions, "_download", offline)
    r = client.post("/api/system/business", json={"type": "commerce"}).json()
    assert r["installed"] == [] and sorted(r["failed"]) == ["metiers", "relances", "stock"]
    _fake_catalog(monkeypatch, {"stock": "1.0.0", "relances": "1.0.0", "metiers": "1.0.0"})
    assert sorted(client.app.state.updater.install_missing_business_modules()) == ["metiers", "relances", "stock"]


def test_modules_auto_update(client, monkeypatch):
    client.post("/api/modules-admin/import", content=_module_zip("stock", "1.0.0"))
    _fake_catalog(monkeypatch, {"stock": "1.1.0"})
    r = client.post("/api/system/updates/modules").json()
    assert r["updated"] == ["stock 1.1.0"] and r["restart_required"] is True
    assert client.post("/api/system/updates/modules").json()["updated"] == []
