# Modules sandik

Modules métiers gratuits pour **sandik**, le logiciel libre de devis et factures (ce dossier fait partie du dépôt
sandik). Ils s'installent **en un clic depuis l'application** : *Paramètres → Modules → Catalogue des modules*.

| Module | Pour qui | Ce qu'il apporte |
|---|---|---|
| **btp** — Bâtiment & travaux | maçons, plombiers, électriciens, menuisiers, peintres, entreprises générales | ouvrages à prix composés (fournitures, main-d'œuvre, matériel, coefficient), situations de travaux (avancement cumulé), métrés, retenue de garantie, autoliquidation en sous-traitance (art. 283-2 nonies CGI), mentions décennale et TVA à taux réduit |
| **temps** — Suivi du temps | prestataires, consultants, freelances, dépanneurs | saisie des heures par client et projet, facture brouillon en un clic |
| **stock** — Stock | commerces, artisans qui revendent | quantités, entrées/sorties, inventaire, seuils d'alerte, sortie automatique à l'émission des factures |
| **recurrence** — Factures récurrentes | abonnements, contrats d'entretien, loyers | factures créées chaque semaine/mois/trimestre/année, émises et envoyées par e-mail si souhaité |
| **relances** — Relances des impayés | tout le monde | factures en retard, relances en 3 niveaux (manuelles ou automatiques), indemnité de 40 € pour les professionnels |
| **metiers** — Packs métiers | tout le monde | catalogues prêts à l'emploi pour 15 métiers (80 articles traduits dans les 20 langues), franchise de TVA, exonération formation |
| **modele** — Module modèle | développeurs | exemple commenté de tout ce qu'un module peut faire |

Les modules sont traduits dans les 20 langues de sandik : pages, menus, champs, messages d'erreur, textes
produits (mentions, modèles de relance, libellés des factures). Chaque module range ses textes dans
`i18n/<langue>.json` (`name`, `description`, `ui` pour la page, `server` pour le reste) ; `modules/build.py`
en tire `static/i18n.js` et les noms traduits de `module.toml`. Langue absente : repli sur l'anglais.

## Installer un module

* **Depuis l'application (recommandé)** : *Paramètres → Modules → Catalogue des modules → Installer*, puis *Redémarrer maintenant*.
* **Hors ligne** : télécharger l'archive `.zip` dans `modules/dist/`, puis *Paramètres → Modules → Importer un module*.

Seul un administrateur peut installer un module : un module ajoute du code à l'application. N'installez que des
modules de confiance. Chaque archive du catalogue est vérifiée par son empreinte SHA-256.

## Écrire un module

Copiez `modules/modele` (dans ce dossier), changez l'identifiant (`id` = nom du dossier) et lisez `module.py` : routes d'API,
page avec l'outil `/sdk/module.js` (thème, langue et API de l'application), données (`ctx.store`), réglages
(`ctx.get_config`), champs personnalisés, événements (`document.created`, `document.issued`, `document.paid`,
`document.signed`, `client.saved`…), mentions PDF et tâches de fond. Textes : `ModuleTexts` côté serveur,
`sandik.i18n()` côté page, `ModuleError(message, clé)` pour une erreur traduite (`err_<clé>` dans `ui`),
`sandik.unit()` pour afficher une unité dans la langue de l'utilisateur. Puis :

```bash
python modules/build.py        # archives .zip + modules/dist/catalog.json
pytest -q modules/tests        # tests (après pip install -e ".[dev]")
```

## Licence

Comme sandik : AGPL-3.0-or-later (voir LICENSE à la racine du dépôt) — Copyright (C) 2026 David HARPUTOGLU, aidé par IA — contact : kasparof57@gmail.com.
Les prix des packs métiers sont indicatifs. Les mentions légales proposées (TVA, décennale, autoliquidation,
relances) sont données à titre d'aide : vérifiez-les avec votre expert-comptable. Logiciel fourni sans garantie.
