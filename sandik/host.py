# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Hôte de l'application : permet de la redémarrer sans quitter le programme.

Utile après l'installation, l'activation ou la suppression d'un module : l'application est
reconstruite (modules rechargés) et le serveur web continue de tourner sur le même port.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

from fastapi import FastAPI

log = logging.getLogger("sandik")


class AppHost:
    def __init__(self, factory: Callable[[], FastAPI]):
        self.factory = factory
        self.app = self._make()
        self._ctx: Any = None
        self._lock = asyncio.Lock()

    def _make(self) -> FastAPI:
        app = self.factory()
        app.state.host = self
        return app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "lifespan":
            await self.app(scope, receive, send)
            return
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                try:
                    await self._start(self.app)
                except Exception as exc:  # pragma: no cover
                    await send({"type": "lifespan.startup.failed", "message": str(exc)})
                    return
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await self._stop()
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def _start(self, app: FastAPI) -> None:
        self._ctx = app.router.lifespan_context(app)
        await self._ctx.__aenter__()

    async def _stop(self) -> None:
        if self._ctx is not None:
            ctx, self._ctx = self._ctx, None
            await ctx.__aexit__(None, None, None)

    async def restart(self) -> None:
        """Reconstruit l'application (réglages, modules) puis remplace l'ancienne."""
        async with self._lock:
            old = self.app
            new = await asyncio.to_thread(self._make)
            await self._stop()
            await self._start(new)
            self.app = new
            try:
                old.state.engine.dispose()
            except Exception:  # pragma: no cover
                pass
            log.info("Application redémarrée")
