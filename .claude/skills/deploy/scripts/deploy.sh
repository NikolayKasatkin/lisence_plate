#!/usr/bin/env bash
# Деплой на прод-серверы через git pull + docker compose.
# Креды читаются из .env в корне репозитория (не в git) — сам
# скрипт и SKILL.md их не содержат.
#
# Использование (запускать из любого места, скрипт сам найдёт .env):
#   scripts/deploy.sh selectel   # только specnomer
#   scripts/deploy.sh hip        # всё остальное (+ down specnomer)
#   scripts/deploy.sh all        # оба по очереди, selectel затем hip

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../../.." && pwd)"
ENV_FILE="$REPO_ROOT/.env"

REMOTE_DIR="lisence_plate"

if [ ! -f "$ENV_FILE" ]; then
    echo "Не найден $ENV_FILE" >&2
    exit 1
fi

get_env() {
    grep "^$1=" "$ENV_FILE" | head -1 | cut -d= -f2-
}

ssh_run() {
    local host="$1" user="$2" pass="$3" script="$4"

    SSHPASS="$pass" sshpass -e ssh \
        -o StrictHostKeyChecking=accept-new \
        -o ConnectTimeout=10 \
        "$user@$host" bash -s <<EOF
set -euo pipefail
$script
EOF
}

deploy_selectel() {
    local host user pass

    host="$(get_env selectel_host)"
    user="$(get_env selectel_user)"
    pass="$(get_env selectel_password)"

    echo "== selectel ($host): specnomer =="

    ssh_run "$host" "$user" "$pass" "
cd $REMOTE_DIR
git fetch
git pull
docker compose build specnomer
docker compose up -d specnomer
docker compose ps specnomer
"
}

deploy_hip() {
    local host user pass

    host="$(get_env hip_host)"
    user="$(get_env hip_user)"
    pass="$(get_env hip_password)"

    echo "== hip ($host): всё, кроме specnomer =="

    # docker compose up -d (без указания сервиса) поднимает ВСЕ
    # сервисы из docker-compose.yml, включая specnomer — он там
    # тоже определён, просто на hip его быть не должно (боевой
    # specnomer живёт только на selectel, иначе дублирующиеся
    # уведомления в Telegram). Поэтому сразу после up -d гасим его
    # здесь же.
    ssh_run "$host" "$user" "$pass" "
cd $REMOTE_DIR
git fetch
git pull
docker compose build
docker compose up -d
docker compose stop specnomer
docker compose ps
"
}

case "${1:-}" in
    selectel) deploy_selectel ;;
    hip) deploy_hip ;;
    all)
        deploy_selectel
        deploy_hip
        ;;
    *)
        echo "Usage: $0 {selectel|hip|all}" >&2
        exit 1
        ;;
esac
