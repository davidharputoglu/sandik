# Composants tiers / Third-party notices

sandik (© 2026 David HARPUTOGLU, AGPL-3.0-or-later) utilise les composants libres suivants.
Chacun reste sous sa propre licence ; leurs textes complets sont dans le dossier [`licenses/`](licenses/)
et dans les paquets eux-mêmes.

## Serveur (Python)

| Composant | Licence | Auteurs | Site |
|---|---|---|---|
| FastAPI | MIT | Sebastián Ramírez | https://github.com/fastapi/fastapi |
| Starlette | BSD-3-Clause | Encode OSS Ltd. | https://github.com/encode/starlette |
| Uvicorn | BSD-3-Clause | Encode OSS Ltd. | https://github.com/encode/uvicorn |
| SQLAlchemy | MIT | SQLAlchemy authors and contributors | https://www.sqlalchemy.org |
| Pydantic / pydantic-core | MIT | Pydantic Services Inc. and contributors | https://github.com/pydantic/pydantic |
| platformdirs | MIT | platformdirs contributors | https://github.com/tox-dev/platformdirs |
| AnyIO | MIT | Alex Grönholm | https://github.com/agronholm/anyio |
| h11 | MIT | Nathaniel J. Smith | https://github.com/python-hyper/h11 |
| Click | BSD-3-Clause | Pallets | https://github.com/pallets/click |
| idna | BSD-3-Clause | Kim Davies | https://github.com/kjd/idna |
| typing_extensions | PSF-2.0 | Python Software Foundation | https://github.com/python/typing_extensions |
| annotated-types / annotated-doc | MIT | their authors | https://pypi.org/project/annotated-types/ |
| psycopg (optionnel, PostgreSQL) | LGPL-3.0 | The Psycopg Team | https://www.psycopg.org |
| ReportLab (PDF) | BSD | ReportLab Inc. | https://www.reportlab.com |
| factur-x (Factur-X) | BSD | Alexis de Lattre (Akretion) | https://github.com/akretion/factur-x |
| pypdf | BSD-3-Clause | pypdf contributors | https://github.com/py-pdf/pypdf |
| lxml | BSD-3-Clause | lxml contributors | https://lxml.de |
| Pillow | MIT-CMU (HPND) | Jeffrey A. Clark and contributors | https://python-pillow.org |
| python-stdnum | LGPL-2.1-or-later | Arthur de Jong | https://arthurdejong.org/python-stdnum |
| iso4217 | Public Domain | Hong Minhee | https://github.com/dahlia/iso4217 |
| requests | Apache-2.0 | Kenneth Reitz, Python Software Foundation | https://requests.readthedocs.io |
| charset-normalizer | MIT | Ahmed Tahri | https://github.com/jawah/charset_normalizer |
| zeroconf (optionnel, nom .local) | LGPL-2.1-or-later | Paul Scott-Murphy, William McVey, J. Nick Koston et contributeurs | https://github.com/python-zeroconf/python-zeroconf |
| ifaddr (avec zeroconf) | MIT | Stefan C. Mueller | https://github.com/ifaddr/ifaddr |
| tomli (Python < 3.11) | MIT | Taneli Hukkinen | https://github.com/hukkin/tomli |
| arabic-reshaper (PDF en arabe / ouïghour) | MIT | Abdullah Diab | https://github.com/mpcabd/python-arabic-reshaper |
| python-bidi (PDF en arabe / ouïghour) | LGPL-3.0-or-later | Meir Kriheli | https://github.com/MeirKriheli/python-bidi |
| DejaVu Sans (police des PDF en arabe / ouïghour) | Bitstream Vera (modifications DejaVu : domaine public) | Bitstream, Inc., DejaVu authors | https://dejavu-fonts.github.io |

## Interface (navigateur)

| Composant | Licence | Auteurs | Site |
|---|---|---|---|
| Svelte | MIT | Svelte contributors | https://svelte.dev |
| Vite (outil de compilation) | MIT | VoidZero Inc. and Vite contributors | https://vite.dev |
| Inter (police) | OFL-1.1 | The Inter Project Authors (Rasmus Andersson) | https://rsms.me/inter/ |
| Montserrat (police) | OFL-1.1 | The Montserrat Project Authors (Julieta Ulanovsky) | https://github.com/JulietaUla/Montserrat |
| Noto Sans Arabic (police) | OFL-1.1 | Google LLC / The Noto Project Authors | https://notofonts.github.io |
| Fontsource (empaquetage des polices) | MIT | Fontsource contributors | https://fontsource.org |

Les polices intégrées aux PDF (Inter, Montserrat — dossier `sandik/fonts/`, licences `OFL-Inter.txt` et
`OFL-Montserrat.txt`) et celles de l'interface sont distribuées sous la **SIL Open Font License 1.1** ([`licenses/OFL-1.1.txt`](licenses/OFL-1.1.txt)) :
elles peuvent être utilisées, intégrées et redistribuées avec le logiciel, mais pas vendues seules.
La police DejaVu Sans (PDF en arabe et en ouïghour) est distribuée sous la licence Bitstream Vera, dont le texte
accompagne les fichiers ([`sandik/fonts/LICENSE-DejaVu.txt`](sandik/fonts/LICENSE-DejaVu.txt)) ; mêmes conditions.

## Relais HTTPS intégré (installateurs Windows et Linux)

| Composant | Licence | Auteurs | Site |
|---|---|---|---|
| Caddy (programme séparé, lancé par l'application) | Apache-2.0 | Matthew Holt and The Caddy Authors | https://caddyserver.com |
| caddy-dns/duckdns et libdns (module DNS de Caddy) | MIT | Caddy DNS / libdns contributors | https://github.com/caddy-dns/duckdns |

Caddy est livré tel quel (non modifié, compilé avec xcaddy), dans le sous-dossier `caddy/` de l'application ;
le texte de sa licence est dans `licenses/Apache-2.0.txt`.

## Icônes et visuels

- Icônes de l'interface : dessinées pour sandik (© David HARPUTOGLU, AGPL-3.0-or-later).
- Logo et icône sandik : © David HARPUTOGLU, tous droits réservés (voir [NOTICE.md](NOTICE.md)).
