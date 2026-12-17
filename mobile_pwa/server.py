"""Small same-origin web server and restricted MoySklad API proxy."""

import argparse
import hmac
import ipaddress
import json
import mimetypes
import os
import sys
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PWA_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from moysklad_api import (  # noqa: E402
    API_BASE_URL,
    CASH_ACCOUNT_PREFIX,
    CITIES,
    CITY_TO_ORG_NAME,
    CITY_TO_RETAILSTORE_NAME,
    MoySkladApiClient,
    amount_to_cents,
    cents_to_amount,
    normalize_name,
)


TRANSFER_OFFICE_INN = "344599541037"
TRANSFER_OFFICE_ACCOUNT = "Наличка ОФИС"
TRANSFER_COMMENT_DEFAULT = "перемещение ДС "
MAX_REQUEST_BYTES = 64 * 1024
STATIC_SUFFIXES = {".css", ".html", ".js", ".json", ".png", ".webmanifest"}


def _normalized(value):
    return normalize_name(value).replace("ё", "е")


def _entity_href(entity):
    return (
        entity.get("meta", {}).get("href", "")
        if isinstance(entity, dict)
        and isinstance(entity.get("meta"), dict)
        else ""
    )


def _entity_id(entity, entity_type):
    href = _entity_href(entity).rstrip("/")
    prefix = f"{API_BASE_URL}/entity/{entity_type}/"
    if not href.startswith(prefix):
        raise RuntimeError(f"В ответе МойСклад отсутствует ссылка на {entity_type}.")
    entity_id = href[len(prefix):]
    if not entity_id or "/" in entity_id:
        raise RuntimeError(f"Ссылка на {entity_type} имеет неверный формат.")
    return entity_id


def _rows(api, path, params=None):
    payload = api.get_json(path, params=params)
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise RuntimeError(f"Ответ МойСклад для {path} не содержит список rows.")
    return [row for row in rows if isinstance(row, dict)]


def _cash_row_for_city(city, rows):
    if city not in CITIES:
        raise ValueError("Выбран неизвестный филиал.")

    account_rows = []
    for row in rows:
        account = row.get("account")
        if isinstance(account, dict):
            account_rows.append((row, account))

    if city == "Борисоглебск":
        matches = [
            row
            for row, account in account_rows
            if not account.get("accountNumber")
            and _normalized(account.get("name"))
            in {
                "борисоглебск (ип лифановский)",
                "наличные борисоглебск",
            }
        ]
    else:
        mapped_city = CITY_TO_RETAILSTORE_NAME.get(city, city)
        expected_names = {
            _normalized(f"{CASH_ACCOUNT_PREFIX}{city}"),
            _normalized(f"{CASH_ACCOUNT_PREFIX}{mapped_city}"),
        }
        exact_matches = [
            row
            for row, account in account_rows
            if _normalized(account.get("name")) in expected_names
            and (
                city not in CITY_TO_RETAILSTORE_NAME
                or not account.get("accountNumber")
            )
        ]
        if exact_matches:
            matches = exact_matches
        else:
            city_keys = (_normalized(city), _normalized(mapped_city))
            matches = [
                row
                for row, account in account_rows
                if "наличные" in _normalized(account.get("name")).split()
                and not account.get("accountNumber")
                and any(
                    key in _normalized(account.get("name"))
                    for key in city_keys
                    if key
                )
            ]
            if not matches:
                cash_matches = [
                    row
                    for row, account in account_rows
                    if "наличные" in _normalized(account.get("name")).split()
                    and not account.get("accountNumber")
                ]
                if len(cash_matches) == 1:
                    matches = cash_matches

    if len(matches) != 1:
        raise RuntimeError(
            f"Для «{city}» найдено {len(matches)} подходящих наличных счетов; "
            "баланс не удалось определить однозначно."
        )
    if "balance" not in matches[0]:
        raise RuntimeError(f"В отчёте отсутствует баланс наличных для «{city}».")
    return matches[0]


def load_cash_balances(api, report_day=None):
    """Loads only one cash balance per configured city from a single report."""
    report_day = report_day or datetime.now().astimezone().strftime("%Y-%m-%d")
    try:
        datetime.strptime(report_day, "%Y-%m-%d")
    except ValueError as error:
        raise ValueError("Дата должна иметь формат YYYY-MM-DD.") from error

    rows = _rows(
        api,
        "report/money/byaccount",
        params={
            "momentFrom": f"{report_day} 00:00:00",
            "momentTo": f"{report_day} 23:59:59",
        },
    )
    result = []
    for city in CITIES:
        row = _cash_row_for_city(city, rows)
        balance = cents_to_amount(row["balance"], "balance")
        result.append({"city": city, "balance": format(balance, ".2f")})
    return result


def _find_named(rows, requested_name, label):
    matches = [
        row
        for row in rows
        if _normalized(row.get("name")) == _normalized(requested_name)
        and _entity_href(row)
    ]
    if len(matches) != 1:
        raise RuntimeError(
            f"Не удалось однозначно найти {label} «{requested_name}»."
        )
    return matches[0]


def _find_source_cash_account(api, organization, city):
    organization_id = _entity_id(organization, "organization")
    accounts = _rows(api, f"entity/organization/{organization_id}/accounts")
    accounts = [account for account in accounts if _entity_href(account)]
    if not accounts:
        raise RuntimeError(f"У организации «{city}» нет счетов.")

    org_name = CITY_TO_ORG_NAME[city]
    expected_names = {
        _normalized(f"{CASH_ACCOUNT_PREFIX}{city}"),
        _normalized(f"{CASH_ACCOUNT_PREFIX}{org_name}"),
    }
    matches = [
        account for account in accounts
        if _normalized(account.get("name")) in expected_names
    ]
    if not matches:
        cash_accounts = [
            account for account in accounts
            if "налич" in _normalized(account.get("name"))
        ]
        branch_matches = [
            account for account in cash_accounts
            if any(
                key in _normalized(account.get("name"))
                for key in (_normalized(city), _normalized(org_name))
            )
        ]
        matches = branch_matches or (
            cash_accounts if len(cash_accounts) == 1 else []
        )
    if not matches and len(accounts) == 1:
        matches = accounts
    if len(matches) != 1:
        raise RuntimeError(
            f"Не удалось однозначно выбрать наличный счёт организации «{city}»."
        )
    return matches[0]


def _account_has_office_name(account):
    return any(
        "офис" in _normalized(account.get(field))
        for field in ("name", "accountNumber", "bankName")
    )


def _find_office_counterparty_and_account(api):
    diagnostics = []
    try:
        payments = _rows(
            api,
            "entity/paymentout",
            params={
                "order": "moment,desc",
                "limit": 50,
                "expand": "agent,agentAccount",
            },
        )
        for payment in payments:
            agent = payment.get("agent")
            account = payment.get("agentAccount")
            if not isinstance(agent, dict) or not isinstance(account, dict):
                continue
            matches_agent = (
                str(agent.get("inn") or "").strip() == TRANSFER_OFFICE_INN
            )
            if (
                matches_agent
                and _account_has_office_name(account)
                and _entity_href(agent)
                and _entity_href(account)
            ):
                return agent, account
    except RuntimeError as error:
        diagnostics.append(f"поиск по платежам: {error}")

    candidates = []
    try:
        candidates = _rows(
            api,
            "entity/counterparty",
            params={
                "filter": (
                    f"inn={TRANSFER_OFFICE_INN};archived=true;archived=false"
                ),
                "limit": 20,
            },
        )
    except RuntimeError as error:
        diagnostics.append(f"поиск по ИНН: {error}")

    if not candidates:
        try:
            candidates = _rows(
                api,
                "entity/counterparty",
                params={
                    "search": "Чаплиев",
                    "filter": "archived=true;archived=false",
                    "limit": 30,
                },
            )
        except RuntimeError as error:
            diagnostics.append(f"поиск по имени: {error}")

    candidates.sort(
        key=lambda candidate: (
            0
            if (
                "ип " in f"{_normalized(candidate.get('name'))} "
                or _normalized(candidate.get("companyType")) == "entrepreneur"
            )
            else 1,
            _normalized(candidate.get("name")),
        )
    )
    for candidate in candidates:
        if str(candidate.get("inn") or "").strip() != TRANSFER_OFFICE_INN:
            continue
        try:
            candidate_id = _entity_id(candidate, "counterparty")
            accounts = _rows(api, f"entity/counterparty/{candidate_id}/accounts")
        except RuntimeError as error:
            diagnostics.append(f"счета контрагента: {error}")
            continue
        for account in accounts:
            if _account_has_office_name(account) and _entity_href(account):
                return candidate, account

    detail = "; ".join(diagnostics)
    suffix = f" Детали: {detail}" if detail else ""
    raise RuntimeError(
        f"Не найден контрагент с ИНН {TRANSFER_OFFICE_INN} "
        f"и счётом «{TRANSFER_OFFICE_ACCOUNT}».{suffix}"
    )


def list_employees(api):
    employees = []
    for employee in api.get_all_entities("employee"):
        if not isinstance(employee, dict):
            continue
        href = _entity_href(employee)
        if not href:
            continue
        try:
            employee_id = _entity_id(employee, "employee")
        except RuntimeError:
            continue
        name = str(employee.get("name") or "").strip()
        if name:
            employees.append({"id": employee_id, "name": name})
    return sorted(employees, key=lambda item: _normalized(item["name"]))


def create_transfer(api, request_data):
    city = str(request_data.get("city") or "").strip()
    if city not in CITIES or city not in CITY_TO_ORG_NAME:
        raise ValueError("Выберите корректный филиал.")

    amount_cents = amount_to_cents(request_data.get("amount", ""))
    if amount_cents <= 0:
        raise ValueError("Сумма перемещения должна быть больше нуля.")

    comment = request_data.get("comment", TRANSFER_COMMENT_DEFAULT)
    if not isinstance(comment, str) or len(comment) > 1000:
        raise ValueError("Комментарий должен быть текстом не длиннее 1000 символов.")

    author_id = str(request_data.get("employee_id") or "").strip()
    if not author_id or len(author_id) > 100:
        raise ValueError("Выберите сотрудника-автора.")
    employee_rows = api.get_all_entities("employee")
    author = next(
        (
            employee
            for employee in employee_rows
            if isinstance(employee, dict)
            and _entity_href(employee).rstrip("/")
            == f"{API_BASE_URL}/entity/employee/{author_id}"
        ),
        None,
    )
    if author is None or not _entity_href(author):
        raise ValueError("Выбранный сотрудник не найден в МойСклад.")

    organization_name = CITY_TO_ORG_NAME[city]
    organizations = _rows(
        api,
        "entity/organization",
        params={"limit": 100},
    )
    organization = _find_named(
        organizations,
        organization_name,
        "организацию",
    )
    organization_account = _find_source_cash_account(api, organization, city)

    expense_items = _rows(
        api,
        "entity/expenseitem",
        params={"limit": 100},
    )
    expense_item = _find_named(expense_items, "Перемещение", "статью расходов")

    agent, agent_account = _find_office_counterparty_and_account(api)

    projects = _rows(
        api,
        "entity/project",
        params={"search": organization_name, "limit": 100},
    )
    project = next(
        (
            item
            for item in projects
            if _normalized(item.get("name")) == _normalized(organization_name)
            and _entity_href(item)
        ),
        None,
    )

    def meta(entity, label):
        value = entity.get("meta") if isinstance(entity, dict) else None
        if not isinstance(value, dict) or not value.get("href"):
            raise RuntimeError(f"У {label} отсутствует meta.href.")
        return value

    body = {
        "organization": {"meta": meta(organization, "организации")},
        "organizationAccount": {"meta": meta(organization_account, "счёта организации")},
        "agent": {"meta": meta(agent, "контрагента-получателя")},
        "agentAccount": {"meta": meta(agent_account, "счёта «Наличка ОФИС»")},
        "expenseItem": {"meta": meta(expense_item, "статьи расходов")},
        "owner": {"meta": meta(author, "автора")},
        "sum": amount_cents,
        "applicable": True,
        "paymentPurpose": comment,
        "description": comment,
    }
    if project is not None:
        body["project"] = {"meta": meta(project, "проекта")}

    return api.post_json("entity/paymentout", body)


def _is_loopback_host(host):
    if host.casefold() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class MobilePwaHandler(BaseHTTPRequestHandler):
    server_version = "KSMSMobile"
    sys_version = ""

    def _security_headers(self, cache_control="no-store"):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'; form-action 'self'",
        )
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Cache-Control", cache_control)

    def _write_json(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self._security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_origin(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        configured_origin = os.environ.get("KSMS_PWA_ALLOWED_ORIGIN", "").strip()
        if configured_origin:
            return hmac.compare_digest(
                origin.encode("utf-8"),
                configured_origin.encode("utf-8"),
            )
        return urlsplit(origin).netloc.casefold() == self.headers.get(
            "Host", ""
        ).casefold()

    def _authorize(self):
        if not self._check_origin():
            self._write_json(403, {"error": "Источник запроса не разрешён."})
            return None

        access_key = self.server.access_key
        if access_key:
            supplied_key = self.headers.get("X-PWA-Access-Key", "")
            if not hmac.compare_digest(
                supplied_key.encode("utf-8"),
                access_key.encode("utf-8"),
            ):
                self._write_json(401, {"error": "Неверный ключ доступа к серверу."})
                return None

        authorization = self.headers.get("Authorization", "")
        if not authorization.startswith("Bearer "):
            self._write_json(401, {"error": "Укажите API-токен МойСклад в настройках."})
            return None
        token = authorization[7:].strip()
        if not token or "\r" in token or "\n" in token:
            self._write_json(401, {"error": "API-токен не задан."})
            return None
        return token

    def _api_client(self, token):
        client = MoySkladApiClient(token, timeout=8)
        client.session.trust_env = False
        return client

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise ValueError("Некорректная длина запроса.") from error
        if length < 0 or length > MAX_REQUEST_BYTES:
            raise ValueError("Размер запроса превышает допустимый предел.")
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("Запрос должен содержать корректный JSON.") from error
        if not isinstance(payload, dict):
            raise ValueError("Ожидался JSON-объект.")
        return payload

    def do_GET(self):
        request_path = urlsplit(self.path).path
        if request_path == "/api/employees":
            token = self._authorize()
            if token is None:
                return
            client = self._api_client(token)
            try:
                employees = list_employees(client)
                self._write_json(200, {"employees": employees})
            except RuntimeError as error:
                self._write_json(502, {"error": str(error)})
            finally:
                client.session.close()
            return

        if request_path == "/api/health":
            self._write_json(200, {"status": "ok", "cities": list(CITIES)})
            return

        self._serve_static(request_path)

    def do_POST(self):
        request_path = urlsplit(self.path).path
        if request_path not in {"/api/cash-balances", "/api/transfer"}:
            self._write_json(404, {"error": "Маршрут не найден."})
            return

        token = self._authorize()
        if token is None:
            return
        try:
            payload = self._read_json()
        except ValueError as error:
            self._write_json(400, {"error": str(error)})
            return

        client = self._api_client(token)
        try:
            if request_path == "/api/cash-balances":
                balances = load_cash_balances(client, payload.get("day"))
                self._write_json(200, {"balances": balances})
            else:
                payment = create_transfer(client, payload)
                self._write_json(
                    201,
                    {
                        "name": str(payment.get("name") or payment.get("id") or ""),
                        "sum": str(
                            cents_to_amount(payment.get("sum"), "sum")
                        ),
                        "message": "Исходящий платёж создан.",
                    },
                )
        except ValueError as error:
            self._write_json(400, {"error": str(error)})
        except RuntimeError as error:
            self._write_json(502, {"error": str(error)})
        finally:
            client.session.close()

    def _serve_static(self, request_path):
        decoded_path = unquote(request_path).lstrip("/")
        if not decoded_path:
            decoded_path = "index.html"
        if decoded_path == "assets/logo.png":
            file_path = PROJECT_ROOT / "logo.png"
        else:
            file_path = (PWA_ROOT / decoded_path).resolve()
            if PWA_ROOT.resolve() not in file_path.parents:
                self._write_json(404, {"error": "Файл не найден."})
                return
        if file_path.suffix.lower() not in STATIC_SUFFIXES or not file_path.is_file():
            self._write_json(404, {"error": "Файл не найден."})
            return

        body = file_path.read_bytes()
        cache_control = (
            "no-cache"
            if file_path.name in {"index.html", "app.js", "sw.js", "manifest.json"}
            else "public, max-age=3600"
        )
        self.send_response(200)
        self._security_headers(cache_control)
        self.send_header(
            "Content-Type",
            mimetypes.guess_type(file_path.name)[0] or "application/octet-stream",
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format_string, *args):
        # Never log headers, bodies, or query values that could contain secrets.
        safe_path = urlsplit(self.path).path
        sys.stderr.write(
            f'{self.address_string()} - - [{self.log_date_time_string()}] '
            f'"{self.command} {safe_path}"\n'
        )


def main():
    is_amvera = "AMVERA" in os.environ
    default_host = os.environ.get("KSMS_PWA_HOST") or (
        "0.0.0.0" if is_amvera else "127.0.0.1"
    )
    default_port = int(os.environ.get("PORT", "80" if is_amvera else "8765"))
    parser = argparse.ArgumentParser(description="KS-MS Mobile PWA server")
    parser.add_argument("--host", default=default_host)
    parser.add_argument("--port", type=int, default=default_port)
    args = parser.parse_args()

    access_key = os.environ.get("KSMS_PWA_ACCESS_KEY", "").strip()
    if not _is_loopback_host(args.host) and not access_key:
        parser.error(
            "Для прослушивания не только localhost задайте KSMS_PWA_ACCESS_KEY "
            "и используйте HTTPS reverse proxy."
        )

    server = ThreadingHTTPServer((args.host, args.port), MobilePwaHandler)
    server.access_key = access_key
    print(
        f"KS-MS Mobile PWA слушает {args.host}:{args.port}.",
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nСервер остановлен.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
