# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Envoi d'e-mails par le serveur SMTP de l'entreprise (devis, factures, avoirs, e-mail de test)."""

from __future__ import annotations

import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any

ADDRESS = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


class MailError(Exception):
    """Échec d'envoi : ``code`` traduit par l'interface, ``message`` = détail technique."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message or code


def parse_addresses(value: str | list[str] | None) -> list[str]:
    items = value if isinstance(value, list) else re.split(r"[,;\s]+", value or "")
    out = [x.strip() for x in items if x and x.strip()]
    bad = [x for x in out if not ADDRESS.match(x)]
    if bad:
        raise MailError("email.bad_address", ", ".join(bad))
    return out


def configured(cfg: dict[str, Any]) -> bool:
    return bool(cfg.get("smtp_host") and cfg.get("from_email"))


def send(cfg: dict[str, Any], *, to: list[str], subject: str, body: str, cc: list[str] | None = None,
         attachments: list[tuple[str, bytes, str]] | None = None) -> str:
    """Envoie l'e-mail ; renvoie son identifiant (Message-ID). Lève MailError en cas d'échec."""
    if not configured(cfg):
        raise MailError("email.not_configured")
    if not to:
        raise MailError("email.no_recipient")
    sender = cfg["from_email"].strip()
    msg = EmailMessage()
    msg["From"] = formataddr((cfg.get("from_name") or "", sender))
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    if cfg.get("reply_to"):
        msg["Reply-To"] = cfg["reply_to"]
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    msg.set_content(body)
    for name, data, mime in attachments or []:
        maintype, _, subtype = mime.partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=name)
    recipients = list(dict.fromkeys(to + (cc or []) + ([sender] if cfg.get("bcc_self") else [])))

    host, port = cfg["smtp_host"].strip(), int(cfg.get("smtp_port") or 587)
    security = cfg.get("smtp_security") or "starttls"
    context = ssl.create_default_context()
    try:
        if security == "ssl":
            server: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=20)
        with server:
            server.ehlo()
            if security == "starttls":
                server.starttls(context=context)
                server.ehlo()
            if cfg.get("smtp_user"):
                server.login(cfg["smtp_user"], cfg.get("smtp_password") or "")
            server.send_message(msg, from_addr=sender, to_addrs=recipients)
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError("email.auth_failed", str(exc)) from exc
    except (OSError, smtplib.SMTPException) as exc:
        raise MailError("email.failed", str(exc) or exc.__class__.__name__) from exc
    return msg["Message-ID"]
