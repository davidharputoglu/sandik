# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Mise à jour automatique de la base de données.

À chaque démarrage :

1. les tables manquantes sont créées (nouvelles fonctions, nouveaux modules) ;
2. les colonnes ajoutées dans une nouvelle version sont ajoutées aux tables existantes,
   avec leur valeur par défaut pour les lignes déjà présentes ;
3. les migrations numérotées (transformations de données) sont appliquées une seule fois.

Avant toute modification d'une base SQLite existante, une copie est faite dans
``<dossier de données>/backups/``. Aucune donnée n'est jamais supprimée.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Callable

from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Connection, Engine

from .db import Base

log = logging.getLogger("sandik.migrations")
SCHEMA_KEY = "_schema"

# (version, description, fonction) — ne jamais modifier une migration publiée : en ajouter une nouvelle.
Migration = tuple[int, str, Callable[[Connection], None]]


def _baseline(conn: Connection) -> None:
    """Version 0.1 : schéma initial."""


def _roles(conn: Connection) -> None:
    """Rôles d'utilisateur : toute valeur inconnue devient « user »."""
    conn.execute(text("UPDATE users SET role = 'user' WHERE role NOT IN ('admin', 'user', 'viewer')"))


MIGRATIONS: list[Migration] = [
    (1, "schéma initial", _baseline),
    (2, "rôles d'utilisateur", _roles),
]
LATEST = MIGRATIONS[-1][0]


def _default_value(column):
    default = column.default
    if default is None:
        return None
    if getattr(default, "is_scalar", False):
        return default.arg
    if getattr(default, "is_callable", False):
        try:
            return default.arg(None)
        except Exception:  # pragma: no cover - valeur par défaut dépendant du contexte
            return None
    return None


def _missing_columns(engine: Engine) -> list[tuple]:
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    missing = []
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            continue
        present = {c["name"] for c in insp.get_columns(table.name)}
        missing += [(table, col) for col in table.columns if col.name not in present]
    return missing


def _read_version(conn: Connection) -> int:
    if "settings" not in inspect(conn).get_table_names():
        return 0
    from .models import Setting

    row = conn.execute(select(Setting.value).where(Setting.key == SCHEMA_KEY)).first()
    if row is None:
        # base existante d'avant les migrations : elle a des tables → version 1 ; sinon neuve
        return 1 if inspect(conn).get_table_names() else 0
    value = row[0]
    if isinstance(value, str):
        value = json.loads(value)
    return int((value or {}).get("version", 0))


def _write_version(conn: Connection, version: int) -> None:
    from .models import Setting

    value = {"version": version, "updated_at": datetime.now().isoformat(timespec="seconds")}
    if conn.execute(select(Setting.key).where(Setting.key == SCHEMA_KEY)).first():
        conn.execute(Setting.__table__.update().where(Setting.key == SCHEMA_KEY).values(value=value))
    else:
        conn.execute(Setting.__table__.insert().values(key=SCHEMA_KEY, value=value))


def backup_sqlite(engine: Engine, backup_dir: Path, reason: str = "maj") -> Path | None:
    """Copie cohérente d'une base SQLite (API de sauvegarde de SQLite)."""
    if engine.url.get_backend_name() != "sqlite" or not engine.url.database:
        return None
    source = Path(engine.url.database)
    if not source.is_file() or source.stat().st_size == 0:
        return None
    import sqlite3

    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"{source.stem}-{reason}-{datetime.now():%Y%m%d-%H%M%S}.db"
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
    return target


def upgrade(engine: Engine, backup_dir: Path | None = None) -> dict:
    """Met la base au niveau de l'application. Renvoie ce qui a été fait."""
    had_tables = bool(inspect(engine).get_table_names())
    missing = _missing_columns(engine)
    with engine.connect() as conn:
        version = _read_version(conn)
    pending = [m for m in MIGRATIONS if m[0] > version]
    report = {"from": version, "to": LATEST, "columns": [], "migrations": [], "backup": None}

    if had_tables and (missing or (pending and version > 0)) and backup_dir is not None:
        saved = backup_sqlite(engine, backup_dir)
        report["backup"] = str(saved) if saved else None

    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for table, col in missing:
            col_type = col.type.compile(dialect=engine.dialect)
            conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {col_type}'))
            value = _default_value(col)
            if value is not None:
                conn.execute(table.update().values({col.name: value}))
            report["columns"].append(f"{table.name}.{col.name}")
            log.info("Colonne ajoutée : %s.%s", table.name, col.name)
        for number, description, func in pending:
            if version > 0 or number > 1:
                func(conn)
            report["migrations"].append(number)
            log.info("Migration %s appliquée : %s", number, description)
        if pending or version == 0:
            _write_version(conn, LATEST)
    return report
