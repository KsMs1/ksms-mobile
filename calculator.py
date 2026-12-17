import json
import os
import queue
import re
import sys
import threading
import tkinter as tk
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tkinter import messagebox, ttk

import requests


API_BASE_URL = "https://api.moysklad.ru/api/remap/1.2"
PAGE_SIZE = 1000
CASH_ACCOUNT_PREFIX = "Наличные "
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
NUMBER_PATTERN = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)\Z")


def get_config_path():
    """Возвращает постоянный путь к локальному файлу настроек."""
    if getattr(sys, "frozen", False):
        return Path(os.path.dirname(sys.executable)) / "config.json"

    app_data = os.environ.get("APPDATA")
    if app_data:
        config_directory = Path(app_data) / "KS-MS"
    else:
        config_directory = Path.home() / ".ks-ms"
    return config_directory / "config.json"


def get_legacy_config_path():
    """Возвращает прежний путь настроек для переноса сохраненного токена."""
    app_data = os.environ.get("APPDATA")
    if app_data:
        return Path(app_data) / "MoySkladCashCollector" / "config.json"
    return Path.home() / ".moysklad-cash-collector" / "config.json"


def load_saved_token():
    """Читает сохраненный токен; отсутствующий файл означает пустую настройку."""
    config = load_config()
    token = config.get("api_token", "")
    if not isinstance(token, str):
        raise ValueError("Поле api_token в config.json должно быть строкой.")
    return token.strip()


def load_config():
    """Загружает настройки, сохраняя обратную совместимость со старым config.json."""
    config_path = get_config_path()
    if not config_path.exists():
        legacy_path = get_legacy_config_path()
        if not legacy_path.exists():
            return {}
        config_path = legacy_path

    with config_path.open("r", encoding="utf-8") as config_file:
        config = json.load(config_file)
    if not isinstance(config, dict):
        raise ValueError("Файл config.json должен содержать JSON-объект.")
    return config


def save_settings(token):
    """Обновляет настройки, не теряя остальные значения старого конфига."""
    config_path = get_config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config = load_config()
    config["api_token"] = token
    save_config(config, config_path)


def save_config(config, config_path=None):
    """Сохраняет JSON атомарно, чтобы не потерять токен при записи истории."""
    config_path = config_path or get_config_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = config_path.with_suffix(".tmp")
    with temporary_path.open("w", encoding="utf-8") as config_file:
        json.dump(config, config_file, ensure_ascii=False, indent=2)
    temporary_path.replace(config_path)


def format_amount(amount):
    """Форматирует денежное значение без лишних нулей в дробной части."""
    return format(amount.normalize(), "f")


def cents_to_amount(value, field_name):
    """Преобразует значение API из копеек в рубли с точностью Decimal."""
    try:
        cents = Decimal(str(value if value is not None else 0))
    except InvalidOperation as error:
        raise ValueError(
            f"МойСклад вернул некорректное значение в поле «{field_name}»."
        ) from error
    if not cents.is_finite():
        raise ValueError(
            f"МойСклад вернул некорректное значение в поле «{field_name}»."
        )
    return cents / Decimal(100)


def reference_href(reference):
    """Извлекает ссылку сущности из объекта API, если она присутствует."""
    if not isinstance(reference, dict):
        return ""
    meta = reference.get("meta")
    if isinstance(meta, dict):
        return meta.get("href", "")
    return reference.get("href", "")


def entity_name(reference):
    """Извлекает имя ссылки на сущность из ответа API."""
    if isinstance(reference, dict):
        return str(reference.get("name", "")).strip()
    if isinstance(reference, str):
        return reference.strip()
    return ""


class MoySkladClient:
    """Небольшой клиент API МойСклад для загрузки данных инкассации."""

    def __init__(self, token, session=None):
        self.session = session or requests.Session()
        self.last_http_status = None
        self.session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json;charset=utf-8",
                "Accept-Encoding": "gzip",
            }
        )

    def get_json(self, path, params=None):
        """Выполняет GET-запрос и преобразует ошибки API в понятные сообщения."""
        url = f"{API_BASE_URL}/{path.lstrip('/')}"
        try:
            response = self.session.get(url, params=params, timeout=(10, 45))
        except requests.Timeout as error:
            raise RuntimeError(
                "МойСклад не ответил вовремя. Проверьте подключение к интернету."
            ) from error
        except requests.RequestException as error:
            raise RuntimeError(
                f"Не удалось подключиться к МойСклад: {error}"
            ) from error

        self.last_http_status = response.status_code
        try:
            payload = response.json()
        except ValueError:
            payload = None

        if not response.ok:
            if response.status_code == 401:
                raise RuntimeError(
                    "МойСклад отклонил токен (401). Проверьте API-токен."
                )
            if response.status_code == 403:
                raise RuntimeError(
                    "У токена нет прав на чтение необходимых данных (403)."
                )
            if response.status_code == 429:
                raise RuntimeError(
                    "МойСклад ограничил частоту запросов (429). Повторите позже."
                )

            detail = ""
            if isinstance(payload, dict):
                errors = payload.get("errors")
                if isinstance(errors, list) and errors:
                    first_error = errors[0]
                    if isinstance(first_error, dict):
                        detail = str(first_error.get("error", "")).strip()
                if not detail:
                    detail = str(payload.get("message", "")).strip()
            message = f"Ошибка API МойСклад ({response.status_code})"
            if detail:
                message += f": {detail}"
            raise RuntimeError(message)

        if not isinstance(payload, dict):
            raise RuntimeError("МойСклад вернул ответ в неожиданном формате.")
        return payload

    def post_json(self, path, body):
        """Создает документ через API и сохраняет подробности ошибки сервера."""
        url = f"{API_BASE_URL}/{path.lstrip('/')}"
        try:
            response = self.session.post(url, json=body, timeout=(10, 45))
        except requests.Timeout as error:
            raise RuntimeError(
                "МойСклад не ответил вовремя. Проверьте подключение к интернету."
            ) from error
        except requests.RequestException as error:
            raise RuntimeError(
                f"Не удалось подключиться к МойСклад: {error}"
            ) from error

        try:
            payload = response.json()
        except ValueError:
            payload = None

        if not response.ok:
            details = []
            if isinstance(payload, dict):
                errors = payload.get("errors", [])
                if isinstance(errors, list):
                    for item in errors:
                        if isinstance(item, dict):
                            text = str(item.get("error", "")).strip()
                            code = item.get("code")
                            if text:
                                details.append(
                                    f"{text} (код {code})" if code else text
                                )
                if not details:
                    message = str(payload.get("message", "")).strip()
                    if message:
                        details.append(message)
            detail_text = "; ".join(details)
            error_message = f"Ошибка API МойСклад ({response.status_code})"
            if detail_text:
                error_message += f": {detail_text}"
            raise RuntimeError(error_message)

        if not isinstance(payload, dict):
            raise RuntimeError(
                "МойСклад создал документ, но вернул ответ в неожиданном формате."
            )
        return payload

    def get_all_entities(self, entity_path, extra_params=None):
        """Загружает все страницы списка сущностей через limit/offset."""
        all_rows = []
        offset = 0
        while True:
            params = {"limit": PAGE_SIZE, "offset": offset}
            if extra_params:
                params.update(extra_params)
            payload = self.get_json(
                f"entity/{entity_path}",
                params=params,
            )
            rows = payload.get("rows")
            if not isinstance(rows, list):
                raise RuntimeError(
                    f"Ответ МойСклад для {entity_path} не содержит список rows."
                )
            all_rows.extend(rows)
            if len(rows) < PAGE_SIZE:
                return all_rows
            offset += PAGE_SIZE

    @staticmethod
    def normalize_entity_name(name):
        """Нормализует пробелы и регистр перед точным сравнением имени."""
        return " ".join(str(name or "").split()).casefold()

    def get_exact_entity_matches(self, entity_path, expected_name, label):
        """Получает результаты точного фильтра name и проверяет имя локально."""
        payload = self.get_json(
            f"entity/{entity_path}",
            params={
                "filter": f"name={expected_name}",
                "limit": PAGE_SIZE,
            },
        )
        rows = payload.get("rows")
        if not isinstance(rows, list):
            raise RuntimeError(
                f"Ответ МойСклад для {label} не содержит список rows."
            )

        matches_by_href = {}
        for row in rows:
            if (
                isinstance(row, dict)
                and reference_href(row)
                and self.normalize_entity_name(row.get("name"))
                == self.normalize_entity_name(expected_name)
            ):
                matches_by_href[reference_href(row)] = row
        return list(matches_by_href.values())

    def find_exact_entity(self, entity_path, expected_name, label):
        """Требует ровно одну сущность с заданным именем."""
        matches = self.get_exact_entity_matches(
            entity_path,
            expected_name,
            label,
        )
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise RuntimeError(
                f"В МойСклад не найдена {label} «{expected_name}»."
            )
        raise RuntimeError(
            f"В МойСклад найдено несколько {label} «{expected_name}»."
        )

    def find_organization(self, city):
        """Ищет организацию по точному имени без учета регистра и пробелов."""
        organizations = self.get_all_entities("organization")
        requested = str(city or "").strip().lower()
        matches = [
            row
            for row in organizations
            if isinstance(row, dict)
            and reference_href(row)
            and str(row.get("name") or "").strip().lower() == requested
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise RuntimeError(
                f"Найдено несколько организаций с названием «{city}»."
            )
        names = sorted(
            str(row.get("name", "")).strip()
            for row in organizations
            if isinstance(row, dict) and str(row.get("name", "")).strip()
        )
        found = ", ".join(names) if names else "нет"
        raise RuntimeError(
            f"В МойСклад не найдена организация «{city}». "
            f"Найденные организации: {found}."
        )

    def find_organization_account(self, organization, city):
        """Выбирает счёт организации: наличный по городу или единственный."""
        organization_href = reference_href(organization).rstrip("/")
        organization_prefix = f"{API_BASE_URL}/entity/organization/"
        relative_prefix = "/api/remap/1.2/entity/organization/"
        if organization_href.startswith(organization_prefix):
            organization_id = organization_href[len(organization_prefix):].split(
                "/",
                1,
            )[0]
        elif organization_href.startswith(relative_prefix):
            organization_id = organization_href[len(relative_prefix):].split(
                "/",
                1,
            )[0]
        else:
            raise RuntimeError(
                "Ссылка на организацию имеет неожиданный формат; "
                "невозможно получить её счета."
            )

        accounts = self.get_all_entities(
            f"organization/{organization_id}/accounts"
        )
        valid_accounts = [
            account
            for account in accounts
            if isinstance(account, dict) and reference_href(account)
        ]
        if not valid_accounts:
            return None

        cash_account_name = f"Наличные {city}"
        normalized_cash_name = self.normalize_entity_name(cash_account_name)
        exact_cash_accounts = [
            account
            for account in valid_accounts
            if self.normalize_entity_name(account.get("name"))
            == normalized_cash_name
        ]
        if len(exact_cash_accounts) == 1:
            return exact_cash_accounts[0]
        if len(exact_cash_accounts) > 1:
            raise RuntimeError(
                f"У организации «{city}» найдено несколько счетов "
                f"«{cash_account_name}»."
            )

        cash_accounts = [
            account
            for account in valid_accounts
            if "наличные"
            in self.normalize_entity_name(account.get("name"))
        ]
        if len(cash_accounts) == 1:
            return cash_accounts[0]
        if len(cash_accounts) > 1:
            raise RuntimeError(
                f"У организации «{city}» найдено несколько наличных счетов; "
                "укажите однозначное название счета."
            )

        non_bank_accounts = [
            account
            for account in valid_accounts
            if not str(account.get("accountNumber") or "").strip()
        ]
        if len(non_bank_accounts) == 1:
            return non_bank_accounts[0]
        if len(valid_accounts) == 1:
            return valid_accounts[0]
        account_names = ", ".join(
            str(account.get("name", "")).strip() or "без названия"
            for account in valid_accounts
        )
        raise RuntimeError(
            f"Не удалось однозначно выбрать счет организации «{city}»: "
            f"{account_names}."
        )

    def prepare_incoming_payment(self, city):
        """Находит реквизиты платежа по точному названию выбранного города."""
        organization = self.find_organization(city)
        organization_account = self.find_organization_account(
            organization,
            city,
        )

        # Выбранный город — наша организация; ее meta используется и как agent.
        agent = organization
        requested_name = str(city or "").strip().lower()
        projects = self.get_all_entities("project")
        project_matches = [
            row
            for row in projects
            if isinstance(row, dict)
            and reference_href(row)
            and str(row.get("name") or "").strip().lower() == requested_name
        ]
        if len(project_matches) > 1:
            raise RuntimeError(
                f"В МойСклад найдено несколько проектов «{city}»."
            )
        project = project_matches[0] if project_matches else None

        income_item_name = "Перемещение денег между счетами"
        income_item = None

        def find_income_item(rows):
            """Ищет статью по точному названию, затем по ключевой фразе."""
            named_items = [
                item
                for item in rows
                if isinstance(item, dict)
                and isinstance(item.get("meta"), dict)
                and item["meta"].get("href")
                and str(item.get("name") or "").strip()
            ]
            exact = [
                item
                for item in named_items
                if str(item["name"]).strip().lower()
                == income_item_name.lower()
            ]
            if len(exact) == 1:
                return exact[0]
            if len(exact) > 1:
                raise RuntimeError(
                    f"В МойСклад найдено несколько статей "
                    f"«{income_item_name}»."
                )
            partial = [
                item
                for item in named_items
                if "перемещение денег"
                in str(item["name"]).strip().lower()
            ]
            if len(partial) == 1:
                return partial[0]
            if len(partial) > 1:
                raise RuntimeError(
                    "В МойСклад найдено несколько статей, содержащих "
                    "«Перемещение денег»."
                )
            return None

        # Загружаем все страницы без фильтров: нужная статья может быть
        # не на первой странице справочника.
        income_items = self.get_all_entities("expenseitem")
        income_item = find_income_item(income_items)
        income_item_lookup_errors = []

        if income_item is None:
            try:
                income_item = find_income_item(
                    self.get_all_entities("customentity")
                )
            except RuntimeError as error:
                income_item_lookup_errors.append(str(error))

        if income_item is None:
            try:
                reference_docs = self.get_all_entities(
                    "paymentin",
                    extra_params={
                        "filter": "name=01950",
                        "order": "moment,desc",
                    },
                )
                reference_doc = next(
                    (
                        doc
                        for doc in reference_docs
                        if isinstance(doc, dict)
                        and isinstance(doc.get("attributes"), list)
                    ),
                    None,
                )
                if reference_doc is not None:
                    for attribute in reference_doc["attributes"]:
                        if not isinstance(attribute, dict):
                            continue
                        attribute_name = str(
                            attribute.get("name") or ""
                        ).strip().lower()
                        value = attribute.get("value")
                        value_name = (
                            str(value.get("name") or value.get("value") or "")
                            if isinstance(value, dict)
                            else str(value or "")
                        ).strip().lower()
                        article_label = f"{attribute_name} {value_name}"
                        if (
                            "перемещение денег" not in article_label
                            and "expenseitem" not in article_label
                            and "incomeitem" not in article_label
                            and "статья дохода" not in article_label
                        ):
                            continue
                        candidates = [value, attribute]
                        for candidate in candidates:
                            if not isinstance(candidate, dict):
                                continue
                            meta = candidate.get("meta")
                            if (
                                isinstance(meta, dict)
                                and meta.get("href")
                                and (
                                    str(meta.get("type") or "").lower()
                                    in ("expenseitem", "incomeitem")
                                    or "/expenseitem/" in str(meta.get("href"))
                                    or "/incomeitem/" in str(meta.get("href"))
                                )
                            ):
                                income_item = {
                                    "name": value_name
                                    or attribute_name
                                    or income_item_name,
                                    "meta": meta,
                                }
                                break
                        if income_item is not None:
                            break
            except RuntimeError as error:
                income_item_lookup_errors.append(str(error))

        if income_item is None:
            detail = (
                f"HTTP-код последнего ответа API: "
                f"{self.last_http_status if self.last_http_status is not None else 'не получен'}."
            )
            if income_item_lookup_errors:
                detail += f" Дополнительная диагностика: {income_item_lookup_errors[-1]}"
            raise RuntimeError(
                f"Не найдена обязательная статья дохода "
                f"«{income_item_name}». {detail}"
            )

        return {
            "organization": organization,
            "organizationAccount": organization_account,
            "agent": agent,
            "project": project,
            "income_item": income_item,
            "organization_name": entity_name(organization) or city,
            "agent_name": str(agent.get("name", "")).strip(),
            "income_item_name": str(income_item.get("name") or income_item_name).strip(),
            "project_name": (
                str(project.get("name", "")).strip()
                if project
                else "не найден"
            ),
        }

    @staticmethod
    def find_payment_entity(rows, requested_name, entity_label):
        """Ищет связанный объект по точному имени или уникальному вхождению."""
        valid_rows = [
            row
            for row in rows
            if isinstance(row, dict)
            and str(row.get("name", "")).strip()
            and reference_href(row)
        ]
        requested = requested_name.strip().casefold()
        exact_matches = [
            row
            for row in valid_rows
            if str(row.get("name", "")).strip().casefold() == requested
        ]
        if len(exact_matches) == 1:
            return exact_matches[0]
        if len(exact_matches) > 1:
            raise RuntimeError(
                f"Найдено несколько объектов «{requested_name}» "
                f"типа «{entity_label}»."
            )

        contains_matches = [
            row
            for row in valid_rows
            if requested in str(row.get("name", "")).strip().casefold()
        ]
        if len(contains_matches) == 1:
            return contains_matches[0]

        available_names = sorted(
            {str(row.get("name", "")).strip() for row in valid_rows}
        )
        names_text = ", ".join(available_names) if available_names else "нет"
        if len(contains_matches) > 1:
            matching_names = ", ".join(
                str(row.get("name", "")).strip() for row in contains_matches
            )
            raise RuntimeError(
                f"Для «{requested_name}» найдено несколько {entity_label}: "
                f"{matching_names}."
            )
        raise RuntimeError(
            f"В МойСклад не найдена {entity_label} «{requested_name}». "
            f"Найденные названия: {names_text}."
        )

    def create_incoming_payment(self, payment_references, sum_cents):
        """Создает платеж по заранее проверенным связям и сумме в копейках."""
        organization_meta = payment_references["organization"].get("meta")
        agent_meta = payment_references["agent"].get("meta")
        income_item_meta = payment_references["income_item"].get("meta")
        if (
            not isinstance(organization_meta, dict)
            or not organization_meta.get("href")
            or not isinstance(agent_meta, dict)
            or not agent_meta.get("href")
            or not isinstance(income_item_meta, dict)
            or not income_item_meta.get("href")
        ):
            raise ValueError(
                "У организации, агента или статьи отсутствует исходная meta.href."
            )
        # Передаем оригинальные meta API без подмены типов сущностей.
        body = {
            "organization": {"meta": organization_meta},
            "agent": {"meta": agent_meta},
            "expenseItem": {"meta": income_item_meta},
            "sum": sum_cents,
            "applicable": True,
        }
        project = payment_references.get("project")
        if project is not None:
            project_href = reference_href(project)
            if not project_href:
                raise ValueError(
                    "У проекта отсутствует ссылка meta.href."
                )
            body["project"] = {
                "meta": {
                    "href": project_href,
                    "type": "project",
                    "mediaType": "application/json",
                }
            }
        organization_account = payment_references.get("organizationAccount")
        if organization_account is not None:
            account_meta = organization_account.get("meta")
            if not isinstance(account_meta, dict) or not account_meta.get("href"):
                raise ValueError(
                    "У счета организации отсутствует ссылка meta.href."
                )
            body["organizationAccount"] = {"meta": account_meta}
        try:
            return self.post_json("entity/paymentin", body)
        except RuntimeError as error:
            error_text = str(error).casefold()
            field_is_unknown = (
                "expenseitem" in error_text
                and any(
                    marker in error_text
                    for marker in (
                        "неизвест",
                        "не поддерж",
                        "неподдерж",
                        "не существует",
                        "недопуст",
                        "unknown",
                        "unsupported",
                        "not supported",
                        "invalid field",
                    )
                )
            )
            if not field_is_unknown:
                raise

            # Если API не знает expenseItem, повторяем запрос с альтернативным
            # именем incomeItem, сохраняя ровно ту же meta статьи.
            retry_body = dict(body)
            retry_body.pop("expenseItem")
            retry_body["incomeItem"] = {"meta": income_item_meta}
            return self.post_json("entity/paymentin", retry_body)

    @staticmethod
    def find_retail_store(rows, city):
        """Находит точку по точному имени, затем по уникальному вхождению города."""
        named_rows = [
            row
            for row in rows
            if isinstance(row, dict)
            and str(row.get("name", "")).strip()
            and reference_href(row)
        ]
        exact_matches = [
            row for row in named_rows
            if str(row.get("name", "")).strip().casefold() == city.casefold()
        ]
        if len(exact_matches) == 1:
            return exact_matches[0]
        if len(exact_matches) > 1:
            matches = ", ".join(str(row.get("name", "")).strip() for row in exact_matches)
            raise RuntimeError(
                f"Найдено несколько точек продаж с названием «{city}»: {matches}."
            )

        contains_matches = [
            row for row in named_rows
            if city.casefold() in str(row.get("name", "")).strip().casefold()
        ]
        if len(contains_matches) == 1:
            return contains_matches[0]
        if len(contains_matches) > 1:
            matches = ", ".join(
                str(row.get("name", "")).strip() for row in contains_matches
            )
            raise RuntimeError(
                f"Для города «{city}» найдено несколько точек продаж: {matches}. "
                "Уточните название точки в МойСклад."
            )

        available_names = sorted(
            {str(row.get("name", "")).strip() for row in named_rows}
        )
        names_text = ", ".join(available_names) if available_names else "нет"
        raise RuntimeError(
            f"Не найдена точка продаж для города «{city}». "
            f"Найденные названия: {names_text}."
        )

    def get_retail_demands(self, store_href, start_moment, end_moment):
        """Загружает документы розничных продаж за сегодняшний период."""
        filter_value = (
            f"moment>={start_moment};moment<={end_moment};"
            f"retailStore={store_href}"
        )
        all_rows = []
        offset = 0
        while True:
            payload = self.get_json(
                "entity/retaildemand",
                params={
                    "filter": filter_value,
                    "expand": "retailStore",
                    "limit": PAGE_SIZE,
                    "offset": offset,
                },
            )
            rows = payload.get("rows")
            if not isinstance(rows, list):
                raise RuntimeError(
                    "Ответ МойСклад для розничных продаж "
                    "не содержит список rows."
                )
            all_rows.extend(rows)
            if len(rows) < PAGE_SIZE:
                return all_rows
            offset += len(rows)

    def load_cash_values(self, city):
        """Загружает баланс кассы и розничные продажи для выбранного города."""
        retail_store = self.find_retail_store(
            self.get_all_entities("retailstore"),
            city,
        )

        now = datetime.now().astimezone()
        today = now.strftime("%Y-%m-%d")
        moment_from = f"{today} 00:00:00"
        moment_to = f"{today} 23:59:59"
        report = self.get_json(
            "report/money/byaccount",
            params={
                "momentFrom": moment_from,
                "momentTo": moment_to,
            },
        )
        report_rows = report.get("rows")
        if not isinstance(report_rows, list):
            raise RuntimeError(
                "Отчет движения денег не содержит список строк (rows)."
            )

        account_rows = [row for row in report_rows if isinstance(row, dict)]
        selected_row = None
        account_names = []
        expected_account_name = f"{CASH_ACCOUNT_PREFIX}{city}"
        for row in account_rows:
            account = row.get("account", {})
            if not isinstance(account, dict):
                account = {}
            account_name = str(account.get("name", "")).strip()
            account_names.append(account_name or "без названия")
            account_number = account.get("accountNumber")
            account_number_text = (
                str(account_number).strip() if account_number is not None else ""
            )

            balance_value = row.get("balance")
            try:
                balance_display = format(
                    cents_to_amount(balance_value, "balance"), ".2f"
                )
            except ValueError:
                balance_display = str(balance_value)
            if sys.stdout is not None:
                print(
                    f"{account_name} | {account_number_text} | "
                    f"{balance_display}",
                    flush=True,
                )

            if selected_row is None and account_name == expected_account_name:
                selected_row = row

        if selected_row is None:
            names_text = ", ".join(account_names) if account_names else "нет"
            raise RuntimeError(
                f"В отчете МойСклад не найден счет «{expected_account_name}». "
                f"Найденные счета: {names_text}."
            )
        if "balance" not in selected_row:
            raise RuntimeError(
                f"В строке счета «{expected_account_name}» не найден баланс."
            )
        cash_balance = cents_to_amount(selected_row["balance"], "balance")

        demands = self.get_retail_demands(
            reference_href(retail_store),
            moment_from,
            moment_to,
        )
        target_store_href = reference_href(retail_store)
        cash_sales = Decimal(0)
        for demand in demands:
            if not isinstance(demand, dict):
                continue
            demand_store = demand.get("retailStore")
            demand_store_href = reference_href(demand_store)
            demand_store_name = entity_name(demand_store)
            if demand_store_href and demand_store_href != target_store_href:
                continue
            if (
                demand_store_name
                and demand_store_name.casefold()
                != str(retail_store.get("name", "")).strip().casefold()
            ):
                continue

            cash_sales += cents_to_amount(demand.get("cashSum"), "cashSum")

        return cash_balance, cash_sales


def main():
    root = tk.Tk()
    root.title("KS-MS")
    root.tk.call("tk", "appname", "KS-MS")
    root.resizable(False, False)
    root.configure(background="#f3f5f8")

    window_width = 560
    window_height = 760
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    position_x = (screen_width - window_width) // 2
    position_y = (screen_height - window_height) // 2
    root.geometry(
        f"{window_width}x{window_height}+{position_x}+{position_y}"
    )

    background_color = "#f3f5f8"
    text_color = "#202938"
    muted_color = "#667085"
    accent_color = "#2563eb"
    error_color = "#c62828"
    success_color = "#16803c"

    style = ttk.Style(root)
    style.configure("App.TFrame", background=background_color)
    style.configure(
        "Title.TLabel",
        background=background_color,
        foreground=text_color,
        font=("Segoe UI", 19, "bold"),
    )
    style.configure(
        "Description.TLabel",
        background=background_color,
        foreground=muted_color,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Field.TLabel",
        background=background_color,
        foreground=text_color,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Section.TLabel",
        background=background_color,
        foreground=text_color,
        font=("Segoe UI", 11, "bold"),
    )
    style.configure(
        "ResultCaption.TLabel",
        background=background_color,
        foreground=muted_color,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Result.TLabel",
        background=background_color,
        foreground=accent_color,
        font=("Segoe UI", 25, "bold"),
    )
    style.configure(
        "Action.TButton",
        font=("Segoe UI", 10, "bold"),
        padding=(12, 9),
    )
    style.configure(
        "Secondary.TButton",
        font=("Segoe UI", 10),
        padding=(12, 9),
    )

    content = ttk.Frame(root, style="App.TFrame", padding=(32, 25))
    content.pack(fill="both", expand=True)

    ttk.Label(
        content,
        text="KS-MS",
        style="Title.TLabel",
    ).pack(anchor="w")
    ttk.Label(
        content,
        text="Загрузите наличные данные из МойСклад и введите остаток",
        style="Description.TLabel",
        wraplength=480,
    ).pack(anchor="w", pady=(4, 17))

    ttk.Label(
        content,
        text="Подключение к МойСклад",
        style="Section.TLabel",
    ).pack(anchor="w", pady=(0, 7))

    token_row = ttk.Frame(content, style="App.TFrame")
    token_row.pack(fill="x")
    token_entry = ttk.Entry(
        token_row,
        font=("Segoe UI", 10),
        show="*",
    )
    token_entry.pack(side="left", fill="x", expand=True, ipady=5)

    def set_status(message, color=muted_color):
        status_label.config(text=message, foreground=color)

    def save_token_from_field():
        token = token_entry.get().strip()
        if not token:
            set_status("Введите API-токен МойСклад.", error_color)
            token_entry.focus_set()
            return
        try:
            save_settings(token)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            set_status(f"Не удалось сохранить настройки: {error}", error_color)
            return
        set_status("Настройки сохранены в локальный config.json.", success_color)

    save_button = ttk.Button(
        token_row,
        text="Сохранить",
        style="Secondary.TButton",
        command=save_token_from_field,
    )
    save_button.pack(side="left", padx=(8, 0))

    ttk.Label(
        content,
        text="Токен хранится локально в файле config.json.",
        style="Description.TLabel",
    ).pack(anchor="w", pady=(5, 8))

    city_row = ttk.Frame(content, style="App.TFrame")
    city_row.pack(fill="x", pady=(0, 9))
    ttk.Label(
        city_row,
        text="Город / Касса:",
        style="Field.TLabel",
        width=38,
    ).pack(side="left")
    city_combo = ttk.Combobox(
        city_row,
        values=CITIES,
        state="readonly",
        font=("Segoe UI", 10),
    )
    city_combo.set(CITIES[0])
    city_combo.pack(side="right", fill="x", expand=True, ipady=4)

    entries = []
    field_definitions = (
        ("Наличные Веб", "cash_balance"),
        ("Наличные Пр.Касса", "cash_sales"),
        ("Инкассировано", "remaining"),
    )
    for label_text, _field_name in field_definitions:
        row = ttk.Frame(content, style="App.TFrame")
        row.pack(fill="x", pady=5)
        ttk.Label(
            row,
            text=label_text,
            style="Field.TLabel",
            width=38,
        ).pack(side="left")
        entry = ttk.Entry(row, font=("Segoe UI", 11))
        entry.pack(side="right", fill="x", expand=True, ipady=5)
        entries.append(entry)

    ttk.Separator(content).pack(fill="x", pady=(16, 13))
    ttk.Label(
        content,
        text="Итого к сдаче",
        style="ResultCaption.TLabel",
    ).pack(anchor="center")
    result_label = ttk.Label(
        content,
        text="—",
        style="Result.TLabel",
        anchor="center",
    )
    result_label.pack(fill="x", pady=(3, 0))

    error_label = tk.Label(
        content,
        text="",
        background=background_color,
        foreground=error_color,
        font=("Segoe UI", 9),
        wraplength=480,
        justify="center",
    )
    error_label.pack(fill="x", pady=(2, 0))

    def parse_entry(entry, field_name):
        """Преобразует пользовательский ввод в Decimal; пустое поле — ноль."""
        raw_value = entry.get().strip()
        if not raw_value:
            return Decimal(0)
        normalized_value = raw_value.replace(",", ".")
        if not NUMBER_PATTERN.fullmatch(normalized_value):
            raise ValueError(
                f"В поле «{field_name}» введите целое или дробное число."
            )
        try:
            return Decimal(normalized_value)
        except InvalidOperation as error:
            raise ValueError(
                f"В поле «{field_name}» введите корректное число."
            ) from error

    def calculate(_event=None):
        error_label.config(text="")
        try:
            cash_balance = parse_entry(entries[0], field_definitions[0][0])
            cash_sales = parse_entry(entries[1], field_definitions[1][0])
            remaining = parse_entry(entries[2], field_definitions[2][0])
        except ValueError as error:
            result_label.config(text="—")
            error_label.config(text=str(error))
            return "break"

        result = cash_balance + cash_sales - remaining
        result_label.config(text=format_amount(result))
        return "break"

    result_queue = queue.Queue()
    loaded_city = {"value": None}
    last_payout = {"key": None}

    def begin_data_load():
        token = token_entry.get().strip()
        if not token:
            set_status("Введите API-токен МойСклад.", error_color)
            token_entry.focus_set()
            return
        city = city_combo.get()
        if not city:
            set_status("Выберите город / кассу.", error_color)
            city_combo.focus_set()
            return
        try:
            save_settings(token)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            set_status(f"Не удалось сохранить настройки: {error}", error_color)
            return

        loaded_city["value"] = None
        load_button.config(state="disabled")
        save_button.config(state="disabled")
        payout_button.config(state="disabled")
        city_combo.config(state="disabled")
        set_status("Загрузка данных из МойСклад...", accent_color)

        def worker():
            client = None
            try:
                client = MoySkladClient(token)
                values = client.load_cash_values(city)
            except (
                ArithmeticError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                values = None
                data_error = str(error)
            else:
                data_error = ""

            result_queue.put(
                (
                    "data_loaded",
                    (city, values, data_error),
                )
            )

        threading.Thread(target=worker, daemon=True).start()

    load_button = ttk.Button(
        content,
        text="Обновить данные из МойСклад",
        style="Action.TButton",
        command=begin_data_load,
    )
    load_button.pack(fill="x", pady=(12, 3))

    def begin_payout():
        city = city_combo.get()
        if loaded_city["value"] != city:
            messagebox.showwarning(
                "Нет актуальных данных",
                "Сначала загрузите данные для выбранного города.",
                parent=root,
            )
            return
        try:
            cash_sales = parse_entry(entries[1], field_definitions[1][0])
        except ValueError as error:
            messagebox.showwarning(
                "Некорректная сумма",
                str(error),
                parent=root,
            )
            return
        if cash_sales <= 0:
            messagebox.showwarning(
                "Нет суммы для входящего платежа",
                "Сумма «Наличные Пр.Касса» должна быть больше 0 руб. "
                "Документ не создан.",
                parent=root,
            )
            return
        payout_key = (city, cash_sales)
        if last_payout["key"] == payout_key:
            messagebox.showwarning(
                "Входящий платеж уже создан",
                "Входящий платеж с этой суммой для выбранного города "
                "уже создан. Проверьте документ, прежде чем отправлять повторно.",
                parent=root,
            )
            return

        token = token_entry.get().strip()
        if not token:
            messagebox.showwarning(
                "Не указан токен",
                "Введите API-токен МойСклад.",
                parent=root,
            )
            token_entry.focus_set()
            return

        amount_cents = int(round(cash_sales * 100))
        if amount_cents <= 0:
            messagebox.showwarning(
                "Слишком маленькая сумма",
                "Сумма после перевода в копейки равна 0. Документ не создан.",
                parent=root,
            )
            return
        try:
            save_settings(token)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            messagebox.showerror(
                "Ошибка настроек",
                f"Не удалось сохранить настройки: {error}",
                parent=root,
            )
            return

        load_button.config(state="disabled")
        save_button.config(state="disabled")
        payout_button.config(state="disabled")
        city_combo.config(state="disabled")
        token_entry.config(state="disabled")
        set_status("Поиск реквизитов входящего платежа...", accent_color)

        def find_payment_references_worker():
            try:
                references = MoySkladClient(token).prepare_incoming_payment(city)
                result_queue.put(
                    (
                        "payment_references_found",
                        (
                            city,
                            cash_sales,
                            amount_cents,
                            references,
                            token,
                            payout_key,
                        ),
                    )
                )
            except (
                ArithmeticError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                result_queue.put(("payment_references_error", str(error)))

        threading.Thread(
            target=find_payment_references_worker,
            daemon=True,
        ).start()

    def create_confirmed_payout(
        amount_cents,
        payment_references,
        token,
        payout_key,
    ):
        """Создает платеж только после явного подтверждения пользователя."""
        load_button.config(state="disabled")
        save_button.config(state="disabled")
        payout_button.config(state="disabled")
        city_combo.config(state="disabled")
        token_entry.config(state="disabled")
        set_status("Создание входящего платежа...", accent_color)

        def worker():
            try:
                payment = MoySkladClient(token).create_incoming_payment(
                    payment_references,
                    amount_cents,
                )
                result_queue.put(("payout_success", (payment, payout_key)))
            except (
                ArithmeticError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                result_queue.put(("payout_error", str(error)))

        threading.Thread(target=worker, daemon=True).start()

    def restore_request_controls():
        load_button.config(state="normal")
        save_button.config(state="normal")
        payout_button.config(state="normal")
        city_combo.config(state="readonly")
        token_entry.config(state="normal")

    payout_button = ttk.Button(
        content,
        text="Входящий платеж",
        style="Action.TButton",
        command=begin_payout,
    )
    payout_button.pack(fill="x", pady=(5, 3))

    city_combo.bind(
        "<<ComboboxSelected>>",
        lambda _event: begin_data_load(),
    )

    def clear_fields():
        for entry in entries:
            entry.delete(0, tk.END)
        result_label.config(text="—")
        error_label.config(text="")
        set_status("Поля очищены.", muted_color)
        entries[0].focus_set()

    action_row = ttk.Frame(content, style="App.TFrame")
    action_row.pack(fill="x", pady=(8, 6))
    ttk.Button(
        action_row,
        text="Рассчитать",
        style="Action.TButton",
        command=calculate,
    ).pack(side="left", fill="x", expand=True, padx=(0, 6))
    ttk.Button(
        action_row,
        text="Очистить",
        style="Secondary.TButton",
        command=clear_fields,
    ).pack(side="left", fill="x", expand=True, padx=(6, 0))

    status_label = tk.Label(
        content,
        text="",
        background=background_color,
        foreground=muted_color,
        font=("Segoe UI", 9),
        wraplength=480,
        justify="left",
        anchor="w",
    )
    status_label.pack(fill="x", pady=(5, 0))

    def poll_worker_results():
        try:
            result_type, result_data = result_queue.get_nowait()
        except queue.Empty:
            root.after(100, poll_worker_results)
            return

        if result_type == "data_loaded":
            restore_request_controls()
            city, values, data_error = result_data
            if values is not None:
                loaded_city["value"] = city
                cash_balance, cash_sales = values
                entries[0].delete(0, tk.END)
                entries[0].insert(0, format_amount(cash_balance))
                entries[1].delete(0, tk.END)
                entries[1].insert(0, format_amount(cash_sales))
                calculate()
            else:
                loaded_city["value"] = None
            if data_error:
                set_status(f"Не удалось загрузить суммы: {data_error}", error_color)
            else:
                set_status("Денежные данные обновлены.", success_color)
        elif result_type == "payment_references_found":
            restore_request_controls()
            (
                city,
                cash_sales,
                amount_cents,
                payment_references,
                token,
                payout_key,
            ) = result_data
            confirmation = (
                f"Создать входящий платеж для города {city} "
                f"на сумму {format_amount(cash_sales)} руб.?"
                f"\n\nОрганизация: {payment_references['organization_name']}"
                f"\nКонтрагент: {payment_references['agent_name']}"
                f"\nПроект: {payment_references['project_name']}"
            )
            if messagebox.askyesno(
                "Подтверждение входящего платежа",
                confirmation,
                parent=root,
            ):
                create_confirmed_payout(
                    amount_cents,
                    payment_references,
                    token,
                    payout_key,
                )
            else:
                set_status("Создание платежа отменено.", muted_color)
        elif result_type == "payment_references_error":
            restore_request_controls()
            messagebox.showerror(
                "Ошибка подготовки входящего платежа",
                result_data,
                parent=root,
            )
            set_status(result_data, error_color)
        elif result_type == "payout_success":
            restore_request_controls()
            payment, payout_key = result_data
            last_payout["key"] = payout_key
            document_name = str(payment.get("name", "")).strip()
            document_id = str(payment.get("id", "")).strip()
            document_number = document_name or document_id or "не указан"
            messagebox.showinfo(
                "Входящий платеж создан",
                f"Входящий платеж создан. Номер документа: {document_number}.",
                parent=root,
            )
            set_status(
                f"Входящий платеж создан: {document_number}.",
                success_color,
            )
        elif result_type == "payout_error":
            restore_request_controls()
            messagebox.showerror(
                "Ошибка создания входящего платежа",
                result_data,
                parent=root,
            )
            set_status(result_data, error_color)
        root.after(100, poll_worker_results)

    try:
        saved_config = load_config()
        token = saved_config.get("api_token", "")
        if not isinstance(token, str):
            raise ValueError("Поле api_token в config.json должно быть строкой.")
        token_entry.insert(0, token.strip())
    except (OSError, ValueError, json.JSONDecodeError) as error:
        set_status(f"Не удалось прочитать config.json: {error}", error_color)
    else:
        set_status(
            "Введите токен или нажмите «Обновить данные» для загрузки.",
            muted_color,
        )

    root.bind("<Return>", calculate)
    entries[0].focus_set()
    root.after(100, poll_worker_results)
    if token_entry.get().strip():
        root.after(0, begin_data_load)
    root.mainloop()


if __name__ == "__main__":
    main()
