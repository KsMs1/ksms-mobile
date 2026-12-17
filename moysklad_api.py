"""MoySklad API helpers shared by the Flet mobile interface."""

import json
import os
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import requests


API_BASE_URL = "https://api.moysklad.ru/api/remap/1.2"
PAGE_SIZE = 1000
CASH_ACCOUNT_PREFIX = "Наличные "
STORE_PLACEHOLDER = "Выберите магазин"
CITIES = (
    "Михайловка",
    "Михайловка Остров",
    "Борисоглебск",
    "Волжский ВолгаМолл",
    "Ижевск",
    "Камышин",
    "Кировский Волгоград",
    "Красноармейский Волгоград",
    "Центр Волгоград",
)
CITY_TO_STORE_NAME = {
    "Михайловка": "Михайловка",
    "Михайловка Остров": "Михайловка Остров",
    "Борисоглебск": "Борисоглебск",
    "Волжский ВолгаМолл": "Волжский ВолгаМолл",
    "Ижевск": "Ижевск",
    "Камышин": "Камышин",
    "Кировский Волгоград": "Волгоград Кировский",
    "Красноармейский Волгоград": "Волгоград Красноармейский",
    "Центр Волгоград": "Волгоград Центр",
}
CITY_TO_RETAILSTORE_NAME = {
    "Кировский Волгоград": "Волгоград Кировский",
    "Красноармейский Волгоград": "Волгоград Красноармейский",
    "Центр Волгоград": "Волгоград Центр",
}
CITY_TO_ORG_NAME = {
    "Михайловка": "Михайловка",
    "Михайловка Остров": "Михайловка Остров",
    "Борисоглебск": "Борисоглебск (ИП Лифановский)",
    "Волжский ВолгаМолл": "Волжский ВолгаМолл",
    "Ижевск": "Ижевск",
    "Камышин": "Камышин",
    "Кировский Волгоград": "Волгоград Кировский",
    "Красноармейский Волгоград": "Волгоград Красноармейский",
    "Центр Волгоград": "Волгоград Центр",
}
STOCK_REPORTS = (
    ("iPhone 18ой серии", ("18 Pro", "18 Pro Max")),
    ("iPhone 17ой серии", ("17", "17 Pro", "17 Pro Max")),
    (
        "iPhone 13-16ой серии",
        ("13", "13 Pro Max", "14", "15", "16", "16 Plus", "16 Pro", "16 Pro Max"),
    ),
    ("Samsung", ("Samsung",)),
    ("Trade IN", ("Trade IN",)),
    ("Игровые приставки", ("Игровые приставки",)),
    ("Умный дом", ("Умный дом",)),
    ("Аксессуары Apple", ("Оригинальные Apple (часы, наушники, карандаши)",)),
)
CASH_DENOMINATIONS = (5000, 2000, 1000, 500, 200, 100, 50, 10)


def load_saved_token():
    """Reads a saved token when the native desktop client requests it."""
    candidates = [Path(__file__).with_name("config.json")]
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "KS-MS" / "config.json")

    for path in candidates:
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        token = config.get("api_token") if isinstance(config, dict) else None
        if isinstance(token, str) and token.strip():
            return token.strip()

    return ""


def normalize_name(value):
    return " ".join(str(value or "").split()).casefold()


def entity_href(entity):
    meta = entity.get("meta") if isinstance(entity, dict) else None
    href = meta.get("href") if isinstance(meta, dict) else None
    return str(href or "").strip()


def amount_to_cents(value):
    try:
        amount = Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, ValueError) as error:
        raise ValueError("Введите корректную сумму.") from error
    if not amount.is_finite() or amount < 0:
        raise ValueError("Сумма должна быть неотрицательным числом.")
    cents = amount * 100
    if cents != cents.to_integral_value():
        raise ValueError("Сумма не должна содержать больше двух знаков после запятой.")
    return int(cents)


def cents_to_amount(value, field_name):
    try:
        cents = Decimal(str(value if value is not None else 0))
    except InvalidOperation as error:
        raise RuntimeError(f"МойСклад вернул некорректное поле {field_name}.") from error
    if not cents.is_finite():
        raise RuntimeError(f"МойСклад вернул некорректное поле {field_name}.")
    return cents / Decimal(100)


def format_amount(value):
    return f"{value:,.2f}".replace(",", " ")


class MoySkladApiClient:
    """Synchronous API client; call its methods from a worker thread."""

    def __init__(self, token, session=None, timeout=(10, 45)):
        self.session = session or requests.Session()
        self.timeout = timeout
        self.session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json;charset=utf-8",
                "Accept-Encoding": "gzip",
            }
        )

    @staticmethod
    def _url(path):
        if str(path).startswith(("http://", "https://")):
            return str(path)
        return f"{API_BASE_URL}/{str(path).lstrip('/')}"

    def get_json(self, path, params=None):
        try:
            response = self.session.get(
                self._url(path),
                params=params,
                timeout=self.timeout,
            )
        except requests.Timeout as error:
            if self.timeout == 8:
                raise RuntimeError(
                    "Сервер МойСклад не ответил за 8 сек "
                    "(возможно, блокировка зарубежного IP Vercel)"
                ) from error
            raise RuntimeError("МойСклад не ответил вовремя. Проверьте интернет.") from error
        except requests.RequestException as error:
            raise RuntimeError(f"Не удалось подключиться к МойСклад: {error}") from error

        payload = None
        try:
            payload = response.json()
        except ValueError:
            pass

        if not response.ok:
            if response.status_code == 401:
                raise RuntimeError("МойСклад отклонил API-токен (401).")
            if response.status_code == 403:
                raise RuntimeError("У API-токена недостаточно прав (403).")
            if response.status_code == 429:
                raise RuntimeError("МойСклад ограничил частоту запросов (429).")
            detail = ""
            if isinstance(payload, dict):
                errors = payload.get("errors")
                if isinstance(errors, list) and errors and isinstance(errors[0], dict):
                    detail = str(errors[0].get("error") or "").strip()
                detail = detail or str(payload.get("message") or "").strip()
            message = f"Ошибка API МойСклад ({response.status_code})"
            raise RuntimeError(f"{message}: {detail}" if detail else message)
        if not isinstance(payload, dict):
            raise RuntimeError("МойСклад вернул ответ в неожиданном формате.")
        return payload

    def post_json(self, path, body):
        try:
            response = self.session.post(
                self._url(path),
                json=body,
                timeout=self.timeout,
            )
        except requests.Timeout as error:
            if self.timeout == 8:
                raise RuntimeError(
                    "Сервер МойСклад не ответил за 8 сек "
                    "(возможно, блокировка зарубежного IP Vercel)"
                ) from error
            raise RuntimeError("МойСклад не ответил вовремя. Проверьте интернет.") from error
        except requests.RequestException as error:
            raise RuntimeError(f"Не удалось подключиться к МойСклад: {error}") from error

        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not response.ok:
            details = []
            if isinstance(payload, dict):
                for item in payload.get("errors", []):
                    if isinstance(item, dict) and item.get("error"):
                        details.append(str(item["error"]))
                if not details and payload.get("message"):
                    details.append(str(payload["message"]))
            message = f"Ошибка API МойСклад ({response.status_code})"
            raise RuntimeError(f"{message}: {'; '.join(details)}" if details else message)
        if not isinstance(payload, dict):
            raise RuntimeError("МойСклад создал документ, но вернул неверный формат ответа.")
        return payload

    def get_all_entities(self, entity_path, extra_params=None):
        rows = []
        offset = 0
        while True:
            params = {"limit": PAGE_SIZE, "offset": offset}
            if extra_params:
                params.update(extra_params)
            page = self.get_json(f"entity/{entity_path}", params=params).get("rows")
            if not isinstance(page, list):
                raise RuntimeError(f"Ответ МойСклад для {entity_path} не содержит rows.")
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                return rows
            offset += len(page)

    def get_all_entities_from_href(self, href):
        rows = []
        offset = 0
        while True:
            payload = self.get_json(href, params={"limit": PAGE_SIZE, "offset": offset})
            page = payload.get("rows")
            if not isinstance(page, list):
                raise RuntimeError("Ответ МойСклад не содержит список rows.")
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                return rows
            offset += len(page)

    @staticmethod
    def find_named_entity(rows, name, label):
        matches = [
            row for row in rows
            if isinstance(row, dict)
            and entity_href(row)
            and normalize_name(row.get("name")) == normalize_name(name)
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise RuntimeError(f"В МойСклад найдено несколько {label} «{name}».")
        raise RuntimeError(f"В МойСклад не найден {label} «{name}».")

    def find_organization(self, city):
        return self.find_named_entity(
            self.get_all_entities("organization"),
            city,
            "организация",
        )

    def get_income_items_data(self):
        metadata = self.get_json("entity/paymentin/metadata")
        attributes = metadata.get("attributes")
        if isinstance(attributes, dict):
            rows = attributes.get("rows")
            if not isinstance(rows, list):
                href = (attributes.get("meta") or {}).get("href")
                rows = (
                    self.get_all_entities_from_href(href)
                    if href
                    else self.get_all_entities("paymentin/metadata/attributes")
                )
            attributes = rows
        if not isinstance(attributes, list):
            raise RuntimeError("Не удалось загрузить поля метаданных входящего платежа.")

        candidates = [
            item for item in attributes
            if isinstance(item, dict)
            and "статья" in normalize_name(item.get("name"))
            and isinstance(item.get("meta"), dict)
            and item["meta"].get("href")
            and isinstance(item.get("customEntityMeta"), dict)
            and item["customEntityMeta"].get("href")
        ]
        preferred = [item for item in candidates if "доход" in normalize_name(item.get("name"))]
        if preferred:
            candidates = preferred
        if len(candidates) != 1:
            raise RuntimeError("Не удалось однозначно определить поле статьи дохода.")
        attribute = candidates[0]
        href = attribute["customEntityMeta"]["href"].rstrip("/")
        if href.endswith("/metadata"):
            href = href[:-len("/metadata")]
        rows = self.get_all_entities_from_href(href)
        items = {
            str(item.get("name") or "").strip(): item["meta"]
            for item in rows
            if isinstance(item, dict)
            and str(item.get("name") or "").strip()
            and isinstance(item.get("meta"), dict)
            and item["meta"].get("href")
        }
        if not items:
            raise RuntimeError("В МойСклад не найдены статьи дохода.")
        return attribute["meta"], items

    def get_expense_items(self):
        return {
            str(item.get("name") or "").strip(): item["meta"]
            for item in self.get_all_entities("expenseitem")
            if isinstance(item, dict)
            and str(item.get("name") or "").strip()
            and isinstance(item.get("meta"), dict)
            and item["meta"].get("href")
        }

    def _find_store(self, city):
        expected = CITY_TO_STORE_NAME.get(city, city)
        matches = [
            row for row in self.get_all_entities("store")
            if isinstance(row, dict)
            and normalize_name(row.get("name")) == normalize_name(expected)
        ]
        if len(matches) != 1:
            raise RuntimeError(
                f"Не удалось однозначно найти склад «{expected}» для магазина «{city}»."
            )
        if not entity_href(matches[0]):
            raise RuntimeError(f"У склада «{expected}» отсутствует meta.href.")
        return matches[0]

    def _find_retail_store(self, city):
        expected = CITY_TO_RETAILSTORE_NAME.get(city, city)
        rows = self.get_all_entities("retailstore")
        matches = [
            row for row in rows
            if isinstance(row, dict)
            and normalize_name(row.get("name")) == normalize_name(expected)
            and entity_href(row)
        ]
        if not matches and city not in CITY_TO_RETAILSTORE_NAME:
            matches = [
                row for row in rows
                if isinstance(row, dict)
                and entity_href(row)
                and normalize_name(city) in normalize_name(row.get("name"))
            ]
        if len(matches) != 1:
            raise RuntimeError(
                f"Не удалось однозначно найти точку продаж «{expected}» для «{city}»."
            )
        return matches[0]

    def load_cash_values(self, city):
        retail_store = self._find_retail_store(city)
        today = datetime.now().astimezone().strftime("%Y-%m-%d")
        report = self.get_json(
            "report/money/byaccount",
            params={
                "momentFrom": f"{today} 00:00:00",
                "momentTo": f"{today} 23:59:59",
            },
        )
        rows = report.get("rows")
        if not isinstance(rows, list):
            raise RuntimeError("Отчет движения денег не содержит rows.")

        mapped_city = CITY_TO_RETAILSTORE_NAME.get(city, city)
        expected_names = tuple(dict.fromkeys(
            (f"{CASH_ACCOUNT_PREFIX}{city}", f"{CASH_ACCOUNT_PREFIX}{mapped_city}")
        ))
        expected_keys = {normalize_name(name) for name in expected_names}
        account_rows = [row for row in rows if isinstance(row, dict)]
        exact_matches = []
        flexible_matches = []
        cash_names = []
        for row in account_rows:
            account = row.get("account")
            if not isinstance(account, dict):
                account = {}
            name = str(account.get("name") or "").strip()
            normalized = normalize_name(name)
            words = set(normalized.split())
            account_number = str(account.get("accountNumber") or "").strip()
            if "наличные" in words:
                cash_names.append(name or "без названия")
            if normalized in expected_keys:
                exact_matches.append(row)
            elif (
                "наличные" in words
                and not account_number
                and any(set(key.split()).issubset(words) for key in expected_keys)
            ):
                flexible_matches.append(row)

        if len(exact_matches) == 1:
            account_row = exact_matches[0]
        elif len(exact_matches) > 1:
            raise RuntimeError(f"В отчете найдено несколько точных наличных счетов: {', '.join(cash_names)}.")
        elif len(flexible_matches) == 1:
            account_row = flexible_matches[0]
        elif len(flexible_matches) > 1:
            raise RuntimeError(f"В отчете найдено несколько подходящих счетов: {', '.join(cash_names)}.")
        else:
            found = ", ".join(cash_names) if cash_names else "нет"
            raise RuntimeError(
                f"Не найден наличный счет для «{city}». Счета со словом «наличные»: {found}."
            )
        if "balance" not in account_row:
            raise RuntimeError(f"В отчете не найден баланс наличного счета для «{city}».")
        cash_balance = cents_to_amount(account_row["balance"], "balance")

        filter_value = (
            f"moment>={today} 00:00:00;moment<={today} 23:59:59;"
            f"retailStore={entity_href(retail_store)}"
        )
        demand_rows = self.get_all_entities(
            "retaildemand",
            {"filter": filter_value, "expand": "retailStore"},
        )
        cash_sales = Decimal(0)
        for demand in demand_rows:
            if not isinstance(demand, dict):
                continue
            linked_store = demand.get("retailStore")
            linked_href = entity_href(linked_store)
            if linked_href and linked_href != entity_href(retail_store):
                continue
            demand_name = (
                str(linked_store.get("name") or "").strip()
                if isinstance(linked_store, dict)
                else ""
            )
            if demand_name and normalize_name(demand_name) != normalize_name(retail_store["name"]):
                continue
            cash_sales += cents_to_amount(demand.get("cashSum"), "cashSum")
        return cash_balance, cash_sales

    def get_stock_rows(self, city, report_name):
        groups = dict(STOCK_REPORTS).get(report_name)
        if not groups:
            raise ValueError(f"Неизвестная категория остатков: {report_name}.")
        store = self._find_store(city)
        folders = self.get_all_entities("productfolder")
        selected_hrefs = []
        expanded_hrefs = []

        def path_parts(value):
            return tuple(
                normalize_name(part)
                for part in str(value or "").replace("\\", "/").replace(">", "/").split("/")
                if part.strip()
            )

        for group in groups:
            matches = [
                folder for folder in folders
                if isinstance(folder, dict)
                and normalize_name(folder.get("name")) == normalize_name(group)
            ]
            if not matches:
                raise RuntimeError(f"В МойСклад не найдена группа товаров «{group}».")
            root_matches = [folder for folder in matches if not folder.get("pathName")]
            if root_matches:
                matches = root_matches
            else:
                min_depth = min(len(path_parts(folder.get("pathName"))) for folder in matches)
                matches = [
                    folder for folder in matches
                    if len(path_parts(folder.get("pathName"))) == min_depth
                ]
            if len(matches) != 1:
                raise RuntimeError(f"Найдено несколько папок с названием «{group}».")
            root = matches[0]
            root_path = path_parts(root.get("pathName")) + path_parts(root.get("name"))
            for folder in folders:
                if not isinstance(folder, dict):
                    continue
                folder_path = path_parts(folder.get("pathName")) + path_parts(folder.get("name"))
                if folder is not root and folder_path[:len(root_path)] != root_path:
                    continue
                href = entity_href(folder)
                if href and href not in expanded_hrefs:
                    expanded_hrefs.append(href)
            href = entity_href(root)
            if not href:
                raise RuntimeError(f"У группы «{group}» отсутствует meta.href.")
            if href not in selected_hrefs:
                selected_hrefs.append(href)

        moment = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        params = {
            "stockMode": "nonEmpty",
            "filter": ";".join(
                [*(f"productFolder={href}" for href in selected_hrefs),
                 f"store={entity_href(store)}"]
            ),
            "moment": moment,
        }
        rows = self.get_json("report/stock/all", params=params).get("rows")
        if not isinstance(rows, list):
            raise RuntimeError("Отчет остатков не содержит rows.")
        if not rows and len(expanded_hrefs) > len(selected_hrefs):
            params["filter"] = ";".join(
                [*(f"productFolder={href}" for href in expanded_hrefs),
                 f"store={entity_href(store)}"]
            )
            rows = self.get_json("report/stock/all", params=params).get("rows")
            if not isinstance(rows, list):
                raise RuntimeError("Отчет остатков не содержит rows.")

        result = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name") or "Товар без названия").strip()
            article = str(row.get("article") or row.get("code") or "").strip()
            key = entity_href(row) or str(row.get("id") or "").strip() or (name, article)
            if key in seen:
                continue
            try:
                quantity = Decimal(str(row.get("stock")))
            except InvalidOperation as error:
                raise RuntimeError(f"Некорректный остаток товара «{name}».") from error
            if not quantity.is_finite():
                raise RuntimeError(f"Некорректный остаток товара «{name}».")
            if quantity == 0:
                continue
            seen.add(key)
            result.append((f"{name} ({article})" if article else name, quantity))
        return result

    def _find_organization_account(self, organization, city):
        href = entity_href(organization).rstrip("/")
        organization_id = href.rsplit("/", 1)[-1]
        accounts = self.get_all_entities(f"organization/{organization_id}/accounts")
        expected = normalize_name(f"{CASH_ACCOUNT_PREFIX}{city}")
        matches = [
            account for account in accounts
            if isinstance(account, dict)
            and normalize_name(account.get("name")) == expected
            and entity_href(account)
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise RuntimeError(f"У организации «{city}» несколько наличных счетов.")
        return None

    def create_incoming_payment(self, city, amount, income_attr_meta, income_item_meta):
        organization = self.find_organization(city)
        account = self._find_organization_account(organization, city)
        project_matches = [
            project for project in self.get_all_entities("project")
            if isinstance(project, dict)
            and entity_href(project)
            and normalize_name(project.get("name")) == normalize_name(city)
        ]
        if len(project_matches) > 1:
            raise RuntimeError(f"Найдено несколько проектов «{city}».")
        if (
            not isinstance(income_attr_meta, dict)
            or not income_attr_meta.get("href")
            or not isinstance(income_item_meta, dict)
            or not income_item_meta.get("href")
        ):
            raise ValueError("Выберите корректную статью дохода.")
        body = {
            "organization": {"meta": organization["meta"]},
            "agent": {"meta": organization["meta"]},
            "description": "перемещение дс",
            "attributes": [{
                "meta": income_attr_meta,
                "value": {"meta": income_item_meta},
            }],
            "sum": amount_to_cents(amount),
            "applicable": True,
        }
        if project_matches:
            body["project"] = {"meta": project_matches[0]["meta"]}
        if account:
            body["organizationAccount"] = {"meta": account["meta"]}
        return self.post_json("entity/paymentin", body)

    def create_outgoing_payment(self, city, expense_meta, amount, comment=""):
        organization = self.find_organization(city)
        agent_name = f"Расходы {city}"
        agent = self.find_named_entity(
            self.get_all_entities("counterparty"),
            agent_name,
            "контрагент",
        )
        if not isinstance(expense_meta, dict) or not expense_meta.get("href"):
            raise ValueError("Выберите статью расходов.")
        body = {
            "organization": {"meta": organization["meta"]},
            "agent": {"meta": agent["meta"]},
            "expenseItem": {"meta": expense_meta},
            "sum": amount_to_cents(amount),
            "applicable": True,
        }
        comment = str(comment or "").strip()
        if comment:
            body["description"] = comment
        return self.post_json("entity/paymentout", body)
