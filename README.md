# max-bridge

Личные сообщения MAX приходят в Telegram, ответы из Telegram уходят обратно в MAX. Приложение MAX на телефон не нужно.

Неофициальный клиент — [PyMax](https://github.com/MaxApiTeam/PyMax) (`maxapi-python`). Он ходит во внутренний API MAX. Это может противоречить правилам сервиса: аккаунт теоретически могут ограничить. Риск принят.

Сейчас работает бот и форум-группа. Telegram Mini App — следующий этап: HTTP и проверка `initData` уже есть, интерфейса чата ещё нет.

## Как это устроено

Один процесс Python:

- **aiogram** — бот;
- **PyMax** — мобильный клиент MAX, вход по номеру и SMS, не QR;
- **FastAPI** — `/api/health`, webhook и заготовка Mini App;
- **PostgreSQL** — только служебные данные.

У каждого человека из белого списка свой аккаунт MAX и своя супергруппа с темами. Чат MAX — отдельная тема. Ответ внутри темы уходит в этот чат.

В базе лежат пользователи, зашифрованная сессия MAX, соответствие «чат → тема», флаг без звука и пары id сообщений (чтобы работали ответ и правка). Текст переписки и файлы не хранятся. Файл лежит во временном каталоге, пока его отправляют, и сразу удаляется.

## Требования

- Python 3.12+
- PostgreSQL
- ffmpeg в образе уже есть (длительность голосовых считаем сами, перекодировать не нужно)

## Локальный запуск

Бэкенд и фронт — два процесса. Нужны Python 3.12, Node.js 22, токен бота и свой `TELEGRAM_ADMIN_ID`. Postgres слушает `localhost:54329`, как в `.env.example`. `TELEGRAM_WEBHOOK_URL` и `TELEGRAM_WEBHOOK_SECRET` локально не нужны. Прокси к Telegram необязателен: пустые `PROXY_USER`, `PROXY_PASS` и `PROXY_HOST` означают прямое соединение.

```bash
cp .env.example .env
```

В `.env` заполните `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_ID` и ключ сессий:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

```bash
python -m venv .venv
source .venv/Scripts/activate
pip install -i "https://pypi.tuna.tsinghua.edu.cn/simple" -e ".[dev]"
npm install --prefix web
```

Дальше из активированного окружения:

```bash
make db
make migrate
make api
make web
```

`make db` поднимает только Postgres из `docker-compose.dev.yml` (порт **54329**) и ждёт, пока он ответит. Если база уже есть, эту команду можно пропустить. `make migrate` применяет миграции. `make api` запускает бэкенд с `ENVIRONMENT=development`: webhook снимается, апдейты идут long polling, правка кода в `app/` перезапускает процесс. Порт по умолчанию — **3020**, проверка `http://localhost:3020/api/health`. В логе будет строка `Telegram long polling`. Если задать `DEV_LAN_HOST` своим адресом в Wi-Fi, рядом появится URL, который открывается с телефона. `DEV_BIND_HOST` меняет адрес, на котором слушает этот запуск. По умолчанию `0.0.0.0`. При старте миграции применяются ещё раз сами.

`make web` — Vite для `web/`, порт **3021**, `http://localhost:3021`. Это отдельный процесс. Сейчас там заглушка Mini App, чата ещё нет.

Остановить Postgres: `docker compose -f docker-compose.dev.yml down`.

Проверки без настоящих аккаунтов: `make check` (ruff и тесты). По отдельности — `make lint` и `make test`.

Контейнер целиком, вместе с приложением, по-прежнему `docker compose -f docker-compose.dev.yml up --build`. Там `ENVIRONMENT` тоже `development`. Для обычной работы удобнее `make api` и `make web`.

## Переменные окружения

| Переменная | Назначение |
|------------|------------|
| `PORT` | HTTP-порт, по умолчанию 3020 |
| `ENVIRONMENT` | `development` — long polling. `production` — webhook, без URL и секрета процесс не стартует |
| `DATABASE_URL` | PostgreSQL. `postgresql://` тоже подходит |
| `TELEGRAM_BOT_TOKEN` | Токен BotFather |
| `TELEGRAM_ADMIN_ID` | Обязательный числовой Telegram ID администратора. Без него процесс не запускается. Этот id нельзя убрать командой |
| `SESSION_ENCRYPTION_KEY` | Ключ Fernet. Им шифруется сессия MAX в базе |
| `TELEGRAM_WEBHOOK_URL` | Только production: `https://max.am-projects.ru/api/telegram/webhook` |
| `TELEGRAM_WEBHOOK_SECRET` | Только production. Заголовок `X-Telegram-Bot-Api-Secret-Token` |
| `PROXY_USER`, `PROXY_PASS`, `PROXY_HOST` | Необязательный HTTPS-прокси к Bot API. Работает, если заполнены все три |
| `DEV_BIND_HOST` | Адрес локального `python -m app.main`. В production не используется |
| `DEV_LAN_HOST` | Необязательный IP в локальной сети, чтобы увидеть его в логе |
| `TELEGRAM_WEB_APP_URL` | Пока пусто. На втором этапе — URL Mini App, бот повесит кнопку администратору |
| `INIT_DATA_MAX_AGE_SECONDS` | Сколько секунд жива подпись Mini App, по умолчанию 1800 |
| `MEDIA_CACHE_DIR` | Временные файлы |
| `LOG_LEVEL` | `INFO` или `DEBUG` |
| `LOG_DIR` | Файлы логов, на сервере `/srv/logs` |

## Telegram

### BotFather

1. `/newbot`, скопировать токен в `TELEGRAM_BOT_TOKEN`.
2. `/setprivacy` → Disable. Иначе бот в группе видит только команды и ответы на свои сообщения. Права администратора это не всегда заменяют, privacy лучше выключить.
3. `/setjoingroups` → Enable.

Кнопка меню Mini App появится сама, когда заполните `TELEGRAM_WEB_APP_URL`. Сейчас её нет.

### Группа-форум

На каждого человека из белого списка — своя супергруппа.

1. Создать группу, добавить бота.
2. Сделать группу супергруппой и включить темы (Topics).
3. Сделать бота администратором. Нужны права: управление темами, отправка сообщений, удаление сообщений.
4. Написать в группе `/bind`.

Если группы ещё не было, бот привяжет её сам в момент, когда его делают администратором. `/bind` нужен, чтобы переключить группу или привязать вручную. `/unbind` отвязывает. Чужую группу занять нельзя.

Дальше:

- новое сообщение MAX создаёт тему, если её ещё нет;
- служебный чат MAX без названия и без собеседника называется «MAX». «Чат <id>» остаётся только у чата, про который правда ничего не известно;
- ответ в теме уходит в этот чат MAX;
- `/start`, `/link`, `/unlink`, `/status`, `/cancel`, `/new` и команды белого списка в группе не уходят в MAX. Бот отвечает, что команда работает в личном чате, и даёт ссылку на себя;
- `/mute` и `/unmute` внутри темы включают и выключают звук. Сообщение всё равно пишется в тему, чтобы его нельзя было пропустить;
- общая тема для переписки не используется.

Пока группа не привязана, сообщение приходит в личку, чтобы оно не потерялось.

### Кто может писать боту

Только белый список. Остальным бот не отвечает.

Администратор (`TELEGRAM_ADMIN_ID`) может:

- `/whitelist` — кнопки «Добавить», «Удалить», «Список»;
- `/allow 123456789`;
- `/deny 123456789`.

Свой id из настроек удалить нельзя.

### Привязка MAX

1. Человек из белого списка пишет `/start` или `/link`.
2. Присылает номер (`+79991234567` или контактом).
3. Присылает код из SMS.
4. Если на аккаунте пароль, бот спросит и его. Попыток три.

`/unlink` стирает сессию. `/cancel` бросает незаконченный вход. После рестарта процесса незаконченный вход начинается заново, готовая сессия поднимается сама.

Если код или пароль не прислать вовремя, бот пишет, что ожидание истекло. `/link` начинает вход заново.

Если MAX отвечает, что вход ограничен и нужна двухфакторная защита, бот просит включить пароль в официальном приложении MAX и снова написать `/link`.

Аккаунт MAX через бота не регистрируется.

`/new +79991234567` в личке ищет этот номер в MAX, открывает уже существующий диалог и присылает ссылку на тему. Дальше ответ пишется в этой теме, как в любом другом чате. Если номера в MAX нет или текст не похож на телефон, бот так и говорит. Группа-форум к этому моменту уже должна быть привязана.

Один Telegram — один номер MAX. Один номер нельзя привязать двум людям.

Сообщения, которые вы отправляете из самого MAX, в Telegram не дублируются. В тему попадает то, что написали другие, и то, что ушло из Telegram.

## Голос и вложения

Проверено по PyMax 2.5, мобильный клиент (TCP, вход по SMS), не веб-клиент.

**Отправка в MAX работает в библиотеке.** Голосовое Telegram — это OGG/Opus. PyMax так и загружает голос (`Voice`), сам ничего не перекодирует. Кружок уходит как `VideoNote`. Картинка, видео и файл — своими типами. Стикер MAX по этому API отправить нельзя: статичный стикер уходит картинкой, анимированный — файлом.

**Приём голоса зависит от того, прислал ли MAX ссылку.** У вложения `AUDIO` есть поле `url`. Если оно заполнено, файл скачивается и уходит в тему голосовым (или обычным аудио, если это не Ogg). Если `url` пустой, в теме будет текст «Голосовое сообщение без файла», а в логе строка `voice without url`. Отдельного метода «скачать по token» в PyMax нет, адрес наугад не собирается.

Так обычно ведут себя мосты через веб MAX: веб не отдаёт аудио. Мобильный клиент в модели библиотеки ссылку предусматривает. Живой голосовой отсюда отправить было нечем, поэтому первое настоящее голосовое нужно послушать уже на своём аккаунте.

Остальное в обе стороны: текст, эмодзи, фото, видео, файлы. Документ-картинка уходит как фото. Файл больше 48 МБ бот не пересылает и пишет об этом в тему. Звонок, контакт, опрос и ссылка приходят текстом.

Правка текста ходит в обе стороны, удаление — из MAX в Telegram. Удаление сообщения в Telegram Bot API наружу не отдаёт, поэтому из темы в MAX оно не уходит.

После простоя в тему уходит всё, что новее сохранённого курсора: история листается страницами, пока курсор не встретится, от старых сообщений к новым. Свои сообщения из самого MAX в эту догонку не входят. Между отправками короткая пауза, на flood limit бот ждёт `retry_after` и пробует снова. Курсор сдвигается только после того, как сообщение реально ушло в Telegram, поэтому обрыв на середине продолжается с того же места.

При первой привязке курсор не прыгает в хвост. Для каждого чата из списка аккаунта, в котором уже есть сообщения, бот создаёт тему (или пишет в личку, если группы ещё нет) и переносит последние 50 сообщений, от старых к новым, вместе с вложениями. 50 задано в коде, переменной окружения нет. Свои сообщения в этой истории не пропадают: в начале строки стоит «Вы:». На время переноса звук выключен, между сообщениями пауза около трёх секунд — в группе Telegram около 20 сообщений в минуту. На flood limit бот ждёт `retry_after`. Пустой чат и контакт без диалога тему не получают. Когда группу привязывают позже, то же самое делается для чатов без темы. В личку приходит сообщение, когда перенос начинается и когда он заканчивается.

## База

```bash
python -m app.migrate
```

При старте контейнера миграция применяется сама. Таблицы в схеме `bridge`:

- `telegram_user` — белый список, роль, id форум-группы;
- `max_account` — номер, статус, зашифрованная сессия;
- `max_chat` — чат MAX, тема, без звука, курсор синхронизации;
- `message_link` — пара id Telegram и MAX.

## Деплой на max.am-projects.ru

Схема как у telegram-chat: GitHub Actions собирает образ, пушит в Docker Hub и по SSH поднимает `docker-compose.prod.yml`. Каталог на сервере — `/var/www/max.am-projects.ru/`. Ветка деплоя — `production`.

Отличие от telegram-chat: там внутри контейнера nginx со статикой. Здесь контейнер — это API, а TLS уже терминирует nginx сервера, как у am-projects. Сеть контейнера `host`, чтобы `DATABASE_URL` с `localhost` видел Postgres на этой же машине.

Перед первым деплоем положить на сервер `/var/www/max.am-projects.ru/.env` (в репозиторий он не копируется) и добавить в nginx сервера:

```nginx
server {
    server_name max.am-projects.ru;

    location / {
        proxy_pass http://127.0.0.1:3020;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        client_max_body_size 20m;
    }
}
```

`Upgrade` оставлен для сокета Mini App.

Секреты GitHub Actions, окружение `production`:

| Секрет | Назначение |
|--------|------------|
| `DOCKER_USERNAME` | Логин Docker Hub |
| `DOCKER_TOKEN` | Токен Docker Hub |
| `SERVER_HOST` | Хост сервера |
| `SERVER_USER` | Пользователь SSH |
| `MAX_BRIDGE_SSH_PRIVATE_KEY` | Ключ деплоя |

На сервере в `.env`: `ENVIRONMENT=production`, `TELEGRAM_ADMIN_ID`, `TELEGRAM_WEBHOOK_URL=https://max.am-projects.ru/api/telegram/webhook`, `TELEGRAM_WEBHOOK_SECRET` (без него процесс не стартует), `DATABASE_URL` на местный Postgres, токен бота и ключ сессий. Если до `api.telegram.org` нужен прокси, те же `PROXY_USER`, `PROXY_PASS`, `PROXY_HOST`, что у am-projects: пустые — бот ходит напрямую, заполнены все три — и методы, и скачивание файлов идут через HTTPS-прокси.

Пуш в `production` (или ручной запуск workflow) собирает образ `<DOCKER_USERNAME>/max-bridge:latest` и делает `docker compose up -d`.

Запросы на `main` и pull request только гоняют тесты, на сервер ничего не выкладывают.

`web/` — Vite-заготовка Mini App, локально `make web` (порт 3021). `Dockerfile.web` собирает её в nginx, как `Dockerfile.web` в telegram-chat. В боевой compose этого сервиса пока нет.

## Второй этап, Mini App

Уже есть:

- `POST /api/telegram/webapp/session` — проверка подписи `initData`, ответ 200 / 401 / 403;
- `WS /api/ws?initData=...` — та же проверка и сообщение `{"type":"ready"}`. Дальше сокет ничего не делает.

Подпись совпадает с `server/integrations/telegram/services/telegram-miniapp-init-data.service.ts` в am-projects.

Чат на сайте, который надо перенести:

Прокрутка ленты:

- `src/hooks/use-chat-scroll-manager.ts` — основная логика: низ ленты, непрочитанные, подгрузка старых, кнопка «вниз»;
- `src/lib/chat-scroll-dom-utils.ts` — измерения и прокрутка контейнера;
- `src/lib/chat-scroll-request.ts` — запрос «прилипнуть к низу»;
- `src/lib/chat-read-state.ts` — что считать прочитанным;
- `src/components/chat/chat-message-list.tsx` — сама лента.

Вложения и голос в композере:

- `src/components/chat/chat-message-attachment.tsx` — как вложение рисуется в ленте;
- `src/components/chat/chat-composer.tsx` — поле ввода;
- `src/hooks/use-chat-pending-attachments.ts` — файлы, которые ещё не отправили;
- `src/hooks/use-chat-composer-voice.tsx` и `src/hooks/use-chat-voice-recorder.ts` — запись голоса;
- `src/components/chat/chat-voice-recorder-panel.tsx`, `chat-pending-voice-preview.tsx`, `chat-pending-attachment-preview.tsx` — превью до отправки;
- `src/lib/upload-chat-file.ts` — загрузка файла;
- `src/components/chat/chat-telegram-sticker-attachment.tsx` и `chat-sticker-tgs-player.tsx` — стикеры;
- `server/services/chat/chat-message-attachment.service.ts`, `server/routes/api-chat-upload.route.ts`, `server/routes/api-chat-message-attachment.route.ts` — серверная часть вложений;
- `shared/types/chat/chat-attachment-presentation.ts`, `shared/utils/chat-attachment-media-layout.ts` — размеры и вид.

У telegram-chat своя, более простая прокрутка: `web/src/features/chat-shell/hooks/use-thread-scroll-down.tsx`. Для Mini App ориентир — am-projects, не она.

## Что без живого аккаунта не проверить

Тесты покрывают номер, белый список, подпись Mini App, шифрование сессии, решение «голос файлом или текстом» и HTTP. Не проверено на настоящих сервисах:

- доставка SMS и вход PyMax;
- что MAX действительно кладёт `url` в голосовое;
- создание тем и права бота в группе;
- лимиты Bot API на больших файлах.

Первый запуск с настоящим номером это и покажет. Если голосовое придёт текстом, в логе будет `voice without url`.
