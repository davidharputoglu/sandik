# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
"""Réglages enregistrés en base, avec valeurs par défaut issues de l'édition."""

from __future__ import annotations

import copy
from typing import Any

from sqlalchemy.orm import Session

from ..editions import Edition
from ..models import Setting

LATE_PENALTY = (
    "En cas de retard de paiement : pénalités au taux directeur de la BCE majoré de 10 points, "
    "et indemnité forfaitaire de 40 € pour frais de recouvrement (art. L441-10 du Code de commerce)."
)


CATALOG_URL = "https://raw.githubusercontent.com/davidharputoglu/sandik/main/modules/dist/catalog.json"


def defaults(edition: Edition) -> dict[str, Any]:
    d = edition.defaults
    return {
        "company": {
            "name": "", "legal_form": "", "capital": "", "siren": "", "siret": "", "vat_number": "",
            "rcs": "", "ape": "", "address_line1": "", "address_line2": "", "postal_code": "", "city": "",
            "country": "FR", "email": "", "phone": "", "website": "", "iban": "", "bic": "", "bank_name": "",
            "insurance": "",
        },
        "numbering": copy.deepcopy(edition.numbering),
        "documents": {
            "quote_validity_days": d.get("quote_validity_days", 30),
            "payment_terms_days": d.get("payment_terms_days", 30),
            "payment_terms_text": "Paiement à {jours} jours à compter de la date de facture.",
            "late_penalty_text": LATE_PENALTY,
            "early_payment_text": "Pas d'escompte pour paiement anticipé.",
            "quote_intro": "",
            "quote_footer": "Devis valable jusqu'à la date indiquée. Bon pour accord : date, signature et mention « lu et approuvé ».",
            "invoice_footer": "",
            "default_operation_nature": "services",
            "vat_on_debits": False,
            "deposit_percent": 30,     # acompte proposé par défaut (%)
        },
        "updates": {
            "auto_check": True,        # vérifier les nouvelles versions (toutes les 12 h)
            "auto_install": True,      # installer en silence quand c'est possible (Windows, AppImage, .sh)
            "modules_auto": True,      # mettre à jour les modules depuis le catalogue
            "repo": "",                # dépôt GitHub des versions (vide = celui de l'édition)
            "token": "",               # jeton GitHub en lecture (dépôt privé, ex. BatiPilot)
        },
        "business": {"type": "", "modules_installed": []},  # métier choisi au premier lancement
        "signature": {
            "enabled": True,           # signature en ligne des devis par lien envoyé par e-mail
            "validity_days": 30,       # durée de validité du lien
            "notify_email": "",        # adresse prévenue à chaque signature (vide = adresse d'envoi)
            "ask_quality": True,       # demander la qualité du signataire (gérant, particulier…)
            "consent_text": "",        # texte d'accord personnalisé (vide = texte par défaut)
        },
        "vat": {
            "regime": "normal",  # normal | franchise (micro-entreprise, art. 293 B du CGI)
            "rates": ["20", "10", "5.5", "2.1", "0"],
            "default_rate": "20",
            "franchise_text": "TVA non applicable, art. 293 B du CGI",
        },
        "units": {"list": ["u", "h", "j", "forfait", "lot", "m", "ml", "m²", "m³", "kg", "t", "L"]},
        "setup": {"done": False, "location_done": False},  # assistant de premier lancement
        "network": {
            "public_url": "",          # ex. https://factures.monentreprise.fr (liens envoyés par e-mail)
            "local_name": edition.id,  # nom sur le réseau local : http://<nom>.local:<port>
            "mdns": False,             # annoncer ce nom sur le réseau local
            # DNS dynamique : met à jour l'adresse IP publique (box à IP changeante)
            "dyndns_enabled": False,
            "dyndns_provider": "duckdns",  # duckdns | custom (deSEC, FreeDNS, dynv6…)
            "duckdns_subdomain": "",
            "duckdns_token": "",
            "dyndns_url": "",
            # HTTPS intégré (hors Docker) par Caddy : off | auto (Let's Encrypt) | custom (mes fichiers) | internal
            "https_mode": "off",
            "https_domain": "",        # ex. monentreprise.duckdns.org
            "https_port": 443,         # port HTTPS ouvert vers l'extérieur
            "http_port": 80,           # port HTTP (validation Let's Encrypt, redirection)
            "acme_email": "",          # adresse pour Let's Encrypt (alertes d'expiration)
            "acme_dns": "",            # validation par DNS : "" (HTTP) | duckdns (sans ouvrir le port 80)
            "cert_file": "",           # mode custom : chemin du certificat (PEM)
            "key_file": "",            # mode custom : chemin de la clé privée (PEM)
        },
        "email": {
            "smtp_host": "", "smtp_port": 587, "smtp_security": "starttls",  # starttls | ssl | none
            "smtp_user": "", "smtp_password": "",
            "from_name": "", "from_email": "", "reply_to": "", "bcc_self": False,
            # modèles personnalisés (vides = modèles par défaut de la langue de l'interface)
            "templates": {"quote": {"subject": "", "body": ""}, "invoice": {"subject": "", "body": ""},
                          "credit_note": {"subject": "", "body": ""}, "signature": {"subject": "", "body": ""}},
        },
        "modules": {
            "disabled": [],          # modules installés mais désactivés
            "catalog_url": CATALOG_URL,  # catalogue des modules (dépôt GitHub public)
        },
        "appearance": {
            "theme": "auto",          # thème par défaut : auto | id d'un thème de l'édition | id personnalisé
            "custom_themes": [],      # thèmes créés par l'utilisateur
            "density": "comfortable",  # comfortable | compact
            "document_accent": "",    # couleur des documents imprimés (vide = couleur du thème)
            "show_logo_on_documents": True,
        },
    }


KEYS = {"company", "numbering", "documents", "vat", "units", "appearance", "modules", "setup", "network", "email",
        "signature", "updates", "business"}

#: valeurs secrètes : jamais renvoyées en clair par l'API (remplacées par MASK)
SECRETS = {"network": {"duckdns_token", "dyndns_url"}, "email": {"smtp_password"}, "updates": {"token"}}
MASK = "••••••••"


def masked(key: str, value: dict[str, Any]) -> dict[str, Any]:
    out = dict(value)
    for name in SECRETS.get(key, ()):
        if out.get(name):
            out[name] = MASK
    return out


def without_masks(key: str, data: dict[str, Any]) -> dict[str, Any]:
    """Retire d'une saisie les secrets laissés masqués (le formulaire renvoie le masque inchangé)."""
    return {k: v for k, v in data.items() if not (k in SECRETS.get(key, ()) and isinstance(v, str) and v.startswith("•"))}


def get_setting(db: Session, edition: Edition, key: str) -> dict[str, Any]:
    if key not in KEYS:
        raise KeyError(key)
    value = defaults(edition)[key]
    row = db.get(Setting, key)
    if row and isinstance(row.value, dict):
        # un niveau de fusion pour les sous-dictionnaires (ex. nouveaux modèles d'e-mail)
        value.update({k: ({**value[k], **v} if isinstance(value[k], dict) and isinstance(v, dict) else v)
                      for k, v in row.value.items() if k in value})
    return value


def set_setting(db: Session, edition: Edition, key: str, data: dict[str, Any]) -> dict[str, Any]:
    current = get_setting(db, edition, key)
    current.update({k: v for k, v in data.items() if k in current})
    row = db.get(Setting, key)
    if row is None:
        db.add(Setting(key=key, value=current))
    else:
        row.value = current
    db.commit()
    return current
