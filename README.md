# Telegram + VK Realtime Parser

Docker MVP для мониторинга Telegram-каналов и VK-групп в реальном времени.

## Источники

### Telegram

- `@autonomeraa777`
- `@gosauto`

Telegram читается через Telethon.

### VK

VK читается через **VK Callback API**.

Список групп задаётся только через `.env`:

```env
VK_GROUPS=123456,789012
```

Чтобы удалить группу:

```env
VK_GROUPS=123456
```

После изменения:

```bash
docker compose restart parser
```

Важно: для каждой новой VK-группы один раз нужно настроить Callback API в настройках самой группы и указать наш публичный HTTPS URL.

---

# Архитектура

```text
Telegram channels                 VK groups
      |                               |
      | Telethon                      | VK Callback API
      |                               |
      +---------------+---------------+
                      |
                      v
                   parser
                      |
          +-----------+-----------+
          |                       |
          v                       v
      PostgreSQL             storage/files/
          |
          v
     Telegram Bot
          |
          v
    TARGET_CHAT_ID
```

Контейнеры:

- `parser` — Telethon + VK Callback API + Telegram Bot API
- `postgres` — PostgreSQL 16
- `backup` — автоматический `pg_dump`

---

# Структура проекта

```text
telegram-parser/
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── config.py
│   ├── database.py
│   ├── notifier.py
│   ├── telegram_parser.py
│   └── vk.py
│
├── storage/files/
├── session/
├── backups/
│
├── Dockerfile
├── docker-compose.yml
├── init.sql
├── migration.sql
├── backup.sh
├── requirements.txt
├── .env
├── .env.example
├── .gitignore
└── README.md
```

---

# 1. `.env`

Создать:

```bash
cp .env.example .env
```

Пример:

```env
# Telegram user API
API_ID=12345678
API_HASH=your_api_hash

# Telegram Bot
BOT_TOKEN=123456789:your_bot_token
TARGET_CHAT_ID=-1001234567890

# Telegram channels
CHANNELS=@autonomeraa777,@gosauto

# PostgreSQL
POSTGRES_DB=telegram_parser
POSTGRES_USER=telegram_parser
POSTGRES_PASSWORD=change_me
POSTGRES_HOST=postgres
POSTGRES_PORT=5432

# Telegram albums
ALBUM_WAIT_SECONDS=1.5

# VK Callback API
VK_ENABLED=true
VK_TOKEN=your_vk_group_token
VK_GROUPS=123456,789012
VK_CALLBACK_BASE_URL=https://your-domain.example.com

# VK confirmation codes
VK_CONFIRMATION_CODES=123456:confirmation_code_1,789012:confirmation_code_2

# Optional VK secrets
VK_GROUP_SECRETS=123456:secret_1,789012:secret_2

# Backup
BACKUP_INTERVAL_SECONDS=86400
BACKUP_RETENTION_DAYS=14
```

`VK_TOKEN` сейчас не нужен для приёма Callback API-событий, но оставлен в конфигурации для дальнейшего расширения VK API.

---

# 2. PostgreSQL

Основная таблица сообщений:

```text
messages
├── id
├── dataflow_dttm
├── source_type       telegram / vk
├── channel_id
├── channel_username
├── message_id
└── message_txt
```

Файлы:

```text
files
├── id
├── message_id
├── file_link
├── file_type
├── file_order
└── created_dttm
```

Связь:

```text
messages.id
     |
     +---- files.message_id
```

Для Telegram и VK используется одна модель данных. Источник определяется через:

```text
source_type = telegram
source_type = vk
```

---

# 3. Миграция существующей базы

Если проект уже запускался раньше и в PostgreSQL существуют:

```text
telegram_messages
telegram_files
```

новый parser автоматически при старте создаст универсальные таблицы и перенесёт старые Telegram-записи.

Старые таблицы не удаляются.

Поэтому данные не должны потеряться при обычном:

```bash
docker compose up -d
```

---

# 4. Docker

Сборка:

```bash
docker compose build
```

Запуск:

```bash
docker compose up -d
```

Проверка:

```bash
docker compose ps
```

---

# 5. Первый запуск Telegram

Первый раз:

```bash
docker compose run --rm parser
```

Telethon попросит номер телефона, код Telegram и пароль 2FA, если он включён.

После авторизации появится:

```text
session/user_session.session
```

Не удалять этот файл.

После успешной авторизации можно остановить процесс `Ctrl+C`, затем запустить:

```bash
docker compose up -d
```

---

# 6. VK Callback API

VK должен иметь возможность достучаться до нашего parser по публичному HTTPS URL.

Например:

```env
VK_CALLBACK_BASE_URL=https://parser.example.com
```

Тогда endpoint:

```text
https://parser.example.com/vk/callback
```

Для локальной разработки можно использовать tunnel, например Cloudflare Tunnel или ngrok.

Проверить parser:

```text
GET /health
```

Локально:

```bash
curl http://localhost:8000/health
```

Информация для VK:

```bash
curl http://localhost:8000/vk/info
```

---

# 7. Настройка VK-группы

В настройках VK-сообщества нужно создать Callback API server.

Указать:

```text
URL:
https://YOUR_DOMAIN/vk/callback
```

VK отправит событие `confirmation`.

Код подтверждения для конкретной группы нужно положить в `.env`:

```env
VK_CONFIRMATION_CODES=123456:код_подтверждения
```

Если групп несколько:

```env
VK_CONFIRMATION_CODES=123456:code1,789012:code2
```

После этого включить событие:

```text
wall_post_new
```

Секрет Callback API можно также задать:

```env
VK_GROUP_SECRETS=123456:my_secret
```

Если секрет не задан для группы, проверка секрета для неё не выполняется.

---

# 8. Добавление VK-группы

Допустим сейчас:

```env
VK_GROUPS=123456,789012
```

Добавляем:

```env
VK_GROUPS=123456,789012,555555
```

Также добавляем для новой группы confirmation code:

```env
VK_CONFIRMATION_CODES=123456:code1,789012:code2,555555:code3
```

И при необходимости secret:

```env
VK_GROUP_SECRETS=123456:secret1,789012:secret2,555555:secret3
```

Перезапускаем parser:

```bash
docker compose restart parser
```

Но в самой VK-группе также должен быть настроен Callback API server.

---

# 9. Удаление VK-группы

Было:

```env
VK_GROUPS=123456,789012,555555
```

Стало:

```env
VK_GROUPS=123456,789012
```

Перезапуск:

```bash
docker compose restart parser
```

Parser перестанет обрабатывать события удалённой группы.

---

# 10. Telegram → Telegram

Новое сообщение из Telegram:

```text
Telegram
   |
   v
Telethon
   |
   +--> PostgreSQL
   |
   +--> storage/files
   |
   +--> Telegram Bot
              |
              v
        TARGET_CHAT_ID
```

Поддерживаются:

- текст;
- одно фото;
- несколько фото;
- Telegram-альбомы;
- документы;
- видео;
- audio.

Фото из альбома отправляются через `sendMediaGroup`.

---

# 11. VK → Telegram

Новое VK-сообщение:

```text
VK
 |
 | wall_post_new
 v
Callback API
 |
 v
parser
 |
 +--> PostgreSQL
 |
 +--> storage/files/vk/
 |
 +--> Telegram Bot
```

Для VK-фотографий parser выбирает максимальный доступный размер изображения, скачивает его локально и отправляет в Telegram.

---

# 12. Хранение файлов

Telegram:

```text
storage/files/telegram/{channel_id}/{message_id}/
```

VK:

```text
storage/files/vk/{group_id}/{post_id}/
```

Пример:

```text
storage/files/
├── telegram/
│   └── -100123/
│       └── 555/
│           ├── 1.jpg
│           └── 2.jpg
│
└── vk/
    └── 123456/
        └── 789/
            ├── 1.jpg
            └── 2.jpg
```

---

# 13. PostgreSQL в DBeaver

В `docker-compose.yml` PostgreSQL доступен на:

```text
Host: localhost
Port: 5432
```

Параметры:

```text
Database: telegram_parser
Username: telegram_parser
Password: значение POSTGRES_PASSWORD
```

---

# 14. Проверка сообщений

```sql
SELECT
    id,
    dataflow_dttm,
    source_type,
    channel_id,
    channel_username,
    message_id,
    message_txt
FROM messages
ORDER BY dataflow_dttm DESC;
```

Только Telegram:

```sql
SELECT *
FROM messages
WHERE source_type = 'telegram'
ORDER BY dataflow_dttm DESC;
```

Только VK:

```sql
SELECT *
FROM messages
WHERE source_type = 'vk'
ORDER BY dataflow_dttm DESC;
```

Файлы:

```sql
SELECT
    f.id,
    m.source_type,
    m.channel_id,
    m.message_id,
    f.file_link,
    f.file_type,
    f.file_order
FROM files f
JOIN messages m ON m.id = f.message_id
ORDER BY f.created_dttm DESC;
```

---

# 15. Логи

Parser:

```bash
docker compose logs -f parser
```

PostgreSQL:

```bash
docker compose logs -f postgres
```

Backup:

```bash
docker compose logs -f backup
```

Все:

```bash
docker compose logs -f
```

---

# 16. Healthcheck

```bash
curl http://localhost:8000/health
```

Пример ответа:

```json
{
  "status": "ok",
  "vk_enabled": true,
  "vk_groups": [123456, 789012]
}
```

---

# 17. PostgreSQL backup

Backup выполняется автоматически.

```env
BACKUP_INTERVAL_SECONDS=86400
BACKUP_RETENTION_DAYS=14
```

Файлы:

```text
backups/
```

Проверить:

```bash
ls -lh backups/
```

---

# 18. Остановка

```bash
docker compose stop
```

Запуск:

```bash
docker compose start
```

Перезапуск parser:

```bash
docker compose restart parser
```

---

# 19. Redeploy после изменения кода

```bash
docker compose build parser
docker compose up -d parser
```

После изменения `.env`:

```bash
docker compose up -d --force-recreate parser
```

PostgreSQL volume при этом не удаляется.

---

# 20. ВАЖНО: не удалять данные

Обычный:

```bash
docker compose down
```

не удаляет PostgreSQL volume.

Не использовать без необходимости:

```bash
docker compose down -v
```

`-v` удаляет Docker volume PostgreSQL.

Также не удалять:

```text
session/
storage/files/
backups/
```

---

# 21. Git

В Git не должны попадать:

```text
.env
session/
storage/files/
backups/
```

Проверка:

```bash
git status
```

Commit:

```bash
git add .
git commit -m "Add VK Callback API source"
```

---

# 22. Полный запуск

```bash
cd ~/Downloads/telegram-parser

cp .env.example .env

# заполнить .env

# сборка
docker compose build

# первый запуск для авторизации Telegram
docker compose run --rm parser

# после успешной авторизации
docker compose up -d

# проверить
docker compose ps

# логи
docker compose logs -f parser
```

---

# 23. Итог

Система принимает два источника:

```text
Telegram ── Telethon ───────┐
                            │
VK ── Callback API ─────────┤
                            ▼
                         messages
                            │
                         files
                            │
                            ▼
                       Telegram Bot
                            │
                            ▼
                     TARGET_CHAT_ID
```

Главный принцип конфигурации VK:

```env
VK_GROUPS=group1,group2,group3
```

Добавить группу → изменить `.env` + настроить Callback API в VK + перезапустить parser.

Удалить группу → убрать ID из `.env` + перезапустить parser.
