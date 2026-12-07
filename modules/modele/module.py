# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Module modèle : à copier pour créer un nouveau module sandik.

Il montre tout ce qu'un module peut faire :

1. ajouter des routes d'API (``/api/modules/<id>/...``) ;
2. afficher une page dans l'application, avec une entrée de menu (texte simple ou traduit) ;
3. garder des données sans créer de table (``ctx.store``) et des réglages (``ctx.get_config``) ;
4. ajouter un champ personnalisé aux clients, documents ou articles ;
5. réagir aux événements (création, émission, paiement, signature…) et bloquer une action ;
6. ajouter une mention en bas des PDF ;
7. lancer une tâche répétée en arrière-plan.
"""

from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel

from sandik.modules import Module, ModuleError


class NoteIn(BaseModel):
    text: str


class Modele(Module):
    def setup(self, ctx):
        notes = ctx.store("notes")  # 3. collection d'objets JSON propre au module
        router = APIRouter()

        @router.get("/infos")
        def infos():
            return {"module": self.id, "edition": ctx.edition.name}

        @router.get("/notes")
        def list_notes():
            with ctx.sessionmaker() as db:
                return notes.list(db)

        @router.post("/notes")
        def add_note(data: NoteIn):
            with ctx.sessionmaker() as db:
                return notes.add(db, {"text": data.text})

        ctx.add_router(router)  # 1.

        url = ctx.add_static(Path(__file__).parent / "static")  # 2.
        ctx.add_menu({"fr": "Module modèle", "en": "Template module", "tr": "Şablon modül"}, f"{url}/", icon="module")

        ctx.add_field("client", "modele_note", {"fr": "Note du module modèle", "en": "Template module note"})  # 4.

        def verifier(db, document):  # 5.
            if document.type == "invoice" and (document.title or "").strip().lower() == "test interdit":
                raise ModuleError("Le module modèle refuse ce titre de facture.")

        ctx.on("document.before_issue", verifier)
        ctx.add_pdf_mention(lambda document, db, settings: None)  # 6. renvoyer un texte pour l'ajouter au PDF
        ctx.every(24 * 3600, lambda db: None)  # 7. ex. nettoyage quotidien
