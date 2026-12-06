# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""HTTPS intégré hors Docker, grâce à Caddy (https://caddyserver.com, licence Apache 2.0).

Les installateurs Windows et Linux fournissent le programme ``caddy`` à côté de l'application
(compilé avec le module DNS DuckDNS). L'application le lance comme relais sécurisé :

* ``auto``     : certificat Let's Encrypt gratuit et renouvelé tout seul pour un nom de domaine
                 (ex. monentreprise.duckdns.org). Validation par le port 80 ouvert sur la box,
                 ou par DNS DuckDNS (aucun port 80 à ouvrir, port HTTPS au choix, ex. 5761) ;
* ``custom``   : vos propres fichiers de certificat (PEM) ;
* ``internal`` : certificat local (réseau de l'entreprise) ; les navigateurs affichent un avertissement
                 tant que l'autorité locale n'est pas installée sur les postes.

Sous Docker, utilisez plutôt docker-compose.https.yml / docker-compose.duckdns.yml.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

log = logging.getLogger("sandik.https")
MODES = ("off", "auto", "custom", "internal")


def find_caddy() -> Path | None:
    """Programme caddy : variable SANDIK_CADDY, dossier de l'application, puis le PATH."""
    exe = "caddy.exe" if os.name == "nt" else "caddy"
    candidates = []
    if os.environ.get("SANDIK_CADDY"):
        candidates.append(Path(os.environ["SANDIK_CADDY"]))
    if getattr(sys, "frozen", False):
        app_dir = Path(sys.executable).resolve().parent
        candidates += [app_dir / "caddy" / exe, app_dir / exe, app_dir / "_internal" / "caddy" / exe]
    candidates.append(Path(__file__).resolve().parent.parent / "bin" / exe)
    for path in candidates:
        if path.is_file():
            return path
    found = shutil.which("caddy")
    return Path(found) if found else None


def _quote(value: str) -> str:
    return '"' + str(value).replace("\\", "/").replace('"', "") + '"'


def caddyfile(cfg: dict, upstream_port: int, storage: Path) -> str:
    """Configuration Caddy correspondant aux réglages réseau."""
    mode = cfg.get("https_mode", "off")
    domain = (cfg.get("https_domain") or "").strip().lower()
    https_port = int(cfg.get("https_port") or 443)
    http_port = int(cfg.get("http_port") or 80)
    glob = ["\tadmin off", f"\thttp_port {http_port}", f"\thttps_port {https_port}",
            f"\tstorage file_system {{\n\t\troot {_quote(storage)}\n\t}}"]
    if mode == "auto" and cfg.get("acme_email"):
        glob.append(f"\temail {cfg['acme_email'].strip()}")
    if mode == "internal":
        glob.append("\tskip_install_trust")
    if mode != "auto" or cfg.get("acme_dns"):
        glob.append("\tauto_https disable_redirects")  # pas besoin du port 80
    if mode == "internal" and not domain:
        site = f"https://:{https_port}"
        tls = "\ttls internal {\n\t\ton_demand\n\t}"
    else:
        site = f"{domain}:{https_port}" if https_port != 443 else domain
        if mode == "custom":
            tls = f"\ttls {_quote(cfg.get('cert_file', ''))} {_quote(cfg.get('key_file', ''))}"
        elif mode == "internal":
            tls = "\ttls internal"
        elif cfg.get("acme_dns") == "duckdns":
            tls = f"\ttls {{\n\t\tdns duckdns {cfg.get('duckdns_token', '').strip()}\n\t}}"
        else:
            tls = ""
    body = [tls] if tls else []
    body += ["\tencode gzip", f"\treverse_proxy 127.0.0.1:{upstream_port}"]
    return "{\n" + "\n".join(glob) + "\n}\n\n" + site + " {\n" + "\n".join(body) + "\n}\n"


def check(cfg: dict) -> list[str]:
    """Erreurs de saisie (codes traduits par l'interface)."""
    mode = cfg.get("https_mode", "off")
    errors: list[str] = []
    if mode not in MODES:
        return ["https.bad_mode"]
    if mode == "off":
        return errors
    domain = (cfg.get("https_domain") or "").strip()
    if mode in ("auto", "custom") and not domain:
        errors.append("https.domain_required")
    for key, default in (("https_port", 443), ("http_port", 80)):
        try:
            if not 1 <= int(cfg.get(key) or default) <= 65535:
                errors.append("https.bad_port")
        except (TypeError, ValueError):
            errors.append("https.bad_port")
    if mode == "custom":
        for key in ("cert_file", "key_file"):
            if not cfg.get(key) or not Path(cfg[key]).is_file():
                errors.append(f"https.{key}_missing")
    if mode == "auto" and cfg.get("acme_dns") == "duckdns" and not cfg.get("duckdns_token"):
        errors.append("https.duckdns_token_required")
    return sorted(set(errors))


class HttpsProxy:
    """Processus Caddy lancé et surveillé par l'application."""

    def __init__(self) -> None:
        self.proc: subprocess.Popen | None = None
        self.output: deque[str] = deque(maxlen=40)
        self.mode = "off"
        self.url = ""
        self.error = ""
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def info(self) -> dict:
        caddy = find_caddy()
        return {
            "available": caddy is not None, "program": str(caddy) if caddy else "", "running": self.running,
            "mode": self.mode, "url": self.url if self.running else "", "error": self.error,
            "log": list(self.output)[-12:],
        }

    def stop(self) -> None:
        with self._lock:
            proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:  # pragma: no cover
                proc.kill()

    def start(self, cfg: dict, upstream_port: int, data_dir: Path) -> None:
        self.stop()
        self.mode, self.error, self.url = cfg.get("https_mode", "off"), "", ""
        self.output.clear()
        if self.mode == "off":
            return
        errors = check(cfg)
        if errors:
            self.error = ", ".join(errors)
            return
        caddy = find_caddy()
        if caddy is None:
            self.error = "https.caddy_missing"
            return
        folder = data_dir / "caddy"
        folder.mkdir(parents=True, exist_ok=True)
        conf = folder / "Caddyfile"
        conf.write_text(caddyfile(cfg, upstream_port, folder / "storage"), encoding="utf-8")
        env = {**os.environ, "XDG_DATA_HOME": str(folder / "data"), "XDG_CONFIG_HOME": str(folder / "config"),
               "HOME": os.environ.get("HOME") or str(folder)}
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen([str(caddy), "run", "--config", str(conf), "--adapter", "caddyfile"],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, cwd=str(folder),
                                    text=True, encoding="utf-8", errors="replace", creationflags=flags)
        except OSError as exc:
            self.error = f"https.start_failed: {exc}"
            return
        with self._lock:
            self.proc = proc
        domain = (cfg.get("https_domain") or "").strip()
        port = int(cfg.get("https_port") or 443)
        host = domain or "<adresse-du-serveur>"
        self.url = f"https://{host}" + ("" if port == 443 else f":{port}")
        threading.Thread(target=self._read, args=(proc,), name="sandik-caddy", daemon=True).start()

    def _read(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout or []:
            line = line.strip()
            if line:
                self.output.append(line[:400])
                if '"level":"error"' in line and not self.error:
                    self.error = "https.caddy_error"
        code = proc.wait()
        if self.proc is proc and code not in (0, None):
            self.error = self.error or f"https.exited:{code}"
            log.warning("Caddy s'est arrêté (code %s)", code)
