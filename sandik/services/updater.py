# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Mises à jour automatiques de l'application et des modules.

L'application lit la dernière version publiée sur GitHub (``[updates] repo`` de edition.toml). Si elle est
plus récente, elle télécharge le fichier qui correspond à son installation, vérifie son empreinte SHA-256
(fournie par GitHub) puis l'installe :

* Windows (installateur .exe) : installation silencieuse, réglages conservés, redémarrage ;
* Linux AppImage : le fichier est remplacé puis relancé ;
* Linux, installateur .sh (environnement Python) : mise à jour du paquet puis redémarrage ;
* .deb / .rpm, Docker, installation manuelle : la mise à jour est signalée (droits administrateur
  nécessaires, ou Watchtower pour Docker).

Les modules installés depuis le catalogue sont aussi mis à jour (puis l'application redémarre).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .. import __version__

log = logging.getLogger("sandik.updater")
API = "https://api.github.com/repos/{repo}/releases/latest"
CHECK_EVERY = 12 * 3600
SILENT_METHODS = {"windows", "appimage", "pip"}


def version_tuple(value: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", str(value or "0").split("+")[0].split("-")[0])
    return tuple(int(n) for n in nums[:4]) or (0,)


def is_newer(latest: str, current: str) -> bool:
    return version_tuple(latest) > version_tuple(current)


def install_method() -> str:
    """Type d'installation : windows | appimage | pip | package | docker | manual."""
    from .network import in_docker

    if in_docker():
        return "docker"
    if os.environ.get("APPIMAGE"):
        return "appimage"
    if getattr(sys, "frozen", False):
        if os.name == "nt":
            exe_dir = Path(sys.executable).resolve().parent
            return "windows" if any(exe_dir.glob("unins*.exe")) else "manual"
        return "package"  # .deb / .rpm (dossier /opt)
    # installateur .sh : environnement Python dédié avec install.env à côté
    prefix = Path(sys.prefix)
    if (prefix.parent / "install.env").is_file() and os.access(prefix, os.W_OK):
        return "pip"
    return "manual"


def machine() -> str:
    m = platform.machine().lower()
    return {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64"}.get(m, m)


def pick_asset(assets: list[dict], method: str, edition_id: str) -> dict | None:
    """Fichier de la version adapté à cette installation."""
    names = {a["name"]: a for a in assets}

    def first(pattern: str) -> dict | None:
        rx = re.compile(pattern, re.I)
        return next((a for n, a in names.items() if rx.search(n)), None)

    eid = re.escape(edition_id)
    if method == "windows":
        return first(rf"^{eid}-.*windows-x64-setup\.exe$")
    if method == "appimage":
        return first(rf"^{eid}-.*-{machine()}\.AppImage$")
    if method == "pip":
        return first(rf"^{eid}-[\d.]+-py3-none-any\.whl$")
    if method == "package":
        if Path("/etc/debian_version").exists():
            arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(machine(), machine())
            return first(rf"^{eid}_.*_{arch}\.deb$")
        return first(rf"^{eid}-.*\.{machine()}\.rpm$")
    return None


class Updater:
    """Vérifie et installe les mises à jour ; une tâche de fond le fait toutes les 12 heures."""

    def __init__(self, app) -> None:
        self.app = app
        self.state: dict[str, Any] = {"current": __version__, "method": install_method(), "checked_at": None,
                                      "latest": None, "available": False, "error": "", "installing": False,
                                      "modules_updated": []}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ réglages
    def config(self) -> dict:
        from .settings_store import get_setting

        with self.app.state.sessionmaker() as db:
            return get_setting(db, self.app.state.edition, "updates")

    def repo(self, cfg: dict | None = None) -> str:
        cfg = cfg or self.config()
        default = (self.app.state.edition.extra.get("updates") or {}).get("repo", "")
        return (cfg.get("repo") or default or "").strip()

    # ------------------------------------------------------------------ réseau
    def _get(self, url: str, token: str = "", accept: str = "application/vnd.github+json", limit: int = 0) -> bytes:
        headers = {"User-Agent": f"sandik/{__version__}", "Accept": accept}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as resp:  # noqa: S310
            return resp.read(limit + 1) if limit else resp.read()

    def check(self) -> dict:
        cfg = self.config()
        repo = self.repo(cfg)
        self.state.update(checked_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), error="")
        if not repo:
            vendor = (self.app.state.edition.extra.get("updates") or {}).get("vendor")
            self.state.update(error="updates.vendor" if vendor else "updates.no_repo", available=False)
            return self.public()
        try:
            data = json.loads(self._get(API.format(repo=repo), cfg.get("token", "")))
        except urllib.error.HTTPError as exc:
            # 404 : aucune version publiée (ou dépôt privé sans jeton)
            self.state.update(error="updates.no_release" if exc.code == 404 else f"updates.unreachable: {exc}",
                              available=False)
            return self.public()
        except Exception as exc:
            self.state.update(error=f"updates.unreachable: {exc}", available=False)
            return self.public()
        tag = str(data.get("tag_name") or "").lstrip("v")
        asset = pick_asset(data.get("assets") or [], self.state["method"], self.app.state.edition.id)
        self.state.update(
            latest={"version": tag, "name": data.get("name") or tag, "notes": (data.get("body") or "")[:6000],
                    "url": data.get("html_url"), "published_at": data.get("published_at"),
                    "asset": {k: asset.get(k) for k in ("name", "size", "digest", "browser_download_url", "url")}
                    if asset else None,
                    # paquets Python de la version (cœur sandik + édition) pour les installations .sh
                    "wheels": [{k: a.get(k) for k in ("name", "digest", "browser_download_url", "url")}
                               for a in data.get("assets") or [] if str(a.get("name", "")).endswith(".whl")]},
            available=is_newer(tag, __version__),
        )
        return self.public()

    def public(self) -> dict:
        out = {k: v for k, v in self.state.items()}
        out["silent"] = self.state["method"] in SILENT_METHODS
        return out

    # ------------------------------------------------------------------ installation
    def download(self, asset: dict, token: str = "") -> Path:
        url = asset["browser_download_url"]
        accept = "application/octet-stream"
        if token and asset.get("url"):  # dépôt privé : téléchargement par l'API
            url = asset["url"]
        data = self._get(url, token, accept=accept)
        digest = (asset.get("digest") or "").removeprefix("sha256:")
        if digest and hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError("updates.checksum")
        folder = Path(tempfile.mkdtemp(prefix="sandik-update-"))
        path = folder / asset["name"]
        path.write_bytes(data)
        return path

    def install(self) -> dict:
        """Télécharge et installe la version disponible (si la méthode le permet)."""
        latest = self.state.get("latest") or {}
        asset = latest.get("asset")
        method = self.state["method"]
        if not self.state.get("available"):
            raise RuntimeError("updates.nothing")
        if method not in SILENT_METHODS:
            raise RuntimeError(f"updates.manual_{method}")
        if not asset:
            raise RuntimeError("updates.nothing")
        self.state["installing"] = True
        try:
            token = self.config().get("token", "")
            path = self.download(asset, token)
            if method == "pip":  # toutes les roues de la version (ex. sandik + batipilot)
                others = [self.download(w, token) for w in latest.get("wheels") or [] if w["name"] != asset["name"]]
                self._install_pip(path, others)
            else:
                getattr(self, f"_install_{method}")(path)
        except Exception as exc:
            self.state.update(installing=False, error=str(exc))
            raise
        return self.public()

    def _install_windows(self, setup: Path) -> None:
        """Installateur Inno Setup en mode silencieux ; il garde dossier, mode, port et données."""
        args = [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CLOSEAPPLICATIONS"]
        if self.app.state.settings.desktop:
            args.append("/RELAUNCH=1")  # relance la fenêtre de l'application après la mise à jour
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(args, creationflags=flags, close_fds=True)  # noqa: S603
        self._exit_soon()

    def _install_appimage(self, image: Path) -> None:
        target = Path(os.environ["APPIMAGE"])
        tmp = target.with_name(target.name + ".new")
        tmp.write_bytes(image.read_bytes())
        tmp.chmod(0o755)
        os.replace(tmp, target)
        self._restart([str(target), *sys.argv[1:]])

    def _install_pip(self, wheel: Path, others: list[Path] | None = None) -> None:
        wheels = [str(w) for w in (others or [])] + [str(wheel)]
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--upgrade", "--no-deps", *wheels],
                       check=True, timeout=600)
        # dépendances éventuellement nouvelles
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *wheels], check=False, timeout=900)
        self._restart([sys.executable, "-m", "sandik", *sys.argv[1:]])

    def _restart(self, argv: list[str]) -> None:
        def later() -> None:
            time.sleep(1.5)
            log.info("Redémarrage après mise à jour : %s", " ".join(argv))
            if os.environ.get("INVOCATION_ID"):  # service systemd : il relance l'application
                os._exit(75)
            os.execv(argv[0], argv)  # noqa: S606

        threading.Thread(target=later, daemon=True).start()

    def _exit_soon(self) -> None:
        def later() -> None:
            time.sleep(2)
            os._exit(0)

        threading.Thread(target=later, daemon=True).start()

    # ------------------------------------------------------------------ modules
    def update_modules(self) -> list[str]:
        """Met à jour les modules installés depuis le catalogue (versions plus récentes)."""
        from ..api.extensions import MAX_SIZE, _catalog, _download
        from ..editions import tomllib
        from ..modules import install_archive

        done: list[str] = []

        class _Req:  # _catalog attend un objet « request »
            app = self.app

        with self.app.state.sessionmaker() as db:
            _, items = _catalog(_Req(), db)
        modules_dir = self.app.state.modules_dir
        for item in items:
            manifest = modules_dir / item["id"] / "module.toml"
            if not manifest.is_file():
                continue
            current = tomllib.loads(manifest.read_text(encoding="utf-8")).get("module", {}).get("version", "0")
            if not is_newer(item.get("version", "0"), current):
                continue
            data = _download(item["download"], MAX_SIZE)
            if item.get("sha256") and hashlib.sha256(data).hexdigest() != item["sha256"]:
                log.warning("Module %s : empreinte incorrecte, mise à jour ignorée", item["id"])
                continue
            install_archive(data, modules_dir, self.app.state.edition)
            done.append(f"{item['id']} {item.get('version')}")
            log.info("Module mis à jour : %s %s", item["id"], item.get("version"))
        self.state["modules_updated"] = done
        return done

    def install_missing_business_modules(self) -> list[str]:
        """Modules du métier pas encore installés (ex. pas d'Internet au premier lancement)."""
        from ..api.system import install_business_modules
        from .settings_store import get_setting

        with self.app.state.sessionmaker() as db:
            wanted = get_setting(db, self.app.state.edition, "business").get("modules_installed") or []
        modules_dir = self.app.state.modules_dir
        wanted = [m for m in wanted if not (modules_dir / f".removed-{m}").exists()]
        installed, _ = install_business_modules(self.app, wanted)
        return installed

    # ------------------------------------------------------------------ tâche de fond
    def run_once(self) -> None:
        cfg = self.config()
        if not cfg.get("auto_check", True):
            return
        if cfg.get("modules_auto", True):
            try:
                changed = self.update_modules() + self.install_missing_business_modules()
                if changed:
                    self._restart_app()
            except Exception as exc:
                log.info("Mise à jour des modules impossible : %s", exc)
        self.check()
        if self.state["available"] and cfg.get("auto_install", True) and self.state["method"] in SILENT_METHODS:
            try:
                self.install()
            except Exception as exc:
                log.warning("Mise à jour automatique impossible : %s", exc)

    def _restart_app(self) -> None:
        host = getattr(self.app.state, "host", None)
        if host is None:
            return
        import asyncio

        loop = getattr(self.app.state, "loop", None)
        if loop is not None:
            asyncio.run_coroutine_threadsafe(host.restart(), loop)

    def start(self) -> None:
        if self._thread is not None or os.environ.get("SANDIK_NO_UPDATE"):
            return

        def loop() -> None:
            if self._stop.wait(90):  # laisser l'application démarrer
                return
            while True:
                try:
                    self.run_once()
                except Exception:
                    log.exception("Vérification des mises à jour en erreur")
                if self._stop.wait(CHECK_EVERY):
                    return

        self._thread = threading.Thread(target=loop, name="sandik-updater", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
