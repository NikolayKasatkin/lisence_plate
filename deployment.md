# DEPLOYMENT.md

# Разворачивание проекта

Архитектура:

* MacBook

  * Telegram Parser
  * VK Parser
  * PostgreSQL
  * Plate AI
  * Autonomera777

* VPS (Selectel)

  * Specnomer API

Причина разделения:

Specnomer использует российский IP для доступа к источнику данных, поэтому сервис вынесен на российский сервер.

---

# 1. Развертывание Specnomer на сервере

Подключаемся к серверу:

```bash
ssh root@SERVER_IP
```

Обновляем систему:

```bash
apt update
apt upgrade -y
```

Устанавливаем Docker:

```bash
curl -fsSL https://get.docker.com | sh
```

Проверяем:

```bash
docker --version
docker compose version
```

---

# 2. Клонирование репозитория

Вариант 1 (рекомендую): SSH

На сервере:

ssh-keygen -t ed25519 -C "server"

Жми Enter несколько раз.

Потом:

cat ~/.ssh/id_ed25519.pub

Скопируй ключ.

GitHub:

Settings
→ SSH and GPG keys
→ New SSH key

Вставь ключ.

Проверь:

ssh -T git@github.com

Должно быть примерно:

Hi nik! You've successfully authenticated...

После этого клонируй:

git clone git@github.com:USERNAME/REPOSITORY.git

Если используется GitHub Personal Access Token:

```bash
git clone https://USERNAME:TOKEN@github.com/USERNAME/REPOSITORY.git
```

Переходим в проект:

```bash
cd PROJECT
```

---

# 3. Настройка .env

Создаем файл:

```bash
nano .env
```

Пример:

```env
OPENROUTER_API_KEY=xxxx
```

Сохранить:

```text
CTRL+O
ENTER
CTRL+X
```

Проверить:

```bash
cat .env
```

---

# 4. Запуск Specnomer

Сборка:

```bash
docker compose build
```

Запуск:

```bash
docker compose up -d
```

Логи:

```bash
docker compose logs -f
```

---

# 5. Открытие порта 8000

```bash
ufw allow 8000
```

Проверяем:

```bash
ss -tulpn | grep 8000
```

Должно быть:

```text
0.0.0.0:8000
```

Проверка локально на сервере:

```bash
curl http://localhost:8000/health
```

или

```bash
curl -X POST http://localhost:8000/search \
-H "Content-Type: application/json" \
-d '{"number":"А001АА99"}'
```

---

# 6. Проверка извне

С Mac:

```bash
curl -X POST http://SERVER_IP:8000/search \
-H "Content-Type: application/json" \
-d '{"number":"А001АА99"}'
```

Если приходит ответ — сервис доступен.

---

# Подключение удаленного Specnomer к основному проекту

После переноса Specnomer на VPS необходимо изменить адрес в основном проекте.

В .env:

```env
SPECNOMER_API_URL=http://SERVER_IP:8000
```

---

# Важная ошибка Docker Compose

Если в docker-compose.yml есть:

```yaml
environment:
  SPECNOMER_API_URL: http://specnomer:8000
```

то Docker будет игнорировать значение из .env.

Нужно удалить этот блок:

```yaml
environment:
  SPECNOMER_API_URL: http://specnomer:8000
```

или заменить:

```yaml
environment:
  SPECNOMER_API_URL: http://SERVER_IP:8000
```

Рекомендуется полностью удалить его и использовать только .env.

---

# Перезапуск контейнера после изменения .env

Остановить:

```bash
docker compose down
```

Запустить:

```bash
docker compose up -d --build
```

Проверить значение внутри контейнера:

```bash
docker exec -it telegram_parser env | grep SPECNOMER
```

Должно быть:

```text
SPECNOMER_API_URL=http://SERVER_IP:8000
```

---

# Проверка сетевого доступа из контейнера

Войти в контейнер:

```bash
docker exec -it telegram_parser sh
```

Проверить:

```bash
curl -X POST http://SERVER_IP:8000/search \
-H "Content-Type: application/json" \
-d '{"number":"А001АА99"}'
```

Если ответ приходит — сеть работает корректно.

---

# Обновление проекта

На сервере:

```bash
git pull
docker compose up -d --build
```

---

# Полезные команды Docker

Контейнеры:

```bash
docker ps
```

Все контейнеры:

```bash
docker ps -a
```

Логи:

```bash
docker compose logs -f
```

Перезапуск:

```bash
docker compose restart
```

Удалить контейнер:

```bash
docker rm -f CONTAINER_NAME
```

Удалить образы:

```bash
docker image prune -a
```

---

# Типовые проблемы

## Docker не установлен

Ошибка:

```text
docker: command not found
```

Установка:

```bash
curl -fsSL https://get.docker.com | sh
```

---

## GitHub не принимает логин и пароль

GitHub больше не поддерживает пароль для git clone.

Использовать:

* Personal Access Token
* SSH Key

Пример:

```bash
git clone https://USERNAME:TOKEN@github.com/USERNAME/REPO.git
```

---

## В контейнере старый SPECNOMER_API_URL

Проверка:

```bash
docker exec -it telegram_parser env | grep SPECNOMER
```

Если старое значение осталось:

```bash
docker compose down
docker compose up -d --build
```

или удалить контейнер вручную:

```bash
docker rm -f telegram_parser
docker compose up -d --build
```

---

# Текущая схема

```text
Telegram/VK
      |
      v
Telegram Parser
      |
      +----> Plate AI
      |
      +----> Autonomera777
      |
      +----> Specnomer (VPS)
                     |
                     v
               Russian IP
```
