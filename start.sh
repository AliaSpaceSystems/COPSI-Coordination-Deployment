#!/usr/bin/env bash
#
# Starts the services defined in docker-compose.yml.
# Uses "docker compose" (v2 plugin) if available, otherwise "docker-compose" (v1).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE_FILE="${SCRIPT_DIR}/docker-compose.yml"

detect_compose() {
    if docker compose version >/dev/null 2>&1; then
        COMPOSE=(docker compose)
    elif command -v docker-compose >/dev/null 2>&1; then
        COMPOSE=(docker-compose)
    else
        echo "Error: neither 'docker compose' nor 'docker-compose' is installed." >&2
        exit 1
    fi
    echo "Using: ${COMPOSE[*]} ($("${COMPOSE[@]}" version --short 2>/dev/null || "${COMPOSE[@]}" version | head -n1))"
}

if [[ ! -f "${SCRIPT_DIR}/.env" ]]; then
    echo "Error: .env file not found. Run ./install.sh <version> first." >&2
    exit 1
fi

detect_compose
cd "$SCRIPT_DIR"
"${COMPOSE[@]}" -f "$COMPOSE_FILE" up -d "$@"
"${COMPOSE[@]}" -f "$COMPOSE_FILE" ps
