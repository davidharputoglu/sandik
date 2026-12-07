# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Emplacement des données et langue (assistant de premier lancement, mode bureau)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import write_config
from ..db import get_db
from ..services import network
from ..services.settings_store import get_setting, set_setting
from .auth import require_admin

router = APIRouter(prefix="/api/system", tags=["system"])


class NetworkIn(BaseModel):
    public_url: str | None = None
    local_name: str | None = None
    mdns: bool | None = None
    dyndns_enabled: bool | None = None
    dyndns_provider: str | None = None
    duckdns_subdomain: str | None = None
    duckdns_token: str | None = None
    dyndns_url: str | None = None
    https_mode: str | None = None
    https_domain: str | None = None
    https_port: int | None = None
    http_port: int | None = None
    acme_email: str | None = None
    acme_dns: str | None = None
    cert_file: str | None = None
    key_file: str | None = None


DYNDNS_KEYS = ("dyndns_enabled", "dyndns_provider", "duckdns_subdomain", "duckdns_token", "dyndns_url")
HTTPS_KEYS = ("https_mode", "https_domain", "https_port", "http_port", "acme_email", "acme_dns", "cert_file", "key_file")


def network_config(app) -> dict:
    """Réglages réseau effectifs : variables d'environnement d'abord, puis Paramètres → Réseau."""
    s = app.state.settings
    with app.state.sessionmaker() as db:
        cfg = get_setting(db, app.state.edition, "network")
    return {
        "public_url": s.public_url or (cfg.get("public_url") or "").rstrip("/"),
        "public_url_locked": bool(s.public_url),
        "local_name": s.local_name or cfg.get("local_name") or app.state.edition.id,
        "local_name_locked": bool(s.local_name),
        "mdns": s.mdns if s.mdns is not None else bool(cfg.get("mdns")),
        "mdns_locked": s.mdns is not None,
        **{k: cfg.get(k) for k in DYNDNS_KEYS + HTTPS_KEYS},
    }


def apply_https(app) -> None:
    """Lance (ou arrête) le relais HTTPS intégré selon Paramètres → Réseau. Jamais sous Docker."""
    if network.in_docker():
        return
    with app.state.sessionmaker() as db:
        cfg = get_setting(db, app.state.edition, "network")
    if cfg.get("https_mode", "off") == "off" and not app.state.https.running:
        return
    app.state.https.start(cfg, app.state.settings.port, app.state.settings.data_dir)


def apply_dyndns(app) -> None:
    with app.state.sessionmaker() as db:
        cfg = get_setting(db, app.state.edition, "network")
    app.state.dyndns.configure(network.dyndns_url(cfg))


def apply_local_name(app) -> None:
    cfg = network_config(app)
    if cfg["mdns"]:
        app.state.announcer.start(cfg["local_name"], app.state.settings.port, app.state.edition.name)
    else:
        app.state.announcer.stop()


def _network_status(app) -> dict:
    s, ann = app.state.settings, app.state.announcer
    cfg = network_config(app)
    lan_open = s.host not in {"127.0.0.1", "localhost", "::1"}
    return {
        **cfg,
        "port": s.port,
        "desktop": s.desktop,
        "docker": network.in_docker(),
        "lan_open": lan_open,
        "addresses": [f"http://{ip}:{s.port}" for ip in network.local_ipv4()] if lan_open else [],
        "this_computer": f"http://127.0.0.1:{s.port}",
        "local_url": f"http://{cfg['local_name']}.local:{s.port}",
        "mdns_available": network.mdns_available(),
        "mdns_active": ann.active,
        "mdns_error": ann.error,
        "duckdns_token": "••••••••" if cfg.get("duckdns_token") else "",  # jamais renvoyé en clair
        "dyndns_url": "(…)" if cfg.get("dyndns_url") else "",
        "dyndns_active": app.state.dyndns.active,
        "dyndns_last_result": app.state.dyndns.last_result,
        "dyndns_last_time": app.state.dyndns.last_time,
        "https": app.state.https.info(),
    }


@router.get("/network")
def get_network(request: Request, _=Depends(require_admin)):
    return _network_status(request.app)


@router.put("/network")
def update_network(data: NetworkIn, request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    values: dict = {}
    if data.public_url is not None:
        url = data.public_url.strip().rstrip("/")
        if not network.validate_public_url(url):
            raise HTTPException(status_code=422, detail={"code": "network.bad_url", "message": "Adresse invalide.",
                                                          "details": [], "params": {}})
        values["public_url"] = url
    if data.local_name is not None:
        name = data.local_name.strip().lower()
        if not network.validate_local_name(name):
            raise HTTPException(status_code=422, detail={"code": "network.bad_name", "message": "Nom invalide.",
                                                          "details": [], "params": {}})
        values["local_name"] = name
    if data.mdns is not None:
        values["mdns"] = data.mdns
    if data.dyndns_enabled is not None:
        values["dyndns_enabled"] = data.dyndns_enabled
    if data.dyndns_provider in {"duckdns", "custom"}:
        values["dyndns_provider"] = data.dyndns_provider
    if data.duckdns_subdomain is not None:
        sub = data.duckdns_subdomain.strip().lower().removesuffix(".duckdns.org")
        if sub and not network.DUCKDNS_NAME.match(sub):
            raise HTTPException(status_code=422, detail={"code": "network.bad_name", "message": "Nom invalide.",
                                                          "details": [], "params": {}})
        values["duckdns_subdomain"] = sub
    # jetons : laissés tels quels si le formulaire renvoie le masque
    if data.duckdns_token is not None and not data.duckdns_token.startswith("•"):
        values["duckdns_token"] = data.duckdns_token.strip()
    if data.dyndns_url is not None and data.dyndns_url != "(…)":
        if data.dyndns_url and not network.validate_public_url(data.dyndns_url.split("?")[0]):
            raise HTTPException(status_code=422, detail={"code": "network.bad_url", "message": "Adresse invalide.",
                                                          "details": [], "params": {}})
        values["dyndns_url"] = data.dyndns_url.strip()
    https_changed = False
    for key in HTTPS_KEYS:
        value = getattr(data, key)
        if value is None:
            continue
        values[key] = value.strip() if isinstance(value, str) else value
        https_changed = True
    if https_changed:
        from ..services.https import check

        if values.get("acme_dns") not in (None, "", "duckdns"):
            values["acme_dns"] = ""
        merged = {**get_setting(db, request.app.state.edition, "network"), **values}
        errors = check(merged)
        if errors:
            raise HTTPException(status_code=422, detail={"code": "https.invalid", "message": "Réglages HTTPS incomplets.",
                                                          "details": errors, "params": {}})
    set_setting(db, request.app.state.edition, "network", values)
    # adresse publique déduite de DuckDNS si elle n'est pas renseignée
    cfg = network_config(request.app)
    if cfg.get("dyndns_enabled") and cfg.get("dyndns_provider") == "duckdns" and cfg.get("duckdns_subdomain") \
            and not cfg["public_url"] and not cfg["public_url_locked"]:
        set_setting(db, request.app.state.edition, "network",
                    {"public_url": f"https://{cfg['duckdns_subdomain']}.duckdns.org"})
    apply_local_name(request.app)  # appliqué tout de suite, sans redémarrage
    apply_dyndns(request.app)
    if https_changed:
        apply_https(request.app)
        cfg = network_config(request.app)
        if cfg.get("https_mode") in ("auto", "custom") and cfg.get("https_domain") and not cfg["public_url_locked"]:
            port = int(cfg.get("https_port") or 443)
            set_setting(db, request.app.state.edition, "network", {
                "public_url": f"https://{cfg['https_domain']}" + ("" if port == 443 else f":{port}")})
    return _network_status(request.app)


class EmailTestIn(BaseModel):
    to: str


@router.post("/email/test")
def email_test(data: EmailTestIn, request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    """Envoie un e-mail de test avec les réglages enregistrés (Paramètres → E-mail)."""
    from ..services import mailer

    cfg = get_setting(db, request.app.state.edition, "email")
    name = request.app.state.edition.name
    try:
        mailer.send(cfg, to=mailer.parse_addresses(data.to), subject=f"{name} — e-mail de test / test email",
                    body=f"Cet e-mail confirme que l'envoi depuis {name} fonctionne.\n"
                         f"This email confirms that sending from {name} works.\n")
    except mailer.MailError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message, "details": [],
                                                     "params": {"error": exc.message}}) from exc
    return {"ok": True}


class LocationIn(BaseModel):
    data_dir: str | None = None
    language: str | None = None


def _folder(request: Request) -> str:
    return request.app.state.settings.config_file.parent.name if request.app.state.settings.config_file else "sandik"


@router.post("/restart")
async def restart(request: Request, _=Depends(require_admin)):
    """Redémarre l'application (après un changement de modules) sans quitter le programme."""
    host = getattr(request.app.state, "host", None)
    if host is None:
        return {"restarted": False, "restart_required": True}
    import asyncio

    async def later() -> None:
        await asyncio.sleep(0.3)
        await host.restart()

    asyncio.get_running_loop().create_task(later())
    return {"restarted": True}


@router.post("/shutdown")
def shutdown(request: Request, _=Depends(require_admin)):
    """Mode bureau uniquement : arrête l'application (bouton « Quitter »)."""
    if not request.app.state.settings.desktop:
        raise HTTPException(status_code=409, detail={"code": "not_desktop", "message": "Mode serveur."})
    import os
    import threading

    threading.Timer(0.4, os._exit, args=(0,)).start()
    return {"ok": True}


@router.get("/location")
def location(request: Request, _=Depends(require_admin)):
    s = request.app.state.settings
    return {"data_dir": str(s.data_dir), "config_file": str(s.config_file or ""), "desktop": s.desktop,
            "can_change": s.desktop and s.database_url.startswith("sqlite"), "language": s.language}


@router.put("/location")
def change_location(data: LocationIn, request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    s = request.app.state.settings
    values: dict[str, str] = {}
    if data.language:
        values["language"] = data.language
    restart = False
    if data.data_dir and Path(data.data_dir).expanduser() != s.data_dir:
        if not (s.desktop and s.database_url.startswith("sqlite")):
            raise HTTPException(status_code=409, detail={"code": "location.not_desktop", "message": "Non disponible."})
        target = Path(data.data_dir).expanduser()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise HTTPException(status_code=422, detail={"code": "location.invalid", "message": str(exc)}) from exc
        set_setting(db, request.app.state.edition, "setup", {"location_done": True})
        src_db = Path(s.database_url.removeprefix("sqlite:///"))
        dst_db = target / src_db.name
        if src_db.is_file() and not dst_db.exists():  # copie cohérente de la base (API de sauvegarde SQLite)
            with sqlite3.connect(src_db) as src, sqlite3.connect(dst_db) as dst:
                src.backup(dst)
        values["data_dir"] = str(target)
        restart = True
    if values:
        write_config(_folder(request), **values)
    return {"restart_required": restart}


# ---------------------------------------------------------------- métier et modules conseillés
BUSINESS_MODULES: dict[str, list[str]] = {
    "btp": ["btp", "relances", "metiers"],
    "artisan": ["temps", "stock", "relances", "metiers"],
    "commerce": ["stock", "relances", "metiers"],
    "services": ["temps", "recurrence", "relances", "metiers"],
    "location": ["recurrence", "relances"],
    "formation": ["temps", "relances", "metiers"],
    "other": ["relances"],
}


class BusinessIn(BaseModel):
    type: str


def install_business_modules(app, wanted: list[str]) -> tuple[list[str], list[str]]:
    """Installe depuis le catalogue les modules d'un métier qui ne sont pas encore là."""
    import hashlib

    from ..modules import install_archive
    from .extensions import MAX_SIZE, _catalog, _download

    class _Req:
        pass

    req = _Req()
    req.app = app
    installed, failed = [], []
    modules_dir = app.state.modules_dir
    todo = [m for m in wanted if not (modules_dir / m / "module.toml").is_file()]
    if not todo:
        return installed, failed
    try:
        with app.state.sessionmaker() as db:
            _, items = _catalog(req, db)
    except HTTPException:  # catalogue injoignable (pas d'Internet) : nouvel essai plus tard
        return installed, todo
    by_id = {i["id"]: i for i in items}
    for module_id in todo:
        item = by_id.get(module_id)
        try:
            if item is None:
                raise ValueError("absent du catalogue")
            data = _download(item["download"], MAX_SIZE)
            if item.get("sha256") and hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise ValueError("empreinte incorrecte")
            install_archive(data, modules_dir, app.state.edition)
            (modules_dir / f".removed-{module_id}").unlink(missing_ok=True)
            installed.append(module_id)
        except Exception:
            failed.append(module_id)
    return installed, failed


@router.get("/business")
def business_choices(request: Request, db: Session = Depends(get_db)):
    ed = request.app.state.edition
    fixed = (ed.extra.get("business") or {}).get("fixed", "")
    current = get_setting(db, ed, "business")
    return {"choices": BUSINESS_MODULES, "fixed": fixed,
            "current": current.get("type") or fixed or request.app.state.settings.business or ""}


@router.post("/business")
def choose_business(data: BusinessIn, request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    """Métier choisi à l'installation : télécharge et installe les modules correspondants."""
    if data.type not in BUSINESS_MODULES:
        raise HTTPException(status_code=422, detail={"code": "validation", "message": "Métier inconnu."})
    wanted = BUSINESS_MODULES[data.type]
    installed, failed = install_business_modules(request.app, wanted)
    set_setting(db, request.app.state.edition, "business", {"type": data.type, "modules_installed": wanted})
    db.commit()
    return {"type": data.type, "modules": wanted, "installed": installed, "failed": failed,
            "restart_required": bool(installed)}


# ---------------------------------------------------------------- mises à jour
@router.get("/updates")
def updates_state(request: Request, _=Depends(require_admin)):
    return request.app.state.updater.public()


@router.post("/updates/check")
def updates_check(request: Request, _=Depends(require_admin)):
    return request.app.state.updater.check()


@router.post("/updates/install")
def updates_install(request: Request, _=Depends(require_admin)):
    try:
        return request.app.state.updater.install()
    except RuntimeError as exc:
        code = str(exc).split(":")[0]
        raise HTTPException(status_code=409, detail={"code": code if code.startswith("updates.") else "updates.failed",
                                                     "message": str(exc), "details": [], "params": {}}) from exc


@router.post("/updates/modules")
async def updates_modules(request: Request, _=Depends(require_admin)):
    import asyncio

    try:
        done = await asyncio.to_thread(request.app.state.updater.update_modules)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "updates.unreachable", "message": str(exc),
                                                     "details": [], "params": {}}) from exc
    return {"updated": done, "restart_required": bool(done)}
