#!/bin/sh
set -eu

INTERVAL="${BACKUP_INTERVAL_SECONDS:-86400}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
BACKUP_DIR="/backups"

mkdir -p "$BACKUP_DIR"
echo "[backup] started; interval=${INTERVAL}s retention=${RETENTION_DAYS}d"

while true; do
    TS="$(date -u +%Y%m%dT%H%M%SZ)"
    FILE="${BACKUP_DIR}/${POSTGRES_DB}_${TS}.dump"

    echo "[backup] creating ${FILE}"

    if pg_dump         -h "${POSTGRES_HOST}"         -U "${POSTGRES_USER}"         -d "${POSTGRES_DB}"         -Fc         -f "${FILE}"; then

        echo "[backup] success: ${FILE}"

        find "${BACKUP_DIR}"             -type f             -name "*.dump"             -mtime +"${RETENTION_DAYS}"             -delete
    else
        echo "[backup] FAILED"
        rm -f "${FILE}"
    fi

    sleep "${INTERVAL}"
done
