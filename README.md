# Telegram + VK Parser

Docker-проект для мониторинга Telegram-каналов и публичных VK-групп и отправки новых публикаций в `TARGET_CHAT_ID`.

## Источники

### Telegram

Используется Telethon. Каналы задаются через:

```env
CHANNELS=@autonomeraa777,@gosauto
```

### VK

Используется **VK API polling**, а не Callback API.

```env
VK_ENABLED=true
VK_TOKEN=your_vk_api_token
VK_GROUPS=group1,group2
VK_POLL_INTERVAL=3
```

`VK_TOKEN` — токен доступа к VK API. Это **не токен группы** и не требует, чтобы мониторимые группы принадлежали тебе.

`VK_GROUPS` можно менять без изменения Python-кода:

```env
VK_GROUPS=group1,group2,new_group
```

Удаление:

```env
VK_GROUPS=group1
```

После изменения:

```bash
docker compose restart parser
```

## Как работает VK polling

Parser примерно каждые `VK_POLL_INTERVAL` секунд вызывает VK API и проверяет последние записи каждой группы.

При первом запуске текущая последняя запись запоминается и **не отправляется**, чтобы не выгружать старую историю.

После этого обрабатываются только новые `post_id`.

Если parser был выключен, а затем запущен, он проверяет последние записи. Если между запусками новых постов больше, чем помещается в последний запрос, будут обработаны доступные новые записи из окна polling.

## База данных

### messages

- `id`
- `dataflow_dttm`
- `source_type` — `telegram` / `vk`
- `channel_id`
- `channel_username`
- `message_id`
- `message_txt`

### files

- `id`
- `message_id`
- `file_link`
- `file_type`
- `file_order`
- `created_dttm`

Уникальность сообщения:

```text
source_type + channel_id + message_id
```

Поэтому Telegram и VK могут иметь одинаковый числовой `message_id` и не конфликтуют.

## Файлы

Telegram:

```text
storage/files/telegram/<channel_id>/<message_id>/
```

VK:

```text
storage/files/vk/<group_id>/<post_id>/
```

Фото сохраняются локально и затем отправляются Telegram-ботом.

## Первый запуск

```bash
cp .env.example .env
```

Заполнить `.env`.

Сборка:

```bash
docker compose build
```

Первичная авторизация Telegram:

```bash
docker compose run --rm parser
```

После авторизации:

```bash
docker compose up -d
```

Проверка:

```bash
docker compose ps
docker compose logs -f parser
```

## Перезапуск после изменения .env

```bash
docker compose restart parser
```

## Пересборка после изменения Python-кода

```bash
docker compose build parser
docker compose up -d parser
```

## Остановка

```bash
docker compose down
```

Не использовать `docker compose down -v`, если нужно сохранить PostgreSQL volume.

## PostgreSQL

Подключение из DBeaver:

```text
Host: localhost
Port: 5432
Database: telegram_parser
Username: telegram_parser
Password: значение POSTGRES_PASSWORD
```

## Логи

```bash
docker compose logs -f parser
```

Для VK должны появиться строки вида:

```text
VK group: group1 (id=123456)
VK polling started: groups=['group1'] interval=3.0s
VK initial position: group1 post_id=123
```

При новом посте:

```text
VK post processed: group1/124
```

## Безопасность

Не коммитить в Git:

- `.env`
- `VK_TOKEN`
- `BOT_TOKEN`
- `API_HASH`
- Telegram session
- backups
