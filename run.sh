#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -f .env ]]; then
  cp .env.example .env
  chmod 600 .env
  printf '%s\n' 'Se ha creado .env. Edita tus credenciales y arranca de nuevo.'
  exit 0
fi
exec python3 app.py
