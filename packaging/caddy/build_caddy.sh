#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David HARPUTOGLU <kasparof57@gmail.com>
# Compile Caddy (relais HTTPS intégré, licence Apache 2.0) avec le module DNS DuckDNS,
# pour Windows x64, Linux x64, Linux ARM64 et Linux ARMv7 (Raspberry Pi 3).
# Usage : packaging/caddy/build_caddy.sh <dossier de sortie>
set -euo pipefail
OUT="${1:-dist/caddy}"; mkdir -p "$OUT"
go install github.com/caddyserver/xcaddy/cmd/xcaddy@v0.4.7
XCADDY="$(go env GOPATH)/bin/xcaddy"
TARGETS="windows/amd64 linux/amd64 linux/arm64 linux/arm"

build() { # $1 = version de Caddy, $2.. = options --with
  local version="$1"; shift
  for t in $TARGETS; do
    local os="${t%/*}" arch="${t#*/}" name
    name="caddy-$os-$arch"; [[ "$arch" == arm ]] && name="caddy-linux-armv7"; [[ "$os" == windows ]] && name="$name.exe"
    echo "== $name ($version $*)"
    GOOS="$os" GOARCH="$arch" GOARM=7 CGO_ENABLED=0 "$XCADDY" build "$version" "$@" --output "$OUT/$name" || return 1
  done
}

# Le module DuckDNS suit Caddy 2.10 : on essaie les versions compatibles, puis Caddy seul en dernier recours
build v2.10.2 --with github.com/caddy-dns/duckdns \
  || build v2.10.0 --with github.com/caddy-dns/duckdns \
  || { echo "::warning::Caddy compilé sans le module DuckDNS (validation HTTP seulement)"; build v2.10.2; }
ls -la "$OUT"
"$OUT/caddy-linux-amd64" list-modules 2>/dev/null | grep -i duckdns || true
