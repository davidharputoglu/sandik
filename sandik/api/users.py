# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Utilisateurs : administrateurs, utilisateurs et comptes en lecture seule."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AuthSession, User
from ..schemas import UserIn
from .auth import hash_password, require_admin

router = APIRouter(prefix="/api/users", tags=["users"])


def _error(code: str, message: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message, "details": [], "params": {}})


def _out(user: User) -> dict:
    return {
        "id": user.id, "name": user.name, "email": user.email, "role": user.role, "active": user.active,
        "language": user.language or "",
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def _active_admins(db: Session, exclude: int | None = None) -> int:
    q = select(func.count(User.id)).where(User.role == "admin", User.active.is_(True))
    if exclude is not None:
        q = q.where(User.id != exclude)
    return db.scalar(q) or 0


def _check_email(db: Session, email: str, user_id: int | None = None) -> str:
    email = email.strip().lower()
    other = db.scalar(select(User).where(User.email == email))
    if other is not None and other.id != user_id:
        raise _error("users.email_taken", "Cette adresse e-mail est déjà utilisée.")
    return email


@router.get("")
def list_users(db: Session = Depends(get_db), _=Depends(require_admin)):
    return [_out(u) for u in db.scalars(select(User).order_by(User.name, User.email))]


@router.post("", status_code=201)
def create_user(data: UserIn, db: Session = Depends(get_db), _=Depends(require_admin)):
    if not data.password:
        raise _error("users.password_required", "Un mot de passe d'au moins 8 caractères est demandé.")
    user = User(name=data.name, email=_check_email(db, data.email), role=data.role, active=data.active,
                password_hash=hash_password(data.password))
    db.add(user)
    db.commit()
    return _out(user)


@router.put("/{user_id}")
def update_user(user_id: int, data: UserIn, db: Session = Depends(get_db), me: User | None = Depends(require_admin)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Utilisateur introuvable."})
    losing_admin = user.role == "admin" and user.active and (data.role != "admin" or not data.active)
    if losing_admin and _active_admins(db, exclude=user.id) == 0:
        raise _error("users.last_admin", "Il faut garder au moins un administrateur actif.")
    if me is not None and me.id == user.id and not data.active:
        raise _error("users.self_disable", "Vous ne pouvez pas désactiver votre propre compte.")
    user.name, user.email, user.role, user.active = data.name, _check_email(db, data.email, user.id), data.role, data.active
    if data.password:
        user.password_hash = hash_password(data.password)
    if data.password or not data.active:
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))  # déconnexion partout
    db.commit()
    return _out(user)


@router.delete("/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), me: User | None = Depends(require_admin)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Utilisateur introuvable."})
    if me is not None and me.id == user.id:
        raise _error("users.self_delete", "Vous ne pouvez pas supprimer votre propre compte.")
    if user.role == "admin" and user.active and _active_admins(db, exclude=user.id) == 0:
        raise _error("users.last_admin", "Il faut garder au moins un administrateur actif.")
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    db.delete(user)
    db.commit()
    return {"ok": True}
