# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Gestion des modules : liste, import d'une archive .zip, activation, suppression."""

from __future__ import annotations

import shutil

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User
from ..modules import MODULE_ID, install_archive
from ..services.settings_store import get_setting, set_setting
from .auth import require_admin, require_user  # noqa: F401 (require_admin réexporté)

router = APIRouter(prefix="/api/modules-admin", tags=["modules"])
MAX_SIZE = 20 * 1024 * 1024


def _error(code: str, message: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, "details": [], "params": {}})


@router.get("")
def list_modules(request: Request, _=Depends(require_user)):
    ctx = request.app.state.modules
    loaded = [{**m, "active": True} for m in ctx.describe()]
    skipped = [{**m, "active": False, "menu": []} for m in ctx.skipped]
    pending = []
    known = {m["id"] for m in loaded + skipped}
    for folder in sorted(request.app.state.modules_dir.iterdir()):
        if folder.is_dir() and not folder.name.startswith(".") and folder.name not in known:
            pending.append({"id": folder.name, "name": folder.name, "origin": "imported", "active": False,
                            "reason": "restart", "menu": []})
    return {"modules": loaded + skipped + pending}


@router.post("/import")
async def import_module(request: Request, _=Depends(require_admin)):
    data = await request.body()
    if not data:
        raise _error("module_import.empty", "Fichier vide.")
    if len(data) > MAX_SIZE:
        raise _error("module_import.too_big", "Archive trop volumineuse (20 Mo maximum).")
    try:
        info = install_archive(data, request.app.state.modules_dir, request.app.state.edition)
    except ValueError as exc:
        raise _error(str(exc), "Archive de module invalide.") from exc
    (request.app.state.modules_dir / f".removed-{info['id']}").unlink(missing_ok=True)
    return {**info, "restart_required": True}


@router.post("/{module_id}/toggle")
def toggle_module(module_id: str, request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    ed = request.app.state.edition
    cfg = get_setting(db, ed, "modules")
    disabled = set(cfg.get("disabled", []))
    disabled.symmetric_difference_update({module_id})
    set_setting(db, ed, "modules", {"disabled": sorted(disabled)})
    return {"disabled": module_id in disabled, "restart_required": True}


@router.delete("/{module_id}")
def delete_module(module_id: str, request: Request, _=Depends(require_admin)):
    if not MODULE_ID.match(module_id):
        raise HTTPException(status_code=404)
    folder = request.app.state.modules_dir / module_id
    if not folder.is_dir():
        raise _error("module_import.not_imported", "Seuls les modules importés peuvent être supprimés ici.", 409)
    shutil.rmtree(folder)
    # un module fourni avec l'édition ne doit pas être réinstallé au prochain démarrage
    (request.app.state.modules_dir / f".removed-{module_id}").write_text("", encoding="utf-8")
    return {"deleted": True, "restart_required": True}


# ---------------------------------------------------------------- catalogue en ligne (dépôt GitHub)
def _download(url: str, limit: int) -> bytes:
    import urllib.request

    if not url.startswith("https://"):
        raise _error("catalog.bad_url", "Adresse du catalogue invalide (https:// obligatoire).")
    req = urllib.request.Request(url, headers={"User-Agent": "sandik"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 (https vérifié ci-dessus)
            data = resp.read(limit + 1)
    except Exception as exc:
        raise _error("catalog.unreachable", f"Catalogue injoignable : {exc}", 502) from exc
    if len(data) > limit:
        raise _error("module_import.too_big", "Archive trop volumineuse (20 Mo maximum).")
    return data


def _catalog(request: Request, db: Session) -> tuple[str, list[dict]]:
    import json

    url = (get_setting(db, request.app.state.edition, "modules").get("catalog_url") or "").strip()
    if not url:
        raise _error("catalog.not_configured", "Aucun catalogue configuré.")
    try:
        data = json.loads(_download(url, 2 * 1024 * 1024).decode("utf-8"))
    except ValueError as exc:
        raise _error("catalog.invalid", "Catalogue illisible.") from exc
    items = data.get("modules", []) if isinstance(data, dict) else []
    base = url.rsplit("/", 1)[0] + "/"
    ed = request.app.state.edition.id
    out = []
    for item in items:
        if not isinstance(item, dict) or not MODULE_ID.match(str(item.get("id", ""))):
            continue
        if item.get("editions") and ed not in item["editions"]:
            continue
        file = str(item.get("url") or item.get("file") or "")
        item["download"] = file if file.startswith("https://") else base + file.lstrip("/")
        out.append(item)
    return url, out


@router.get("/catalog")
def catalog(request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    from ..editions import tomllib

    url, items = _catalog(request, db)
    for item in items:
        manifest = request.app.state.modules_dir / item["id"] / "module.toml"
        installed = ""
        if manifest.is_file():
            installed = tomllib.loads(manifest.read_text(encoding="utf-8")).get("module", {}).get("version", "")
        item["installed_version"] = installed
    return {"url": url, "modules": items}


@router.post("/catalog/{module_id}/install")
def catalog_install(module_id: str, request: Request, db: Session = Depends(get_db), _=Depends(require_admin)):
    import hashlib

    _, items = _catalog(request, db)
    item = next((i for i in items if i["id"] == module_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Module absent du catalogue."})
    data = _download(item["download"], MAX_SIZE)
    if item.get("sha256") and hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise _error("catalog.checksum", "Archive corrompue (empreinte SHA-256 différente).")
    try:
        info = install_archive(data, request.app.state.modules_dir, request.app.state.edition)
    except ValueError as exc:
        raise _error(str(exc), "Archive de module invalide.") from exc
    (request.app.state.modules_dir / f".removed-{module_id}").unlink(missing_ok=True)
    return {**info, "restart_required": True}
