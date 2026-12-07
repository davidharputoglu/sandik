# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Système de modules.

Un module ajoute des fonctions sans toucher au cœur : routes d'API, entrées de menu,
pages, champs personnalisés et réactions aux événements (ex. avant l'émission d'une facture).

Un module se déclare dans le ``pyproject.toml`` de son paquet :

    [project.entry-points."sandik.modules"]
    mon_module = "mon_paquet.module:MonModule"

Un module peut aussi être *importé* depuis l'application (Paramètres → Modules) :
c'est une archive ``.zip`` contenant un fichier ``module.toml`` et son code Python.
Il est installé dans ``<dossier de données>/modules/<id>/`` et chargé au démarrage.

    module.toml
    -----------
    [module]
    id = "mon-module"            # lettres minuscules, chiffres, tirets
    name = "Mon module"
    version = "1.0.0"
    description = "..."
    entry = "module:MonModule"   # fichier module.py, classe MonModule
    editions = ["sandik"]        # facultatif : éditions autorisées
    categories = ["btp"]         # facultatif : métiers concernés

Les modules privés (BatiPilot) vivent dans leur propre dépôt et ne sont jamais publiés.
"""

from __future__ import annotations

import importlib.util
import inspect
import io
import json
import logging
import re
import shutil
import sys
import zipfile
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles

from .editions import Edition, tomllib

log = logging.getLogger("sandik.modules")

EVENTS = {
    "document.created",
    "document.updated",
    "document.before_issue",  # lever ModuleError pour bloquer l'émission
    "document.issued",
    "document.paid",
    "document.signed",        # devis signé en ligne par le client
    "client.saved",
}


class ModuleError(Exception):
    """Erreur métier levée par un module.

    ``key`` (facultatif) désigne le texte traduit ``err_<key>`` du dictionnaire de la page du module ;
    les autres paramètres remplacent ses variables. Le message (français) sert aux journaux et à l'API.
    """

    def __init__(self, message: str, key: str | None = None, **params: Any):
        super().__init__(message)
        self.key = key
        self.params = {k: str(v) for k, v in params.items()}


class ModuleTexts:
    """Traductions d'un module : fichiers ``i18n/<langue>.json`` à côté de ``module.toml``.

    Chaque fichier contient ``name``, ``description``, ``ui`` (textes de la page, publiés dans
    ``static/i18n.js`` par ``modules/build.py``) et ``server`` (menus, champs, textes générés).
    """

    def __init__(self, folder: Path | str):
        self.langs: dict[str, dict[str, Any]] = {}
        for path in sorted((Path(folder) / "i18n").glob("*.json")):
            try:
                self.langs[path.stem] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):  # pragma: no cover - fichier abîmé : on garde les autres langues
                log.warning("Traductions illisibles : %s", path)

    def label(self, key: str) -> dict[str, str]:
        """{langue: texte} pour un menu ou un champ (l'application choisit la langue affichée)."""
        return {lang: d["server"][key] for lang, d in self.langs.items() if key in d.get("server", {})}

    def get(self, key: str, lang: str | None = None, **params: Any) -> Any:
        """Texte (ou structure) dans la langue demandée, à défaut en anglais puis en français."""
        for code in (lang, "en", "fr"):
            server = self.langs.get(code or "", {}).get("server", {})
            if key in server:
                value = server[key]
                return value.format(**params) if params and isinstance(value, str) else value
        return key

    def names(self) -> dict[str, str]:
        return {lang: d["name"] for lang, d in self.langs.items() if d.get("name")}

    def descriptions(self) -> dict[str, str]:
        return {lang: d["description"] for lang, d in self.langs.items() if d.get("description")}


@dataclass
class MenuEntry:
    module: str
    label: Any  # texte, ou {"fr": ..., "en": ..., "tr": ...}
    path: str
    icon: str = "puzzle"


@dataclass
class FieldSpec:
    entity: str
    key: str
    label: Any  # texte, ou {"fr": ..., "en": ..., "tr": ...}
    type: str = "text"
    options: list[str] = field(default_factory=list)
    required: bool = False
    show_on_pdf: bool = False
    source: str = ""


class Module:
    """Classe de base d'un module."""

    id: str = ""
    name: str = ""
    description: str = ""
    #: nom et description dans d'autres langues : {"en": ..., "tr": ...}
    names: dict[str, str] = {}
    descriptions: dict[str, str] = {}
    version: str = "0.1.0"
    #: éditions où le module est autorisé (None = toutes). BatiPilot : ["batipilot"].
    editions: list[str] | None = None
    #: métiers concernés (btp, commerce, services, ...), pour le catalogue
    categories: list[str] = []
    #: "installed" (paquet Python) ou "imported" (archive importée depuis l'application)
    origin: str = "installed"

    def setup(self, ctx: "ModuleContext") -> None:  # pragma: no cover - à surcharger
        pass


class ModuleStore:
    """Collection d'objets JSON propre à un module (table ``module_records``).

    ``store = ctx.store("entrees")`` puis, avec une session ``db`` :
    ``store.add(db, {...})``, ``store.list(db)``, ``store.get(db, id)``, ``store.update(db, id, {...})``,
    ``store.delete(db, id)``. Chaque objet renvoyé contient sa clé ``id``.
    """

    def __init__(self, module: str, collection: str):
        self.module, self.collection = module, collection

    def _query(self):
        from sqlalchemy import select

        from .models import ModuleRecord

        return select(ModuleRecord).where(ModuleRecord.module == self.module,
                                          ModuleRecord.collection == self.collection)

    @staticmethod
    def _out(rec) -> dict[str, Any]:
        return {**(rec.data or {}), "id": rec.id}

    def _row(self, db, record_id: int):
        from .models import ModuleRecord

        rec = db.get(ModuleRecord, record_id)
        if rec is None or rec.module != self.module or rec.collection != self.collection:
            return None
        return rec

    def list(self, db, where: Callable[[dict], bool] | None = None) -> list[dict[str, Any]]:
        from .models import ModuleRecord

        items = [self._out(r) for r in db.scalars(self._query().order_by(ModuleRecord.id))]
        return [i for i in items if where(i)] if where else items

    def get(self, db, record_id: int) -> dict[str, Any] | None:
        rec = self._row(db, record_id)
        return self._out(rec) if rec else None

    def add(self, db, data: dict[str, Any]) -> dict[str, Any]:
        from .models import ModuleRecord

        rec = ModuleRecord(module=self.module, collection=self.collection,
                           data={k: v for k, v in data.items() if k != "id"})
        db.add(rec)
        db.commit()
        return self._out(rec)

    def update(self, db, record_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        rec = self._row(db, record_id)
        if rec is None:
            return None
        rec.data = {**(rec.data or {}), **{k: v for k, v in data.items() if k != "id"}}
        db.commit()
        return self._out(rec)

    def delete(self, db, record_id: int) -> bool:
        rec = self._row(db, record_id)
        if rec is None:
            return False
        db.delete(rec)
        db.commit()
        return True


class ModuleScope:
    """Contexte remis à ``Module.setup`` : celui de l'application, lié au module.

    Les réglages et données (``store``, ``get_config``, ``set_config``) restent ceux du module même
    quand ils sont appelés plus tard, depuis une route, un événement ou une tâche de fond.
    """

    def __init__(self, ctx: "ModuleContext", module: "Module"):
        self._ctx, self._module = ctx, module

    def __getattr__(self, name: str) -> Any:
        return getattr(self._ctx, name)

    @property
    def module_id(self) -> str:
        return self._module.id

    def store(self, collection: str) -> "ModuleStore":
        return ModuleStore(self._module.id, collection)

    def get_config(self, db, module_id: str | None = None) -> dict[str, Any]:
        return self._ctx.get_config(db, module_id or self._module.id)

    def set_config(self, db, data: dict[str, Any], module_id: str | None = None) -> dict[str, Any]:
        return self._ctx.set_config(db, data, module_id or self._module.id)


class ModuleContext:
    def __init__(self, app: FastAPI, edition: Edition):
        self.app = app
        self.edition = edition
        self.menu: list[MenuEntry] = []
        self.fields: list[FieldSpec] = []
        self.hooks: dict[str, list[Callable[..., Any]]] = defaultdict(list)
        self.pdf_mentions: list[tuple[str, Callable[..., Any]]] = []
        self.jobs: list[tuple[str, int, Callable[..., Any]]] = []
        self.loaded: list[Module] = []
        self.skipped: list[dict[str, Any]] = []
        self._current: Module | None = None
        self._stop = None

    # --- accès aux données -------------------------------------------------------
    @property
    def sessionmaker(self):
        """Fabrique de sessions de base de données : ``with ctx.sessionmaker() as db: ...``"""
        return self.app.state.sessionmaker

    @property
    def data_dir(self) -> Path:
        return self.app.state.settings.data_dir

    def store(self, collection: str) -> ModuleStore:
        """Collection d'objets JSON du module en cours (voir :class:`ModuleStore`)."""
        return ModuleStore(self._current.id, collection)

    def get_config(self, db, module_id: str | None = None) -> dict[str, Any]:
        """Réglages du module (dictionnaire libre, enregistré dans la base)."""
        from .models import Setting

        row = db.get(Setting, f"module:{module_id or self._current.id}")
        return dict(row.value) if row and isinstance(row.value, dict) else {}

    def set_config(self, db, data: dict[str, Any], module_id: str | None = None) -> dict[str, Any]:
        from .models import Setting

        key = f"module:{module_id or self._current.id}"
        row = db.get(Setting, key)
        if row is None:
            db.add(Setting(key=key, value=dict(data)))
        else:
            row.value = {**(row.value or {}), **data}
        db.commit()
        return self.get_config(db, key.split(":", 1)[1])

    # --- API offerte aux modules -------------------------------------------------
    def add_router(self, router: APIRouter) -> None:
        """Routes servies sous /api/modules/<id>/..."""
        from .api.auth import require_user  # import tardif (évite les cycles)
        from fastapi import Depends

        self.app.include_router(
            router, prefix=f"/api/modules/{self._current.id}", dependencies=[Depends(require_user)]
        )

    def add_static(self, directory: str | Path) -> str:
        """Fichiers statiques (pages HTML, JS, images) servis sous /modules/<id>/."""
        url = f"/modules/{self._current.id}"
        self.app.mount(url, StaticFiles(directory=str(directory), html=True), name=f"module-{self._current.id}")
        return url

    def add_menu(self, label: Any, path: str, icon: str = "puzzle") -> None:
        """Entrée de menu. ``path`` : page statique du module (ouverte dans l'application)."""
        self.menu.append(MenuEntry(module=self._current.id, label=label, path=path, icon=icon))

    def add_field(self, entity: str, key: str, label: Any, type: str = "text", **kw: Any) -> None:
        self.fields.append(FieldSpec(entity=entity, key=key, label=label, type=type, source=self._current.id, **kw))

    def on(self, event: str, func: Callable[..., Any]) -> None:
        if event not in EVENTS:
            raise ValueError(f"Événement inconnu : {event}")
        self.hooks[event].append(func)

    def add_pdf_mention(self, func: Callable[..., Any]) -> None:
        """Mention ajoutée en bas des PDF. ``func(document, db, settings)`` renvoie un texte ou None.

        Si la fonction accepte un paramètre ``lang``, elle reçoit la langue du PDF.
        """
        self.pdf_mentions.append((self._current.id, func))

    def every(self, seconds: int, func: Callable[..., Any]) -> None:
        """Tâche répétée en arrière-plan (ex. factures récurrentes). ``func(db)`` reçoit une session."""
        self.jobs.append((self._current.id, max(60, int(seconds)), func))

    # --- utilisé par le cœur -----------------------------------------------------
    def emit(self, event: str, **kwargs: Any) -> None:
        for func in self.hooks.get(event, []):
            func(**kwargs)

    def mentions(self, document, db, settings: dict[str, Any], lang: str | None = None) -> list[str]:
        out: list[str] = []
        for module_id, func in self.pdf_mentions:
            try:
                try:
                    wants_lang = "lang" in inspect.signature(func).parameters
                except (TypeError, ValueError):  # pragma: no cover
                    wants_lang = False
                text = func(document, db, settings, lang=lang) if wants_lang else func(document, db, settings)
            except Exception:
                log.exception("Module %s : mention PDF impossible", module_id)
                continue
            if text:
                out.append(str(text))
        return out

    def run_jobs_once(self) -> None:
        for module_id, _seconds, func in self.jobs:
            try:
                with self.sessionmaker() as db:
                    func(db)
            except Exception:
                log.exception("Module %s : tâche en arrière-plan en erreur", module_id)

    def start_jobs(self) -> None:
        if not self.jobs or self._stop is not None:
            return
        import threading
        import time

        self._stop = threading.Event()
        last: dict[int, float] = {}

        def loop() -> None:
            while not self._stop.wait(30 if last else 5):
                now = time.monotonic()
                for i, (module_id, seconds, func) in enumerate(self.jobs):
                    if now - last.get(i, -1e9) < seconds:
                        continue
                    last[i] = now
                    try:
                        with self.sessionmaker() as db:
                            func(db)
                    except Exception:
                        log.exception("Module %s : tâche en arrière-plan en erreur", module_id)

        threading.Thread(target=loop, name="sandik-module-jobs", daemon=True).start()

    def stop_jobs(self) -> None:
        if self._stop is not None:
            self._stop.set()
            self._stop = None

    def describe(self) -> list[dict[str, Any]]:
        return [
            {
                "id": m.id,
                "name": m.name,
                "description": m.description,
                "names": dict(getattr(m, "names", {}) or {}),
                "descriptions": dict(getattr(m, "descriptions", {}) or {}),
                "version": m.version,
                "categories": list(m.categories),
                "origin": m.origin,
                "menu": [asdict(e) for e in self.menu if e.module == m.id],
            }
            for m in self.loaded
        ]


MODULE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}$")


def _imported_modules(modules_dir: Path) -> list[Module]:
    found: list[Module] = []
    if not modules_dir.is_dir():
        return found
    for folder in sorted(p for p in modules_dir.iterdir() if (p / "module.toml").is_file()):
        try:
            meta = tomllib.loads((folder / "module.toml").read_text(encoding="utf-8")).get("module", {})
            file_name, _, class_name = meta.get("entry", "module:Module").partition(":")
            spec = importlib.util.spec_from_file_location(
                f"sandik_ext_{folder.name.replace('-', '_')}", folder / f"{file_name}.py",
                submodule_search_locations=[str(folder)],
            )
            py = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = py
            spec.loader.exec_module(py)
            module: Module = getattr(py, class_name or "Module")()
            module.id = meta.get("id", folder.name)
            module.name = meta.get("name", module.name or module.id)
            module.version = meta.get("version", module.version)
            module.description = meta.get("description", module.description)
            module.names = meta.get("names", {})
            module.descriptions = meta.get("descriptions", {})
            module.editions = meta.get("editions", module.editions)
            module.categories = meta.get("categories", module.categories)
            module.origin = "imported"
            module.directory = folder
            found.append(module)
        except Exception:
            log.exception("Module importé %s impossible à charger", folder.name)
    return found


def _installed_modules() -> list[Module]:
    found: list[Module] = []
    for ep in sorted(entry_points(group="sandik.modules"), key=lambda e: e.name):
        try:
            target = ep.load()
            module: Module = target() if isinstance(target, type) else target
            module.id = module.id or ep.name
            found.append(module)
        except Exception:
            log.exception("Module %s impossible à charger", ep.name)
    return found


def install_archive(data: bytes, modules_dir: Path, edition: Edition) -> dict[str, Any]:
    """Installe une archive .zip de module. Renvoie ses informations. Lève ValueError si invalide."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("module_import.invalid_zip") from exc
    names = [n for n in archive.namelist() if not n.endswith("/")]
    manifest = next((n for n in names if n.rsplit("/", 1)[-1] == "module.toml" and n.count("/") <= 1), None)
    if manifest is None:
        raise ValueError("module_import.no_manifest")
    prefix = manifest[: -len("module.toml")]
    meta = tomllib.loads(archive.read(manifest).decode("utf-8")).get("module", {})
    module_id = str(meta.get("id", ""))
    if not MODULE_ID.match(module_id):
        raise ValueError("module_import.bad_id")
    editions = meta.get("editions")
    if editions and edition.id not in editions:
        raise ValueError("module_import.wrong_edition")
    target = modules_dir / module_id
    tmp = modules_dir / f".{module_id}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    for name in names:
        if not name.startswith(prefix):
            continue
        rel = Path(name[len(prefix):])
        if rel.is_absolute() or ".." in rel.parts:
            shutil.rmtree(tmp, ignore_errors=True)
            raise ValueError("module_import.unsafe_path")
        dest = tmp / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(archive.read(name))
    shutil.rmtree(target, ignore_errors=True)
    tmp.rename(target)
    return {"id": module_id, "name": meta.get("name", module_id), "version": meta.get("version", "")}


def _version_tuple(value: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", str(value or "0")))


def install_bundled(edition: Edition, modules_dir: Path) -> list[str]:
    """Installe (ou met à jour) les modules fournis avec l'édition : ``<édition>/modules/*.zip``."""
    done: list[str] = []
    folder = edition.directory / "modules"
    if not folder.is_dir():
        return done
    for archive in sorted(folder.glob("*.zip")):
        try:
            with zipfile.ZipFile(archive) as zf:
                manifest = next(n for n in zf.namelist() if n.rsplit("/", 1)[-1] == "module.toml" and n.count("/") <= 1)
                meta = tomllib.loads(zf.read(manifest).decode("utf-8")).get("module", {})
            target = modules_dir / str(meta.get("id", ""))
            if (modules_dir / f".removed-{meta.get('id')}").exists():
                continue  # retiré volontairement par l'utilisateur
            current = {}
            if (target / "module.toml").is_file():
                current = tomllib.loads((target / "module.toml").read_text(encoding="utf-8")).get("module", {})
            if current and _version_tuple(current.get("version")) >= _version_tuple(meta.get("version")):
                continue
            install_archive(archive.read_bytes(), modules_dir, edition)
            done.append(str(meta.get("id")))
            log.info("Module fourni installé : %s %s", meta.get("id"), meta.get("version"))
        except Exception:
            log.exception("Module fourni %s impossible à installer", archive.name)
    return done


def load_modules(app: FastAPI, edition: Edition, modules_dir: Path | None = None,
                 disabled: list[str] | None = None) -> ModuleContext:
    ctx = ModuleContext(app, edition)
    disabled = set(disabled or [])
    imported = _imported_modules(modules_dir) if modules_dir else []
    imported_ids = {m.id for m in imported}
    candidates = [m for m in _installed_modules() if m.id not in imported_ids] + imported
    for module in candidates:
        reason = None
        if module.editions is not None and edition.id not in module.editions:
            continue  # module d'une autre édition : invisible
        if not edition.module_allowed(module.id):
            reason = "edition"
        elif module.id in disabled:
            reason = "disabled"
        if reason:
            ctx.skipped.append({"id": module.id, "name": module.name or module.id, "version": module.version,
                                "description": module.description, "origin": module.origin, "reason": reason,
                                "names": dict(getattr(module, "names", {}) or {}),
                                "descriptions": dict(getattr(module, "descriptions", {}) or {})})
            continue
        ctx._current = module
        try:
            module.setup(ModuleScope(ctx, module))
            ctx.loaded.append(module)
            log.info("Module chargé : %s", module.id)
        except Exception:
            log.exception("Module %s : erreur au démarrage", module.id)
        finally:
            ctx._current = None
    return ctx
