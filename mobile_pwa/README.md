# KS-MS Mobile PWA

Мобильный веб-интерфейс для МойСклад: остаток наличных по филиалам и создание
одного исходящего платежа в адрес ИП Чаплиев Артем Валерьевич (ИНН
`344599541037`, счёт «Наличка ОФИС»).

## Запуск для локальной проверки

Из корня репозитория:

```powershell
python .\mobile_pwa\server.py
```

Откройте `http://127.0.0.1:8765`. Для проверки PWA на iPhone и добавления на
экран «Домой» нужен HTTPS-домен: iOS не устанавливает service worker с обычного
HTTP-адреса локальной сети. Разместите сервер за HTTPS reverse proxy, который
сохраняет заголовок `Host` и проксирует запросы на `127.0.0.1:8765`.

Если сервер слушает не loopback-интерфейс, задайте отдельный ключ доступа:

```powershell
$env:KSMS_PWA_ACCESS_KEY = "длинный случайный ключ"
$env:KSMS_PWA_ALLOWED_ORIGIN = "https://mobile.example.com"
python .\mobile_pwa\server.py --host 127.0.0.1 --port 8765
```

Введите этот ключ вместе с API-токеном в настройках PWA. Не выставляйте Python
сервер напрямую в интернет и не используйте публичное HTTP-соединение.

## Хранение токена

API-токен хранится в `sessionStorage` по умолчанию или в `localStorage`, если
пользователь включит «Запомнить на этом устройстве». Он не записывается сервером,
конфигурационным файлом, журналом запросов или service worker-кешем; браузер
передаёт его прокси только в заголовке `Authorization` для запросов к МойСклад.
`localStorage` доступен странице в этом же браузерном профиле, поэтому не
сохраняйте токен на общем или скомпрометированном устройстве. Используйте
HTTPS и API-токен МойСклад с минимально необходимыми правами.

Service worker кеширует только статическую оболочку приложения. Ответы API и
платёжные документы не кешируются.

## Развёртывание в Amvera

В репозитории есть `amvera.yaml` (файл конфигурации, который использует
Amvera) и его копия `amvera.yml`. Сервер в окружении Amvera слушает
`0.0.0.0:$PORT`; `containerPort` задан как `80`.

Перед запуском добавьте в настройках проекта Amvera секрет
`KSMS_PWA_ACCESS_KEY` с длинным случайным значением. Сервер откажется слушать
внешний интерфейс без этого секрета. При необходимости задайте
`KSMS_PWA_ALLOWED_ORIGIN` равным HTTPS-origin приложения. Для домена Amvera
включите HTTPS во вкладке «Домены» проекта.

## Vercel

Set the Vercel project root directory to `mobile_pwa`. The included
`vercel.json` rewrites `/api/*` requests to the Python WSGI entrypoint at
`api/index.py`; `requirements.txt` installs its `requests` dependency. The
PWA supports `/api/balances` and `/api/cash-balances` (POST), `/api/employees`
(GET), `/api/transfer` (POST), and `/api/health` (GET). API tokens are accepted
in `Authorization: Bearer <token>` or `X-API-Token` and are sent to MoySklad
only as a Bearer authorization header. If `KSMS_PWA_ACCESS_KEY` is configured,
also enter the same value in the PWA's server access-key field.
