import ctypes
import json
import os
import queue
import re
import sys
import threading
import tkinter as tk
import webbrowser
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from tkinter import messagebox, ttk

import requests
from PIL import Image, ImageTk


API_BASE_URL = "https://api.moysklad.ru/api/remap/1.2"
PAGE_SIZE = 1000
CASH_ACCOUNT_PREFIX = "Наличные "
DEFAULT_INCOME_ITEM_NAME = "Перемещение денег между счетами"
TRANSFER_OFFICE_ORG_NAME = "Чаплиев Артём Валерьевич"
TRANSFER_OFFICE_IP_NAME = "ИП Чаплиев Артем Валерьевич"
TRANSFER_OFFICE_AGENT_NAME = "Наличка ОФИС"
TRANSFER_OFFICE_INN = "344599541037"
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
STORE_PLACEHOLDER = "Выберите магазин"
EMPLOYEE_PLACEHOLDER = "Выберите сотрудника"
MIN_WINDOW_HEIGHT = 560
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
    (
        "Аксессуары Apple",
        ("Оригинальные Apple (часы, наушники, карандаши)",),
    ),
    ("Подарки", ("1.4 Подарки",)),
)
CASH_DENOMINATIONS = (5000, 2000, 1000, 500, 200, 100, 50, 10)
NUMBER_PATTERN = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)\Z")
DAILY_PAYMENT_TOTALS_KEY = "daily_payment_totals"
DONATE_PHONE = "+7 (906) 404-10-47"
DONATE_BANK = "СберБанк (СБП)"
DONATE_URL = (
    "https://www.sberbank.ru/ru/choise_bank?"
    "requisiteNumber=79064041047&bankCode=100000000111"
)
APP_VERSION = "1.03"


def resource_path(relative_path):
    """Находит ресурс рядом с исходником или внутри сборки PyInstaller."""
    bundle_directory = getattr(
        sys,
        "_MEIPASS",
        os.path.dirname(os.path.abspath(__file__)),
    )
    return os.path.join(bundle_directory, relative_path)


def load_brand_logo(target_height=42):
    """Заменяет светлый фон и темные буквы логотипа цветами интерфейса."""
    image = Image.open(resource_path("logo.png")).convert("RGBA")
    card_rgb = (30, 30, 34)
    white_rgb = (245, 245, 247)
    pixels = image.load()

    # Светлую подложку заменяем цветом карточки, а нейтральные темные буквы — белым.
    for y in range(image.height):
        for x in range(image.width):
            red, green, blue, alpha = pixels[x, y]
            if alpha == 0:
                continue
            brightness = (red + green + blue) // 3
            color_range = max(red, green, blue) - min(red, green, blue)
            if brightness >= 225 and color_range <= 32:
                pixels[x, y] = (*card_rgb, alpha)
            elif brightness <= 175 and color_range <= 45:
                pixels[x, y] = (*white_rgb, alpha)

    target_width = max(1, round(image.width * target_height / image.height))
    # Сохраняем пропорции логотипа и сглаживаем его при масштабировании.
    image = image.resize(
        (target_width, target_height),
        Image.Resampling.LANCZOS,
    )
    return ImageTk.PhotoImage(image)


def set_windows_app_user_model_id():
    """Назначает приложению отдельный идентификатор для группировки в панели задач."""
    if sys.platform != "win32":
        return ""
    try:
        set_app_id = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_app_id.argtypes = [ctypes.c_wchar_p]
        set_app_id.restype = ctypes.c_long
        result = set_app_id("kingstore.ksms.app.1")
    except (AttributeError, OSError, ctypes.ArgumentError) as error:
        return f"Не удалось настроить значок панели задач: {error}"
    if result != 0:
        return (
            "Не удалось настроить значок панели задач: "
            f"код Windows 0x{result & 0xFFFFFFFF:08X}."
        )
    return ""


def get_config_path():
    """Возвращает постоянный путь к локальному файлу настроек."""
    app_data = os.environ.get("APPDATA")
    if app_data:
        return Path(os.path.join(app_data, "KS-MS", "config.json"))
    return Path.home() / ".ks-ms" / "config.json"


def get_executable_config_path():
    """Возвращает config.json рядом с EXE для переносной версии."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "config.json"
    return None


def get_bundled_config_path():
    """Возвращает встроенный config.json из временной папки PyInstaller."""
    if getattr(sys, "frozen", False):
        bundle_dir = getattr(sys, "_MEIPASS", None)
        if bundle_dir:
            return Path(bundle_dir) / "config.json"
    project_config = Path(__file__).resolve().parent / "config.json"
    if project_config.exists():
        return project_config
    return None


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
    """Загружает настройки из пользовательских файлов конфигурации."""
    config_path = get_config_path()
    config = {}
    if config_path.exists():
        with config_path.open("r", encoding="utf-8") as config_file:
            config = json.load(config_file)
        if not isinstance(config, dict):
            raise ValueError("Файл config.json должен содержать JSON-объект.")

    def persist_config(settings):
        save_config(settings, config_path)
        return settings

    appdata_token = config.get("api_token", "")
    if not isinstance(appdata_token, str):
        raise ValueError("Поле api_token в config.json должно быть строкой.")
    if appdata_token.strip():
        return config

    executable_config_path = get_executable_config_path()
    migration_candidates = []
    if executable_config_path is not None:
        migration_candidates.append(executable_config_path)
    bundled_config_path = get_bundled_config_path()
    if bundled_config_path is not None:
        migration_candidates.append(bundled_config_path)
    migration_candidates.append(get_legacy_config_path())

    for source_path in migration_candidates:
        if source_path == config_path or not source_path.exists():
            continue
        with source_path.open("r", encoding="utf-8") as config_file:
            source_config = json.load(config_file)
        if not isinstance(source_config, dict):
            raise ValueError("Файл config.json должен содержать JSON-объект.")

        source_token = source_config.get("api_token", "")
        if not isinstance(source_token, str):
            raise ValueError("Поле api_token в config.json должно быть строкой.")
        if source_token.strip():
            merged_config = dict(source_config)
            merged_config.update(config)
            merged_config["api_token"] = source_token.strip()
            return persist_config(merged_config)

        if source_path == get_legacy_config_path() and not config_path.exists():
            return persist_config(source_config)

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
    os.makedirs(config_path.parent, exist_ok=True)
    temporary_path = config_path.with_suffix(".tmp")
    with temporary_path.open("w", encoding="utf-8") as config_file:
        json.dump(config, config_file, ensure_ascii=False, indent=2)
    temporary_path.replace(config_path)


def format_amount(amount):
    """Форматирует денежное значение без лишних нулей в дробной части."""
    return format(amount.normalize(), "f")


def format_total_amount(amount):
    """Форматирует итоговую сумму одной строкой с разделителями разрядов."""
    return format_total_value(amount) + " ₽"


def format_total_value(amount):
    """Форматирует сумму с разделителями разрядов без обозначения валюты."""
    return f"{amount:,.2f}".replace(",", " ")


def format_evening_amount(amount):
    """Форматирует сумму для компактного текста вечернего отчета."""
    return format_money(amount)


def format_evening_money(amount):
    """Форматирует рублевую сумму без дробной части для целых значений."""
    formatted = f"{amount:,.2f}".replace(",", " ")
    if formatted.endswith(".00"):
        formatted = formatted[:-3]
    return formatted


def format_money(amount):
    """Форматирует сумму в рублях без нулевых копеек."""
    return f"{format_evening_money(amount)}₽"


def format_evening_safe_total(safe_total_text, fallback_amount):
    """Форматирует остаток денежных средств тем же способом, что и отчет."""
    text = str(safe_total_text or "").strip()
    if text:
        try:
            amount_text = re.sub(r"\s*₽\s*$", "", text)
            amount = Decimal(
                amount_text.replace(" ", "")
                .replace("\u00a0", "")
                .replace("\u202f", "")
                .replace(",", ".")
            )
            if amount.is_finite():
                return format_evening_amount(amount)
        except (InvalidOperation, TypeError, ValueError):
            text = re.sub(r"\s*₽\s*$", "₽", text)
            if text.endswith("₽"):
                return text
    return format_evening_amount(fallback_amount)


def compact_evening_payment(payment):
    """Приводит способ оплаты к компактной строчной форме отчета."""
    normalized = str(payment or "").strip()
    method_names = {
        "наличные": "наличные",
        "карта": "карта",
        "эквайринг": "карта",
        "безналичные": "карта",
        "безнал": "карта",
        "кредит": "кредит",
        "подарок": "подарок",
        "оплата от юр.лиц": "оплата от юр.лиц",
        "оплата от юр лиц": "оплата от юр.лиц",
        "сбп": "сбп",
        "не оплачен": "не оплачен",
        "не оплачено": "не оплачен",
    }
    if " / " in normalized:
        parts = [
            method_names.get(part.strip().casefold(), part.strip().casefold())
            for part in normalized.split(" / ")
        ]
        return " / ".join(part for part in parts if part)
    return method_names.get(normalized.casefold(), normalized.casefold())


def format_evening_report(
    city,
    report_data,
    safe_total_text=None,
    show_author=False,
):
    """Формирует готовый для просмотра и копирования вечерний отчет."""
    report_date = datetime.strptime(report_data["day"], "%Y-%m-%d").strftime(
        "%d.%m.%Y"
    )
    lines = [
        f"Отчёт за {report_date} - {city}",
        "",
        "Розничные продажи:",
    ]
    retail_items = report_data["retail_items"]
    if retail_items:
        for index, item in enumerate(retail_items, start=1):
            quantity = format_amount(item["quantity"])
            payment = compact_evening_payment(item.get("payment"))
            suffix_parts = [payment]
            if show_author and item.get("author"):
                suffix_parts.append(str(item["author"]).strip())
            lines.append(
                f"{index}. {item['name']} [x{quantity}] - "
                f"{format_evening_amount(item['amount'])} "
                f"({', '.join(part for part in suffix_parts if part)})"
            )
    else:
        lines.append("Нет розничных продаж.")

    lines.extend(("", "Заказы покупателей:"))
    order_items = report_data["order_items"]
    if order_items:
        for index, item in enumerate(order_items, start=1):
            quantity = format_amount(item["quantity"])
            payment = compact_evening_payment(item.get("payment"))
            suffix_parts = [payment]
            if show_author and item.get("author"):
                suffix_parts.append(str(item["author"]).strip())
            lines.append(
                f"{index}. {item['name']} [x{quantity}] - "
                f"{format_evening_amount(item['amount'])} "
                f"({', '.join(part for part in suffix_parts if part)})"
            )
    else:
        lines.append("Нет заказов покупателей.")

    lines.extend(("", "Расходы:"))
    expenses = report_data.get("expenses", [])
    if expenses:
        for index, expense in enumerate(expenses, start=1):
            author = (
                f"({expense['author']})"
                if show_author and expense.get("author")
                else ""
            )
            lines.append(
                f"{index}. {expense['name']} - "
                f"{format_evening_amount(expense['amount'])}"
                f"{' ' if author else ''}{author}"
            )
    else:
        lines.append("Нет")

    payment_totals = report_data.get("payment_totals")
    if not isinstance(payment_totals, dict):
        payment_totals = {
            "Наличные": report_data.get("cash_total", Decimal(0)),
            "Карта": report_data.get("noncash_total", Decimal(0)),
        }
    method_order = (
        "Наличные",
        "Карта",
        "Кредит",
        "Подарок",
        "Оплата от юр.лиц",
        "СБП",
    )
    ordered_methods = [
        method for method in method_order
        if payment_totals.get(method, Decimal(0)) != 0
    ]
    ordered_methods.extend(
        sorted(
            (
                method
                for method, amount in payment_totals.items()
                if method not in method_order and amount != 0
            ),
            key=str.casefold,
        )
    )
    total_paid = sum(
        (payment_totals[method] for method in ordered_methods),
        Decimal(0),
    )
    lines.extend(("", "Продано:"))
    if ordered_methods:
        lines.extend(
            f"{method}: {format_evening_amount(payment_totals[method])}"
            for method in ordered_methods
        )
    else:
        lines.append("Нет оплат.")
    lines.extend(
        (
            f"Итого: {format_evening_amount(total_paid)}",
            "",
            "Денег в сейфе: "
            f"{format_evening_safe_total(safe_total_text, total_paid)}",
        )
    )
    return "\n".join(line.strip() for line in lines).strip()


def load_daily_payment_totals(config, day_key):
    """Возвращает суммы уже проведенных платежей за заданную дату по городам."""
    history = config.get(DAILY_PAYMENT_TOTALS_KEY, {})
    if not isinstance(history, dict):
        raise ValueError("История входящих платежей в config.json повреждена.")
    if history.get("date") != day_key:
        return {}

    city_totals = history.get("cities", {})
    if not isinstance(city_totals, dict):
        raise ValueError("Список городов в истории платежей поврежден.")
    totals = {}
    for city, cents in city_totals.items():
        if (
            not isinstance(city, str)
            or not city.strip()
            or isinstance(cents, bool)
            or not isinstance(cents, int)
            or cents < 0
        ):
            raise ValueError("Сумма в истории входящих платежей повреждена.")
        totals[city] = cents
    return totals


def add_daily_payment_total(config, city, amount_cents, day_key):
    """Добавляет подтвержденный платеж в дневной итог города."""
    if not isinstance(city, str) or not city.strip():
        raise ValueError("Для истории платежа не указан город.")
    if isinstance(amount_cents, bool) or not isinstance(amount_cents, int):
        raise ValueError("Сумма платежа в копейках должна быть целым числом.")
    if amount_cents <= 0:
        raise ValueError("Сумма платежа в истории должна быть больше нуля.")

    city_totals = load_daily_payment_totals(config, day_key)
    city_totals[city] = city_totals.get(city, 0) + amount_cents
    updated_config = dict(config)
    updated_config[DAILY_PAYMENT_TOTALS_KEY] = {
        "date": day_key,
        "cities": city_totals,
    }
    return updated_config, city_totals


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


class InterbranchOutgoingPaymentError(RuntimeError):
    """Исходящий запрос завершился с известным или неопределённым исходом."""

    def __init__(self, message, outcome_uncertain):
        super().__init__(message)
        self.outcome_uncertain = outcome_uncertain


class MoySkladClient:
    """Небольшой клиент API МойСклад для загрузки данных инкассации."""

    def __init__(self, token, session=None):
        self.session = session if session is not None else requests.Session()
        self.session.trust_env = False
        self.last_http_status = None
        self.last_post_http_status = None
        self.income_metadata_http_status = None
        self.income_attributes_http_status = None
        self.income_metadata_fields = "не получены"
        self.cached_retail_cash_sum = Decimal(0)
        self.cached_retail_cash_sum_loaded = False
        self.session.headers.update(
            {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json;charset=utf-8",
                "Accept-Encoding": "gzip",
            }
        )

    @staticmethod
    def format_http_error(response, url):
        response_url = getattr(response, "url", None) or url
        response_text = str(getattr(response, "text", "") or "").strip()
        if len(response_text) > 2000:
            response_text = response_text[:2000] + "…"
        message = (
            f"Ошибка API МойСклад ({response.status_code})\n"
            f"URL: {response_url}"
        )
        if response_text:
            message += f"\nОтвет сервера: {response_text}"
        return message

    def get_json(self, path, params=None, timeout=(10, 45)):
        """Выполняет GET-запрос и преобразует ошибки API в понятные сообщения."""
        if str(path).startswith(("http://", "https://")):
            url = str(path)
        else:
            url = f"{API_BASE_URL}/{path.lstrip('/')}"
        try:
            response = self.session.get(url, params=params, timeout=timeout)
        except requests.Timeout as error:
            raise RuntimeError(
                "МойСклад не ответил вовремя. Проверьте подключение к интернету.\n"
                f"URL: {url}"
            ) from error
        except requests.RequestException as error:
            raise RuntimeError(
                f"Не удалось подключиться к МойСклад: {error}\nURL: {url}"
            ) from error

        self.last_http_status = response.status_code
        try:
            payload = response.json()
        except ValueError:
            payload = None

        if not response.ok:
            message = self.format_http_error(response, url)
            if response.status_code == 401:
                message += "\nПроверьте API-токен."
            elif response.status_code == 403:
                message += "\nУ токена может не быть прав на чтение данных."
            elif response.status_code == 429:
                message += "\nПовторите запрос позже."
            raise RuntimeError(message)

        if not isinstance(payload, dict):
            raise RuntimeError("МойСклад вернул ответ в неожиданном формате.")
        return payload

    def post_json(self, path, body):
        """Создает документ через API и сохраняет подробности ошибки сервера."""
        url = f"{API_BASE_URL}/{path.lstrip('/')}"
        self.last_post_http_status = None
        try:
            response = self.session.post(url, json=body, timeout=(10, 45))
        except requests.Timeout as error:
            raise RuntimeError(
                "МойСклад не ответил вовремя. Проверьте подключение к интернету.\n"
                f"URL: {url}"
            ) from error
        except requests.RequestException as error:
            raise RuntimeError(
                f"Не удалось подключиться к МойСклад: {error}\nURL: {url}"
            ) from error
        self.last_post_http_status = response.status_code

        try:
            payload = response.json()
        except ValueError:
            payload = None

        if not response.ok:
            raise RuntimeError(self.format_http_error(response, url))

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

    def get_limited_entities(
        self,
        entity_path,
        limit,
        search=None,
        filter_expression=None,
    ):
        """Загружает один ограниченный список с поиском или фильтром."""
        params = {"limit": limit}
        if search:
            params["search"] = search
        if filter_expression:
            params["filter"] = filter_expression
        payload = self.get_json(f"entity/{entity_path}", params=params)
        rows = payload.get("rows")
        if not isinstance(rows, list):
            raise RuntimeError(
                f"Ответ МойСклад для {entity_path} не содержит список rows."
            )
        return rows

    def find_entity_by_search(
        self,
        entity_path,
        search,
        entity_label,
        limit,
        required=True,
    ):
        """Ищет одну сущность по имени, проверяя результат поиска локально."""
        rows = self.get_limited_entities(entity_path, limit, search)
        return self.find_named_entity_by_candidates(
            rows,
            (search,),
            entity_label,
            required=required,
        )

    def get_stock_rows(
        self,
        city,
        target_groups,
        report_name="Складские операции",
    ):
        """Получает остатки выбранных групп для склада выбранного города."""
        stores = self.get_all_entities("store")
        city_name = " ".join(str(city or "").split())
        target_store_name = CITY_TO_STORE_NAME.get(city_name, city_name)
        target_store_key = target_store_name.strip().casefold()

        named_stores = [
            store
            for store in stores
            if isinstance(store, dict) and str(store.get("name", "")).strip()
        ]
        matching_stores = [
            store
            for store in named_stores
            if str(store.get("name", "")).strip().casefold()
            == target_store_key
        ]
        if not matching_stores:
            available_names = ", ".join(
                str(store.get("name", "")).strip() for store in named_stores
            ) or "склады отсутствуют"
            raise RuntimeError(
                f"Не найден склад «{target_store_name}» для города "
                f"«{city_name}». "
                f"Доступные склады: {available_names}."
            )
        if len(matching_stores) > 1:
            available_matches = ", ".join(
                f"{str(store.get('name', '')).strip()} "
                f"({str(store.get('pathName') or 'путь не указан').strip()})"
                for store in matching_stores
            )
            raise RuntimeError(
                f"Для города «{city_name}» найдено несколько складов с "
                f"точным названием «{target_store_name}»: {available_matches}."
            )
        store_href = reference_href(matching_stores[0])
        if not store_href:
            raise RuntimeError(
                f"У склада «{matching_stores[0].get('name')}» "
                "отсутствует meta.href."
            )

        folders = self.get_all_entities("productfolder")

        def normalized_path_parts(path):
            if isinstance(path, (tuple, list)):
                path = "/".join(str(part) for part in path)
            normalized = str(path or "").replace("\\", "/").replace(">", "/")
            return tuple(
                " ".join(part.split()).lower()
                for part in normalized.split("/")
                if part.strip()
            )

        def folder_depth(folder):
            return len(normalized_path_parts(folder.get("pathName")))

        def full_folder_path(folder):
            return (
                normalized_path_parts(folder.get("pathName"))
                + normalized_path_parts(folder.get("name"))
            )

        folder_hrefs = []
        expanded_folder_hrefs = []
        seen_folder_hrefs = set()
        seen_expanded_folder_hrefs = set()
        for target_name in target_groups:
            target_label = str(target_name).strip()
            name_matches = [
                folder
                for folder in folders
                if isinstance(folder, dict)
                and (
                    str(folder.get("name", "")).strip().casefold()
                    == target_label.casefold()
                    or (
                        target_label.casefold() == "1.4 подарки"
                        and target_label.casefold()
                        in str(folder.get("name", "")).strip().casefold()
                    )
                )
            ]
            exact_name_matches = [
                folder
                for folder in name_matches
                if str(folder.get("name", "")).strip().casefold()
                == target_label.casefold()
            ]
            if exact_name_matches:
                name_matches = exact_name_matches
            candidates = name_matches
            for folder in candidates:
                print(
                    f"[{report_name}] Найдена папка: "
                    f"name='{str(folder.get('name') or '').strip()}' | "
                    f"pathName='{str(folder.get('pathName') or '')}' | "
                    f"href='{reference_href(folder)}'",
                    flush=True,
                )
            if not candidates:
                raise RuntimeError(
                    f"Ошибка: группа товаров «{target_label}» "
                    "не найдена в МойСклад"
                )

            if len(candidates) > 1:
                root_candidates = [
                    folder
                    for folder in candidates
                    if not str(folder.get("pathName") or "").strip()
                ]
                if root_candidates:
                    candidates = root_candidates
                else:
                    minimum_depth = min(
                        folder_depth(folder) for folder in candidates
                    )
                    candidates = [
                        folder
                        for folder in candidates
                        if folder_depth(folder) == minimum_depth
                    ]
                if len(candidates) > 1:
                    paths = ", ".join(
                        str(folder.get("pathName") or "<корень>")
                        for folder in candidates
                    )
                    raise RuntimeError(
                        f"Найдено несколько равноприоритетных папок "
                        f"«{target_label}»: {paths}."
                    )

            selected_folder = candidates[0]
            selected_path = full_folder_path(selected_folder)
            descendant_prefix = selected_path
            group_folder_hrefs = []
            for folder in folders:
                if not isinstance(folder, dict):
                    continue
                folder_path = full_folder_path(folder)
                if folder is not selected_folder and (
                    len(folder_path) <= len(descendant_prefix)
                    or folder_path[:len(descendant_prefix)] != descendant_prefix
                ):
                    continue
                folder_href = reference_href(folder)
                if not folder_href:
                    raise RuntimeError(
                        f"У папки «{folder.get('name', target_label)}» "
                        "отсутствует meta.href."
                    )
                if folder_href not in group_folder_hrefs:
                    group_folder_hrefs.append(folder_href)
            if not group_folder_hrefs:
                raise RuntimeError(
                    f"Ошибка: группа товаров «{target_label}» "
                    "не найдена в МойСклад"
                )
            root_folder_href = reference_href(selected_folder)
            if not root_folder_href:
                raise RuntimeError(
                    f"У папки «{target_label}» отсутствует meta.href."
                )
            if root_folder_href not in seen_folder_hrefs:
                folder_hrefs.append(root_folder_href)
                seen_folder_hrefs.add(root_folder_href)
            for folder_href in group_folder_hrefs:
                if folder_href not in seen_expanded_folder_hrefs:
                    expanded_folder_hrefs.append(folder_href)
                    seen_expanded_folder_hrefs.add(folder_href)

        if not folder_hrefs:
            missing_group = ", ".join(
                str(name).strip() for name in target_groups
            ) or "не указана"
            raise RuntimeError(
                f"Ошибка: группа товаров «{missing_group}» "
                "не найдена в МойСклад"
            )

        moment = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        report_params = {
            "stockMode": "nonEmpty",
            "filter": ";".join(
                [
                    *(f"productFolder={href}" for href in folder_hrefs),
                    f"store={store_href}",
                ]
            ),
            "moment": moment,
        }

        def load_report_rows(params):
            print(
                f"[{report_name}] GET /report/stock/all: "
                f"stockMode={params['stockMode']}; "
                f"filter={params['filter']}; moment={params['moment']}",
                flush=True,
            )
            request_url = requests.Request(
                "GET",
                f"{API_BASE_URL}/report/stock/all",
                params=params,
            ).prepare().url
            print(
                f"[{report_name}] URL запроса остатков: {request_url}",
                flush=True,
            )
            payload = self.get_json("report/stock/all", params=params)
            rows = payload.get("rows")
            if not isinstance(rows, list):
                raise RuntimeError(
                    "Отчет остатков не содержит списка rows."
                )
            return rows

        stock_rows = []
        seen_products = set()
        rows = load_report_rows(report_params)
        if not rows and len(expanded_folder_hrefs) > len(folder_hrefs):
            fallback_params = dict(report_params)
            fallback_params["filter"] = ";".join(
                [
                    *(f"productFolder={href}" for href in expanded_folder_hrefs),
                    f"store={store_href}",
                ]
            )
            print(
                f"[{report_name}] Родительская группа не вернула товары; "
                "повторяю запрос с подпапками.",
                flush=True,
            )
            rows = load_report_rows(fallback_params)

        for row in rows:
            if not isinstance(row, dict):
                continue
            name = str(row.get("name", "")).strip() or "Товар без названия"
            code = str(row.get("article") or row.get("code") or "").strip()
            product_key = (
                reference_href(row)
                or str(row.get("id") or "").strip()
                or (name.casefold(), code.casefold())
            )
            if product_key in seen_products:
                continue

            quantity = row.get("stock")
            if quantity is None:
                raise RuntimeError(
                    f"В строке остатков товара «{name}» нет поля stock."
                )
            try:
                quantity = Decimal(str(quantity))
            except InvalidOperation as error:
                raise RuntimeError(
                    f"Для товара «{name}» API вернул некорректный остаток."
                ) from error
            if not quantity.is_finite():
                raise RuntimeError(
                    f"Для товара «{name}» API вернул некорректный остаток."
                )
            if quantity == 0:
                continue

            seen_products.add(product_key)
            is_trade_in = str(report_name).strip().casefold() == "trade in"
            display_name = (
                name
                if is_trade_in
                else f"{name} ({code})" if code else name
            )
            cost_text = ""
            if is_trade_in:
                assortment = row.get("assortment") or row.get("product")
                buy_price = (
                    assortment.get("buyPrice")
                    if isinstance(assortment, dict)
                    else None
                )
                if (
                    not isinstance(buy_price, dict)
                    or buy_price.get("value") is None
                ):
                    assortment_href = reference_href(assortment)
                    if assortment_href:
                        assortment_data = self.get_json(assortment_href)
                        buy_price = assortment_data.get("buyPrice")

                if (
                    isinstance(buy_price, dict)
                    and buy_price.get("value") is not None
                ):
                    cost = cents_to_amount(
                        buy_price["value"],
                        f"buyPrice товара «{name}»",
                    )
                else:
                    cost = cents_to_amount(
                        row.get("price", 0),
                        f"price товара «{name}»",
                    )
                cost_text = format_money(cost)
            stock_rows.append(
                (display_name, cost_text, format_amount(quantity))
            )
        return stock_rows

    def get_all_entities_from_href(self, href):
        """Загружает все страницы списка по API-ссылке из метаданных."""
        all_rows = []
        offset = 0
        while True:
            payload = self.get_json(
                href,
                params={"limit": PAGE_SIZE, "offset": offset},
            )
            rows = payload.get("rows")
            if not isinstance(rows, list):
                raise RuntimeError(
                    "Справочник статьи дохода по ссылке из метаданных "
                    "не содержит списка rows."
                )
            all_rows.extend(rows)
            if len(rows) < PAGE_SIZE:
                return all_rows
            offset += PAGE_SIZE

    @staticmethod
    def describe_income_metadata_fields(attributes):
        """Формирует краткую диагностику названий и типов полей."""
        if isinstance(attributes, dict):
            rows = attributes.get("rows")
        else:
            rows = attributes
        if not isinstance(rows, list):
            if isinstance(attributes, dict):
                shape = f"объект с ключами: {', '.join(map(str, attributes.keys()))}"
            else:
                shape = type(attributes).__name__
            return f"структура attributes: {shape}"
        if not rows:
            return "список дополнительных полей пуст"

        descriptions = []
        for attribute in rows:
            if not isinstance(attribute, dict):
                descriptions.append(
                    f"<элемент типа {type(attribute).__name__}>"
                )
                continue
            name = str(attribute.get("name") or "<без названия>").strip()
            field_type = attribute.get("type", "<тип не указан>")
            if isinstance(field_type, dict):
                field_type = (
                    field_type.get("value")
                    or field_type.get("type")
                    or json.dumps(field_type, ensure_ascii=False)
                )
            descriptions.append(f"{name} (type: {field_type})")
        return "; ".join(descriptions)

    def get_income_items_data(self):
        """Загружает meta поля статьи и соответствие названий её значениями."""
        self.last_http_status = None
        try:
            metadata = self.get_json("entity/paymentin/metadata")
        except Exception as error:
            self.income_metadata_http_status = self.last_http_status
            self.income_metadata_fields = "недоступны: запрос метаданных завершился ошибкой"
            raise RuntimeError(
                f"Не удалось запросить /entity/paymentin/metadata: {error}"
            ) from error
        self.income_metadata_http_status = self.last_http_status
        attributes = metadata.get("attributes")
        self.income_metadata_fields = self.describe_income_metadata_fields(
            attributes
        )
        if isinstance(attributes, dict):
            attribute_rows = attributes.get("rows")
            if not isinstance(attribute_rows, list):
                attributes_meta = attributes.get("meta")
                attributes_href = (
                    attributes_meta.get("href")
                    if isinstance(attributes_meta, dict)
                    else None
                )
                if attributes_href:
                    self.income_attributes_http_status = None
                    try:
                        attribute_rows = self.get_all_entities_from_href(
                            attributes_href
                        )
                    except Exception:
                        self.income_attributes_http_status = (
                            self.last_http_status
                        )
                        raise
                    self.income_attributes_http_status = self.last_http_status
                else:
                    attribute_rows = self.get_all_entities(
                        "paymentin/metadata/attributes"
                    )
            attributes = attribute_rows
        else:
            attribute_rows = attributes
        self.income_metadata_fields = self.describe_income_metadata_fields(
            attributes
        )
        if not isinstance(attributes, list):
            raise RuntimeError(
                "Не удалось загрузить список полей из метаданных "
                "входящего платежа: ожидался массив attributes или attributes.rows. "
                f"Получено: {self.income_metadata_fields}."
            )

        article_attributes = [
            attribute
            for attribute in attributes
            if isinstance(attribute, dict)
            and "статья"
            in self.normalize_entity_name(attribute.get("name"))
        ]
        if not article_attributes:
            raise RuntimeError(
                "В метаданных входящего платежа нет поля, в названии "
                "которого встречается «статья»."
            )
        income_named_attributes = [
            attribute
            for attribute in article_attributes
            if "доход" in self.normalize_entity_name(attribute.get("name"))
        ]
        if income_named_attributes:
            article_attributes = income_named_attributes
        income_attributes = [
            attribute
            for attribute in article_attributes
            if isinstance(attribute.get("meta"), dict)
            and attribute["meta"].get("href")
            and isinstance(attribute.get("customEntityMeta"), dict)
            and attribute["customEntityMeta"].get("href")
        ]
        if len(income_attributes) != 1:
            raise RuntimeError(
                "Среди полей метаданных с названием «статья» не найдено "
                "одного поля с meta и ссылкой customEntityMeta."
            )
        income_attribute = income_attributes[0]
        income_attr_meta = income_attribute["meta"]
        custom_entity_meta = income_attribute.get("customEntityMeta")
        custom_entity_href = custom_entity_meta["href"].rstrip("/")
        if custom_entity_href.endswith("/metadata"):
            custom_entity_href = custom_entity_href[:-len("/metadata")]
        try:
            rows = self.get_all_entities_from_href(custom_entity_href)
        except Exception:
            self.income_attributes_http_status = self.last_http_status
            raise
        self.income_attributes_http_status = self.last_http_status
        income_items_map = {}
        for item in rows:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("meta"), dict)
                or not item["meta"].get("href")
            ):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            if name in income_items_map and income_items_map[name] != item["meta"]:
                raise RuntimeError(
                    f"В МойСклад найдено несколько статей с названием "
                    f"«{name}»."
                )
            income_items_map[name] = item["meta"]

        if not income_items_map:
            raise RuntimeError(
                "В МойСклад не найдено статей дохода для выпадающего списка."
            )
        return income_attr_meta, income_items_map

    @staticmethod
    def normalize_entity_name(name):
        """Нормализует пробелы и регистр перед точным сравнением имени."""
        return " ".join(str(name or "").split()).casefold()

    def get_exact_entity_matches(
        self,
        entity_path,
        expected_name,
        label,
        timeout=(10, 45),
    ):
        """Получает результаты точного фильтра name и проверяет имя локально."""
        if entity_path == "counterparty":
            params = {"search": expected_name, "limit": 20}
        elif entity_path in {"organization", "expenseitem"}:
            params = {"search": expected_name, "limit": 100}
        else:
            params = {
                "filter": f"name={expected_name}",
                "limit": PAGE_SIZE,
            }
        payload = self.get_json(
            f"entity/{entity_path}",
            params=params,
            timeout=timeout,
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

    def find_exact_entity(
        self,
        entity_path,
        expected_name,
        label,
        timeout=(10, 45),
    ):
        """Требует ровно одну сущность с заданным именем."""
        matches = self.get_exact_entity_matches(
            entity_path,
            expected_name,
            label,
            timeout=timeout,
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

    def get_active_employees(self):
        """Загружает активных сотрудников одним ограниченным запросом."""
        payload = self.get_json(
            "entity/employee",
            params={"filter": "archived=false", "limit": 1000},
            timeout=10,
        )
        rows = payload.get("rows")
        if not isinstance(rows, list):
            raise RuntimeError(
                "Ответ МойСклад для сотрудников не содержит список rows."
            )
        return rows

    def find_organization(self, city):
        """Ищет организацию по точному имени без учета регистра и пробелов."""
        expected_name = CITY_TO_ORG_NAME.get(str(city or "").strip())
        if expected_name is None:
            raise ValueError(f"Для города «{city}» не задана организация.")
        return self.find_entity_by_search(
            "organization",
            expected_name,
            f"организация «{expected_name}»",
            limit=100,
        )

    def find_named_entity_by_candidates(
        self,
        rows,
        requested_names,
        entity_label,
        required=True,
    ):
        """Находит точное совпадение по именам-кандидатам в порядке приоритета."""
        requested_names = tuple(
            dict.fromkeys(
                str(name or "").strip()
                for name in requested_names
                if str(name or "").strip()
            )
        )
        if not requested_names:
            raise ValueError(f"Не заданы варианты названия для поиска: {entity_label}.")
        valid_rows = [
            row
            for row in rows
            if isinstance(row, dict)
            and str(row.get("name") or "").strip()
            and reference_href(row)
        ]
        for requested_name in requested_names:
            normalized_requested = self.normalize_entity_name(requested_name)
            matches = [
                row
                for row in valid_rows
                if self.normalize_entity_name(row.get("name"))
                == normalized_requested
            ]
            if len(matches) == 1:
                return matches[0]
            if len(matches) > 1:
                raise RuntimeError(
                    f"В МойСклад найдено несколько {entity_label} "
                    f"«{requested_name}»."
                )
        available_names = sorted(
            {str(row.get("name") or "").strip() for row in valid_rows}
        )
        names_text = ", ".join(available_names) if available_names else "нет"
        if not required:
            return None
        requested_text = " или ".join(f"«{name}»" for name in requested_names)
        raise RuntimeError(
            f"В МойСклад не найден {entity_label} {requested_text}. "
            f"Найденные названия: {names_text}."
        )

    def find_organization_account(self, organization, city):
        """Выбирает счёт организации: наличный по городу или единственный."""
        organization_id = self.entity_id_from_reference(
            organization,
            "organization",
            "организацию",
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

        organization_name = CITY_TO_ORG_NAME.get(city, city)
        branch_names = tuple(
            dict.fromkeys(
                (
                    f"Наличные {city}",
                    f"Наличные {organization_name}",
                )
            )
        )
        normalized_branch_names = {
            self.normalize_entity_name(name) for name in branch_names
        }
        exact_cash_accounts = [
            account
            for account in valid_accounts
            if self.normalize_entity_name(account.get("name"))
            in normalized_branch_names
        ]
        if len(exact_cash_accounts) == 1:
            return exact_cash_accounts[0]
        if len(exact_cash_accounts) > 1:
            raise RuntimeError(
                f"У организации «{city}» найдено несколько счетов наличных "
                "с совпадающим названием филиала."
            )
        cash_accounts = [
            account
            for account in valid_accounts
            if "налич"
            in self.normalize_entity_name(account.get("name"))
        ]
        normalized_branch_keys = (
            self.normalize_entity_name(city),
            self.normalize_entity_name(organization_name),
        )
        branch_cash_accounts = [
            account
            for account in cash_accounts
            if any(
                branch_key
                in self.normalize_entity_name(account.get("name"))
                for branch_key in normalized_branch_keys
                if branch_key
            )
        ]
        if len(branch_cash_accounts) == 1:
            return branch_cash_accounts[0]
        if len(branch_cash_accounts) > 1:
            raise RuntimeError(
                f"У организации «{city}» найдено несколько наличных счетов "
                "с названием этого филиала."
            )
        if len(cash_accounts) == 1:
            return cash_accounts[0]
        if len(cash_accounts) > 1:
            raise RuntimeError(
                f"У организации «{city}» найдено несколько наличных счетов; "
                "укажите однозначное название счета."
            )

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

    @staticmethod
    def entity_id_from_reference(reference, entity_type, label):
        href = reference_href(reference).rstrip("/")
        prefixes = (
            f"{API_BASE_URL}/entity/{entity_type}/",
            f"/api/remap/1.2/entity/{entity_type}/",
        )
        for prefix in prefixes:
            if href.startswith(prefix):
                entity_id = href[len(prefix):].split("/", 1)[0]
                if entity_id:
                    return entity_id
        raise RuntimeError(
            f"Ссылка на {label} имеет неожиданный формат; "
            "невозможно получить его счета."
        )

    def find_counterparty_account(self, counterparty, destination_name):
        """Находит счёт контрагента, если он соответствует пункту назначения."""
        counterparty_id = self.entity_id_from_reference(
            counterparty,
            "counterparty",
            "контрагента",
        )
        accounts = self.get_all_entities(
            f"counterparty/{counterparty_id}/accounts"
        )
        valid_accounts = [
            account
            for account in accounts
            if isinstance(account, dict) and reference_href(account)
        ]
        if not valid_accounts:
            return None

        candidate_names = [destination_name]
        if destination_name in CITY_TO_ORG_NAME:
            organization_name = CITY_TO_ORG_NAME[destination_name]
            candidate_names.extend(
                (
                    f"{CASH_ACCOUNT_PREFIX}{destination_name}",
                    f"{CASH_ACCOUNT_PREFIX}{organization_name}",
                    organization_name,
                )
            )
        for candidate_name in candidate_names:
            normalized_name = self.normalize_entity_name(candidate_name)
            matches = [
                account
                for account in valid_accounts
                if self.normalize_entity_name(account.get("name"))
                == normalized_name
            ]
            if len(matches) > 1:
                raise RuntimeError(
                    f"У контрагента «{entity_name(counterparty)}» найдено "
                    f"несколько счетов «{candidate_name}»."
                )
            if matches:
                return matches[0]
        return None

    def find_office_counterparty_and_account(self):
        """Находит получателя по платежу-образцу, затем по всем контрагентам."""

        def normalized(value):
            return " ".join(str(value or "").split()).casefold().replace("ё", "е")

        def has_office_account(account):
            fields = (
                account.get("name"),
                account.get("accountNumber"),
                account.get("bankName"),
            )
            return any("офис" in normalized(value) for value in fields)

        diagnostics = {}

        def remember_candidate(candidate, accounts=None, account_error=""):
            href = reference_href(candidate)
            if not href:
                return
            candidate_id = href.rstrip("/").rsplit("/", 1)[-1]
            record = diagnostics.setdefault(
                candidate_id,
                {
                    "candidate": candidate,
                    "accounts": [],
                    "account_error": "",
                },
            )
            if accounts is not None:
                record["accounts"] = [
                    account
                    for account in accounts
                    if isinstance(account, dict)
                ]
            if account_error:
                record["account_error"] = account_error

        def priority(candidate):
            name = normalized(candidate.get("name"))
            company_type = normalized(candidate.get("companyType"))
            is_entrepreneur = (
                "ип " in f"{name} "
                or company_type == "entrepreneur"
            )
            return (0 if is_entrepreneur else 1, name)

        paymentout_error = ""
        try:
            payment_payload = self.get_json(
                "entity/paymentout",
                params={
                    "order": "moment,desc",
                    "limit": 50,
                    "expand": "agent,agentAccount",
                },
            )
            payment_rows = payment_payload.get("rows")
            if not isinstance(payment_rows, list):
                raise RuntimeError(
                    "Ответ /entity/paymentout не содержит список rows."
                )
            for payment in payment_rows:
                if not isinstance(payment, dict):
                    continue
                agent = payment.get("agent")
                agent_account = payment.get("agentAccount")
                if not isinstance(agent, dict) or not isinstance(
                    agent_account, dict
                ):
                    continue
                agent_name = normalized(agent.get("name"))
                agent_inn = str(agent.get("inn") or "").strip()
                if (
                    agent_inn != TRANSFER_OFFICE_INN
                    and "чаплиев" not in agent_name
                ):
                    continue
                remember_candidate(agent, [agent_account])
                if (
                    has_office_account(agent_account)
                    and reference_href(agent)
                    and reference_href(agent_account)
                ):
                    return agent, agent_account
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            paymentout_error = str(error)

        candidates = []
        candidate_query_errors = []
        try:
            candidates = self.get_limited_entities(
                "counterparty",
                limit=20,
                filter_expression=(
                    f"inn={TRANSFER_OFFICE_INN};archived=true;archived=false"
                ),
            )
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            candidate_query_errors.append(f"поиск по ИНН: {error}")

        if not candidates:
            try:
                candidates = self.get_limited_entities(
                    "counterparty",
                    limit=30,
                    search="Чаплиев",
                    filter_expression="archived=true;archived=false",
                )
            except (OSError, RuntimeError, TypeError, ValueError) as error:
                candidate_query_errors.append(f"поиск по имени: {error}")

        valid_candidates = [
            candidate
            for candidate in candidates
            if isinstance(candidate, dict) and reference_href(candidate)
        ]
        valid_candidates.sort(key=priority)

        for candidate in valid_candidates:
            counterparty_href = reference_href(candidate).rstrip("/")
            if "/entity/counterparty/" not in counterparty_href:
                remember_candidate(candidate, account_error="неожиданный meta.href")
                continue
            counterparty_id = counterparty_href.rsplit("/", 1)[-1]
            try:
                accounts = self.get_all_entities(
                    f"counterparty/{counterparty_id}/accounts"
                )
            except (OSError, RuntimeError, TypeError, ValueError) as error:
                remember_candidate(candidate, account_error=str(error))
                continue
            remember_candidate(candidate, accounts)
            for account in accounts:
                if (
                    isinstance(account, dict)
                    and has_office_account(account)
                    and reference_href(account)
                ):
                    return candidate, account

        details = []
        for candidate_id, record in diagnostics.items():
            candidate = record["candidate"]
            account_descriptions = []
            for account in record["accounts"]:
                account_descriptions.append(
                    "name={!r}, accountNumber={!r}, bankName={!r}".format(
                        account.get("name"),
                        account.get("accountNumber"),
                        account.get("bankName"),
                    )
                )
            if record["account_error"]:
                account_descriptions.append(
                    f"ошибка загрузки счетов: {record['account_error']}"
                )
            details.append(
                "id={!r}, archived={!r}, name={!r}, accounts=[{}]".format(
                    candidate_id,
                    candidate.get("archived"),
                    candidate.get("name"),
                    "; ".join(account_descriptions) or "нет",
                )
            )

        message = (
            f"Не удалось найти получателя с ИНН {TRANSFER_OFFICE_INN} "
            f"и счётом «{TRANSFER_OFFICE_AGENT_NAME}»."
        )
        if paymentout_error:
            message += f"\nОшибка поиска по платежам: {paymentout_error}"
        if candidate_query_errors:
            message += "\nОшибки поиска контрагента: " + "; ".join(
                candidate_query_errors
            )
        message += "\nНайденные контрагенты: " + (
            "\n".join(details) if details else "нет"
        )
        raise RuntimeError(message)

    def prepare_incoming_payment(
        self,
        city,
        selected_income_item_name,
        income_attr_meta,
        selected_item_meta,
    ):
        """Находит реквизиты города по общему словарю имен организаций."""
        city_key = str(city or "").strip()
        organization_name = CITY_TO_ORG_NAME.get(city_key)
        if organization_name is None:
            raise ValueError(f"Для города «{city}» не задана организация.")
        organization = self.find_exact_entity(
            "organization",
            organization_name,
            "организация",
            timeout=10,
        )
        entity_names = tuple(dict.fromkeys((city_key, organization_name)))

        def find_city_entity(entity_path, label, required):
            for expected_name in entity_names:
                matches = self.get_exact_entity_matches(
                    entity_path,
                    expected_name,
                    label,
                    timeout=10,
                )
                if len(matches) > 1:
                    raise RuntimeError(
                        f"В МойСклад найдено несколько {label} "
                        f"«{expected_name}»."
                    )
                if matches:
                    return matches[0]
            if required:
                names = " или ".join(f"«{name}»" for name in entity_names)
                raise RuntimeError(
                    f"В МойСклад не найден {label} {names}."
                )
            return None

        agent = find_city_entity("counterparty", "контрагент", required=False)
        if agent is None:
            agent = organization
        project = find_city_entity("project", "проект", required=False)

        income_item_name = str(selected_income_item_name or "").strip()
        if not income_item_name:
            raise ValueError("Выберите статью дохода.")
        if (
            not isinstance(income_attr_meta, dict)
            or not income_attr_meta.get("href")
            or not isinstance(selected_item_meta, dict)
            or not selected_item_meta.get("href")
        ):
            raise ValueError(
                f"Для статьи «{income_item_name}» отсутствует meta.href."
            )

        return {
            "organization": organization,
            "organizationAccount": None,
            "agent": agent,
            "project": project,
            "income_attr_meta": income_attr_meta,
            "income_item_meta": selected_item_meta,
            "organization_name": entity_name(organization) or city,
            "agent_name": str(agent.get("name") or "").strip(),
            "agent_display_name": (
                str(agent.get("name") or "").strip() or organization_name
            ),
            "income_item_name": income_item_name,
            "project_name": (
                str(project.get("name", "")).strip()
                if project
                else "не найден"
            ),
        }

    def find_outgoing_expense_references(self, city, organization=None):
        """Находит организацию и контрагента расходов по общему city mapping."""
        if organization is None:
            organization = self.find_organization(city)
        organization_name = CITY_TO_ORG_NAME.get(str(city or "").strip())
        if organization_name is None:
            raise ValueError(f"Для города «{city}» не задана организация.")
        requested_agent_names = tuple(
            dict.fromkeys(
                (
                    f"Расходы {str(city).strip()}",
                    f"Расходы {organization_name}",
                )
            )
        )
        agent = None
        for requested_name in requested_agent_names:
            agent = self.find_entity_by_search(
                "counterparty",
                requested_name,
                "контрагент",
                limit=20,
                required=False,
            )
            if agent is not None:
                break
        if agent is None:
            raise RuntimeError(
                f"Не найден контрагент «{requested_agent_names[0]}» "
                f"или «{requested_agent_names[-1]}»."
            )
        return organization, agent

    def prepare_outgoing_payment(self, city, selected_expense_item_meta):
        """Находит организацию и строго соответствующего контрагента расходного платежа."""
        organization, agent = self.find_outgoing_expense_references(city)
        if not isinstance(selected_expense_item_meta, dict):
            raise ValueError("Статья расходов не выбрана.")
        return {
            "organization": organization,
            "agent": agent,
            "expense_item_meta": selected_expense_item_meta,
            "organization_name": (
                entity_name(organization)
                or CITY_TO_ORG_NAME.get(str(city or "").strip(), city)
            ),
            "agent_name": str(agent.get("name", "")).strip(),
        }

    def create_outgoing_payment(self, payment_references, sum_cents, comment=""):
        """Создает исходящий платеж без привязки к счету организации."""
        organization_meta = payment_references["organization"].get("meta")
        agent_meta = payment_references["agent"].get("meta")
        expense_meta = payment_references["expense_item_meta"]
        owner = payment_references.get("owner")
        owner_meta = owner.get("meta") if isinstance(owner, dict) else None
        if not isinstance(organization_meta, dict) or not organization_meta.get("href"):
            raise ValueError("У организации отсутствует ссылка meta.href.")
        if not isinstance(agent_meta, dict) or not agent_meta.get("href"):
            raise ValueError("У контрагента отсутствует ссылка meta.href.")
        if not isinstance(expense_meta, dict) or not expense_meta.get("href"):
            raise ValueError("У статьи расходов отсутствует ссылка meta.href.")
        if not isinstance(owner_meta, dict) or not owner_meta.get("href"):
            raise ValueError("Выберите сотрудника-владельца документа.")

        body = {
            "organization": {"meta": organization_meta},
            "agent": {"meta": agent_meta},
            "expenseItem": {"meta": expense_meta},
            "owner": {"meta": owner_meta},
            "sum": sum_cents,
            "applicable": True,
        }
        comment = str(comment or "").strip()
        if comment:
            body["description"] = comment
        return self.post_json("entity/paymentout", body)

    def prepare_interbranch_money_transfer(
        self,
        source_city,
        author,
    ):
        """Находит реквизиты платежа из филиала в фиксированный офис."""
        source_city = str(source_city or "").strip()
        source_org_name = CITY_TO_ORG_NAME.get(source_city)
        if source_org_name is None:
            raise ValueError(f"Для города «{source_city}» не задана организация.")
        if not isinstance(author, dict) or not reference_href(author):
            raise ValueError("Не выбран сотрудник-автор.")

        source_organization = self.find_entity_by_search(
            "organization",
            source_org_name,
            f"организация «{source_org_name}»",
            limit=100,
        )
        organization_account = self.find_organization_account(
            source_organization,
            source_city,
        )

        expense_items = self.get_limited_entities("expenseitem", limit=100)
        expense_item = self.find_named_entity_by_candidates(
            expense_items,
            ("Перемещение",),
            "статья расходов «Перемещение»",
            required=False,
        )
        if expense_item is None:
            raise RuntimeError(
                "В МойСклад не найдена статья расходов «Перемещение» "
                "среди первых 100 статей."
            )

        destination_agent, agent_account = (
            self.find_office_counterparty_and_account()
        )

        project_rows = self.get_limited_entities(
            "project",
            limit=100,
            search=source_org_name,
        )
        source_project = self.find_named_entity_by_candidates(
            project_rows,
            (source_org_name,),
            f"проект филиала «{source_org_name}»",
            required=False,
        )

        return {
            "source_organization": source_organization,
            "outgoing_agent": destination_agent,
            "organization_account": organization_account,
            "agent_account": agent_account,
            "expense_item": expense_item,
            "author": author,
            "source_project": source_project,
        }

    def create_interbranch_money_transfer(
        self,
        references,
        sum_cents,
        comment,
    ):
        """Создаёт один исходящий платёж для перемещения денег."""
        if not isinstance(sum_cents, int) or sum_cents <= 0:
            raise ValueError("Сумма перемещения должна быть больше нуля.")
        comment = str(comment or "")
        source_org = references["source_organization"]
        outgoing_agent = references["outgoing_agent"]
        expense_item = references["expense_item"]
        author = references["author"]

        def meta_for(entity, label):
            meta = entity.get("meta") if isinstance(entity, dict) else None
            if not isinstance(meta, dict) or not meta.get("href"):
                raise ValueError(f"У сущности «{label}» отсутствует meta.href.")
            return meta

        outgoing_body = {
            "organization": {"meta": meta_for(source_org, "Откуда")},
            "agent": {
                "meta": meta_for(outgoing_agent, "контрагент-получатель")
            },
            "expenseItem": {"meta": meta_for(expense_item, "Перемещение")},
            "owner": {"meta": meta_for(author, "автор")},
            "sum": sum_cents,
            "applicable": True,
            "paymentPurpose": comment,
            "description": comment,
        }
        organization_account = references.get("organization_account")
        if organization_account is not None:
            outgoing_body["organizationAccount"] = {
                "meta": meta_for(organization_account, "счёт организации")
            }
        agent_account = references.get("agent_account")
        if agent_account is not None:
            outgoing_body["agentAccount"] = {
                "meta": meta_for(agent_account, "счёт контрагента")
            }
        source_project = references.get("source_project")
        if source_project is not None:
            outgoing_body["project"] = {
                "meta": meta_for(source_project, "проект Откуда")
            }

        try:
            return self.post_json("entity/paymentout", outgoing_body)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            raise InterbranchOutgoingPaymentError(
                str(error),
                (
                    self.last_post_http_status is None
                    or self.last_post_http_status >= 500
                ),
            ) from error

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
        income_attr_meta = payment_references.get("income_attr_meta")
        income_item_meta = payment_references.get("income_item_meta")
        owner = payment_references.get("owner")
        owner_meta = owner.get("meta") if isinstance(owner, dict) else None
        if (
            not isinstance(organization_meta, dict)
            or not organization_meta.get("href")
            or not isinstance(agent_meta, dict)
            or not agent_meta.get("href")
            or not isinstance(income_item_meta, dict)
            or not income_item_meta.get("href")
            or not isinstance(owner_meta, dict)
            or not owner_meta.get("href")
        ):
            raise ValueError(
                "У организации, агента, статьи или сотрудника отсутствует "
                "исходная meta.href."
            )
        # Передаем оригинальные meta API без подмены типов сущностей.
        body = {
            "organization": {"meta": organization_meta},
            "agent": {"meta": agent_meta},
            "owner": {"meta": owner_meta},
            "incomeItem": {"meta": income_item_meta},
            "moment": datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S"),
            "description": "перемещение дс",
            "sum": sum_cents,
            "applicable": True,
        }
        if isinstance(income_attr_meta, dict) and income_attr_meta.get("href"):
            body["attributes"] = [
                {
                    "meta": income_attr_meta,
                    "value": {"meta": income_item_meta},
                }
            ]
        project = payment_references.get("project")
        if project is not None:
            project_href = reference_href(project)
            project_meta = project.get("meta")
            if not project_href or not isinstance(project_meta, dict):
                raise ValueError(
                    "У проекта отсутствует ссылка meta.href."
                )
            body["project"] = {"meta": project_meta}
        organization_account = payment_references.get("organizationAccount")
        if organization_account is not None:
            account_meta = organization_account.get("meta")
            if not isinstance(account_meta, dict) or not account_meta.get("href"):
                raise ValueError(
                    "У счета организации отсутствует ссылка meta.href."
                )
            body["organizationAccount"] = {"meta": account_meta}
        return self.post_json("entity/paymentin", body)

    @staticmethod
    def find_retail_store(rows, city):
        """Находит точку по точному имени, затем при необходимости по городу."""
        expected_name = CITY_TO_RETAILSTORE_NAME.get(city, city)
        normalized_expected = " ".join(expected_name.split()).casefold()
        named_rows = [
            row
            for row in rows
            if isinstance(row, dict)
            and str(row.get("name", "")).strip()
            and reference_href(row)
        ]
        exact_matches = [
            row for row in named_rows
            if " ".join(str(row.get("name", "")).split()).casefold()
            == normalized_expected
        ]
        if len(exact_matches) == 1:
            return exact_matches[0]
        if len(exact_matches) > 1:
            matches = ", ".join(str(row.get("name", "")).strip() for row in exact_matches)
            raise RuntimeError(
                f"Найдено несколько точек продаж с названием "
                f"«{expected_name}»: {matches}."
            )

        contains_matches = []
        if city not in CITY_TO_RETAILSTORE_NAME:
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
            f"Не найдена точка продаж «{expected_name}» для города «{city}». "
            f"Найденные названия: {names_text}."
        )

    def prepare_retail_drawer_cashout(
        self,
        city,
        employee_meta,
        employee_name="",
    ):
        """Находит организацию и открытую смену для выплаты из кассы."""
        if not isinstance(employee_meta, dict) or not employee_meta.get("href"):
            raise ValueError("У выбранного сотрудника отсутствует meta.href.")
        organization = self.find_organization(city)
        retail_store = self.find_retail_store(
            self.get_all_entities("retailstore"),
            city,
        )
        retail_store_href = reference_href(retail_store)
        if not retail_store_href:
            raise RuntimeError(
                f"У точки «{city}» отсутствует ссылка meta.href."
            )

        payload = self.get_json(
            "entity/retailshift",
            params={
                "filter": f"retailStore={retail_store_href}",
                "order": "moment,desc",
                "limit": 20,
            },
        )
        shifts = payload.get("rows")
        if not isinstance(shifts, list):
            raise RuntimeError(
                "Ответ МойСклад для розничных смен не содержит список rows."
            )
        closed_shifts = [
            shift
            for shift in shifts
            if isinstance(shift, dict)
            and shift.get("closeDate")
            and reference_href(shift.get("retailStore")).rstrip("/")
            == retail_store_href.rstrip("/")
            and reference_href(shift)
        ]
        if not closed_shifts:
            raise RuntimeError(
                f'Для точки "{city}" не найдена закрытая смена'
            )
        latest_closed_shift = max(
            closed_shifts,
            key=lambda shift: str(shift.get("moment") or ""),
        )

        return {
            "organization": organization,
            "retail_store": retail_store,
            "retail_shift": latest_closed_shift,
            "agent_meta": employee_meta,
            "owner_meta": employee_meta,
            "employee_name": (
                " ".join(str(employee_name or "").split())
                or str(employee_meta.get("name") or "").strip()
            ),
        }

    @staticmethod
    def _is_cashout_agent_type_error(error_message, status_code):
        """Detects an explicit API rejection of the employee entity as agent."""
        if status_code not in (400, 422):
            return False
        message = str(error_message or "").casefold()
        return "agent" in message and any(
            marker in message
            for marker in (
                "type",
                "тип",
                "counterparty",
                "контрагент",
                "employee",
                "сотрудник",
            )
        )

    def find_or_create_individual_counterparty(self, employee_name):
        """Finds or creates a counterparty fallback for retail cash payouts."""
        employee_name = " ".join(str(employee_name or "").split())
        if not employee_name:
            raise ValueError(
                "Для выплаты нужен сотрудник с указанным именем."
            )
        matches = self.get_exact_entity_matches(
            "counterparty",
            employee_name,
            "контрагент",
        )
        if len(matches) > 1:
            raise RuntimeError(
                f"Найдено несколько контрагентов «{employee_name}»."
            )
        if matches:
            return matches[0]["meta"]

        counterparty = self.post_json(
            "entity/counterparty",
            {
                "name": employee_name,
                "companyType": "individual",
            },
        )
        counterparty_meta = counterparty.get("meta")
        if not isinstance(counterparty_meta, dict) or not counterparty_meta.get(
            "href"
        ):
            raise RuntimeError(
                f"Созданный контрагент «{employee_name}» "
                "не содержит meta.href."
            )
        return counterparty_meta

    def create_retail_drawer_cashout(
        self,
        cashout_references,
        sum_cents,
    ):
        """Creates an applicable retail drawer cashout for the selected employee."""
        organization = cashout_references.get("organization")
        retail_shift = cashout_references.get("retail_shift")
        organization_meta = (
            organization.get("meta") if isinstance(organization, dict) else None
        )
        shift_meta = (
            retail_shift.get("meta")
            if isinstance(retail_shift, dict)
            else None
        )
        agent_meta = cashout_references.get("agent_meta")
        owner_meta = cashout_references.get("owner_meta")
        for label, meta in (
            ("организации", organization_meta),
            ("открытой смены", shift_meta),
            ("сотрудника-получателя", agent_meta),
            ("владельца документа", owner_meta),
        ):
            if not isinstance(meta, dict) or not meta.get("href"):
                raise ValueError(
                    f"У {label} отсутствует ссылка meta.href."
                )
        if not isinstance(sum_cents, int) or sum_cents <= 0:
            raise ValueError("Сумма выплаты должна быть больше нуля.")

        body = {
            "organization": {"meta": organization_meta},
            "retailShift": {"meta": shift_meta},
            "agent": {"meta": agent_meta},
            "owner": {"meta": owner_meta},
            "sum": sum_cents,
            "applicable": True,
            "description": "перемещение денег при закрытии",
        }
        try:
            return self.post_json("entity/retaildrawercashout", body)
        except RuntimeError as error:
            if not self._is_cashout_agent_type_error(
                error,
                self.last_post_http_status,
            ):
                raise

        recipient_meta = self.find_or_create_individual_counterparty(
            cashout_references.get("employee_name")
        )
        body["agent"] = {"meta": recipient_meta}
        return self.post_json("entity/retaildrawercashout", body)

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

    def get_evening_entity_rows(self, entity_path, filter_value, expand):
        """Загружает все строки отчета страницами по 100 сущностей."""
        all_rows = []
        offset = 0
        while True:
            payload = self.get_json(
                f"entity/{entity_path}",
                params={
                    "filter": filter_value,
                    "expand": expand,
                    "limit": 100,
                    "offset": offset,
                },
            )
            rows = payload.get("rows")
            if not isinstance(rows, list):
                raise RuntimeError(
                    f"Ответ МойСклад для {entity_path} не содержит список rows."
                )
            all_rows.extend(rows)
            if len(rows) < 100:
                return all_rows
            offset += len(rows)

    @staticmethod
    def _evening_position_rows(document):
        positions = document.get("positions")
        rows = positions.get("rows") if isinstance(positions, dict) else None
        return rows if isinstance(rows, list) else []

    @staticmethod
    def _evening_position_amount(position):
        try:
            price = Decimal(str(position.get("price", 0)))
            quantity = Decimal(str(position.get("quantity", 0)))
            discount = Decimal(str(position.get("discount", 0)))
        except (InvalidOperation, TypeError, ValueError) as error:
            raise RuntimeError("В документе найдена позиция с некорректной суммой.") from error
        if not all(value.is_finite() for value in (price, quantity, discount)):
            raise RuntimeError("В документе найдена позиция с некорректной суммой.")
        if quantity < 0 or price < 0 or discount < 0 or discount > 100:
            raise RuntimeError("В документе найдена позиция с некорректной суммой.")
        return (price * quantity * (Decimal(100) - discount) / Decimal(10000)).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

    @staticmethod
    def _evening_position_name(position):
        assortment = position.get("assortment")
        if isinstance(assortment, dict):
            name = str(assortment.get("name") or "").strip()
            if name:
                return name
        return str(position.get("name") or "Товар/услуга без названия").strip()

    @staticmethod
    def _evening_payment_rows(document):
        payments = document.get("payments")
        if isinstance(payments, dict):
            rows = payments.get("rows")
            if isinstance(rows, list):
                return rows
        return payments if isinstance(payments, list) else []

    @staticmethod
    def _normalize_evening_payment_method(value):
        name = str(value or "").strip()
        if name.casefold() in {"эквайринг", "безналичные", "безнал"}:
            return "Карта"
        return name

    def _evening_document_payment_info(self, document, include_state=True):
        payment_fields = (
            ("cashSum", "Наличные"),
            ("noCashSum", "Карта"),
            ("creditSum", "Кредит"),
            ("qrSum", "СБП"),
        )
        field_totals = {}
        for field, method in payment_fields:
            amount = cents_to_amount(document.get(field, 0), field)
            if amount > 0:
                field_totals[method] = (
                    field_totals.get(method, Decimal(0)) + amount
                )

        state = document.get("state")
        state_name = (
            str(state.get("name") or "").strip()
            if include_state and isinstance(state, dict)
            else ""
        )
        if state_name and state_name.casefold() not in {
            "оплачен",
            "частично оплачен",
            "не оплачен",
        }:
            method = self._normalize_evening_payment_method(state_name)
            paid = cents_to_amount(document.get("payedSum", 0), "payedSum")
            if paid <= 0:
                paid = sum(field_totals.values(), Decimal(0))
            return [method], ({method: paid} if paid > 0 else {})

        return list(field_totals), field_totals

    @staticmethod
    def _evening_employee_name(value):
        if isinstance(value, dict):
            value = value.get("name")
        return str(value or "").strip() if isinstance(value, str) else ""

    def _evening_author_surname(self, document, owner_cache):
        owner = document.get("owner")
        owner_name = self._evening_employee_name(owner)
        owner_href = reference_href(owner) if isinstance(owner, dict) else ""
        if owner_name:
            if owner_href:
                owner_cache[owner_href] = owner_name
        elif owner_href:
            if owner_href not in owner_cache:
                owner_details = self.get_json(owner_href)
                owner_cache[owner_href] = self._evening_employee_name(
                    owner_details
                )
            owner_name = owner_cache[owner_href]

        if not owner_name:
            for field in ("createdBy", "updatedBy"):
                owner_name = self._evening_employee_name(document.get(field))
                if owner_name:
                    break
        return owner_name.split()[0] if owner_name else ""

    def _evening_order_payment_info(self, order, demand_cache):
        """Находит способы оплаты по отгрузкам, платежам и полям заказа."""
        demands = order.get("demands")
        if isinstance(demands, dict):
            demands = demands.get("rows")
        if not isinstance(demands, list):
            demands = []

        demand_methods = []
        demand_amounts = {}
        for demand_reference in demands:
            if not isinstance(demand_reference, dict):
                continue
            meta = demand_reference.get("meta")
            if not isinstance(meta, dict):
                continue
            if str(meta.get("type") or "").casefold() != "retaildemand":
                continue
            href = str(meta.get("href") or "").strip()
            demand = demand_reference
            has_expanded_payment_data = (
                isinstance(demand.get("state"), dict)
                or any(
                    field in demand
                    for field in ("cashSum", "noCashSum", "creditSum", "qrSum")
                )
            )
            if href and not has_expanded_payment_data:
                if href not in demand_cache:
                    demand_cache[href] = self.get_json(href)
                demand = demand_cache[href]
            methods, amounts = self._evening_document_payment_info(demand)
            for method in methods:
                if method not in demand_methods:
                    demand_methods.append(method)
            for method, amount in amounts.items():
                demand_amounts[method] = (
                    demand_amounts.get(method, Decimal(0)) + amount
                )

        payment_methods = []
        payment_amounts = {}
        payment_method_names = {
            "cashin": "Наличные",
            "paymentin": "Карта",
        }
        for payment in self._evening_payment_rows(order):
            if not isinstance(payment, dict):
                continue
            meta = payment.get("meta")
            payment_type = (
                str(meta.get("type") or "").casefold()
                if isinstance(meta, dict)
                else ""
            )
            method = payment_method_names.get(payment_type)
            if not method:
                continue
            if method not in payment_methods:
                payment_methods.append(method)
            amount_value = payment.get("sum")
            if amount_value is None:
                amount_value = payment.get("paidSum")
            if (
                amount_value is None
                and isinstance(meta, dict)
                and meta.get("href")
            ):
                payment_document = self.get_json(meta["href"])
                amount_value = payment_document.get(
                    "sum",
                    payment_document.get("paidSum"),
                )
            if amount_value is not None:
                payment_amounts[method] = (
                    payment_amounts.get(method, Decimal(0))
                    + cents_to_amount(amount_value, "sum платежа")
                )

        if demand_methods:
            return demand_methods, demand_amounts or payment_amounts
        if payment_methods:
            return payment_methods, payment_amounts
        return self._evening_document_payment_info(
            order,
            include_state=False,
        )

    @staticmethod
    def _evening_order_has_retail_demand(order):
        demands = order.get("demands")
        if isinstance(demands, dict):
            demands = demands.get("rows")
        if not isinstance(demands, list):
            return False
        return any(
            isinstance(demand, dict)
            and isinstance(demand.get("meta"), dict)
            and str(demand["meta"].get("type") or "").casefold()
            == "retaildemand"
            for demand in demands
        )

    def find_gift_product_folder_href(self):
        """Находит папку подарков, предпочитая точное имя в 1. Магазин."""
        folders = self.get_all_entities("productfolder")
        candidates = []
        for folder in folders:
            if not isinstance(folder, dict):
                continue
            name = str(folder.get("name") or "").strip().casefold()
            href = reference_href(folder)
            if "подарки" not in name or not href:
                continue
            candidates.append((folder, href, name == "1.4 подарки"))

        if not candidates:
            return ""
        store_candidates = [
            item for item in candidates
            if "1. магазин" in str(item[0].get("pathName") or "").casefold()
        ]
        if store_candidates:
            candidates = store_candidates
        exact_candidates = [item for item in candidates if item[2]]
        if exact_candidates:
            candidates = exact_candidates
        unique_hrefs = {item[1].casefold(): item[1] for item in candidates}
        return next(iter(unique_hrefs.values())) if len(unique_hrefs) == 1 else ""

    @staticmethod
    def _is_evening_gift_position(position, gift_folder_href):
        assortment = position.get("assortment")
        if not isinstance(assortment, dict):
            return False
        product_folder = assortment.get("productFolder")
        folder_meta = (
            product_folder.get("meta")
            if isinstance(product_folder, dict)
            else None
        )
        position_folder_href = (
            str(folder_meta.get("href") or "").strip()
            if isinstance(folder_meta, dict)
            else ""
        )
        if (
            gift_folder_href
            and position_folder_href
            and position_folder_href.casefold() == gift_folder_href.casefold()
        ):
            return True
        path_name = str(assortment.get("pathName") or "").casefold()
        return "подарки" in path_name

    def _evening_report_positions(self, document, gift_folder_href):
        """Возвращает печатные позиции и долю стоимости без подарков."""
        positions = [
            position
            for position in self._evening_position_rows(document)
            if isinstance(position, dict)
        ]
        prepared = []
        total_amount = Decimal(0)
        eligible_amount = Decimal(0)
        has_gifts = False
        for position in positions:
            amount = self._evening_position_amount(position)
            total_amount += amount
            is_gift = self._is_evening_gift_position(
                position,
                gift_folder_href,
            )
            has_gifts = has_gifts or is_gift
            if not is_gift:
                eligible_amount += amount
                prepared.append(
                    {
                        "name": self._evening_position_name(position),
                        "quantity": Decimal(str(position.get("quantity", 0))),
                        "amount": amount,
                    }
                )

        ratio = Decimal(1)
        if has_gifts:
            ratio = (
                min(Decimal(1), eligible_amount / total_amount)
                if total_amount > 0
                else Decimal(0)
            )
        return prepared, ratio

    @staticmethod
    def _scale_evening_total(amount, ratio):
        return (amount * ratio).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

    def get_evening_report_data(self, city, report_day=None):
        """Собирает продажи и заказы выбранного города за один календарный день."""
        if not city or city == STORE_PLACEHOLDER:
            raise ValueError("Сначала выберите магазин в верхнем меню")
        report_day = report_day or datetime.now().astimezone().strftime("%Y-%m-%d")
        start_moment = f"{report_day} 00:00:00"
        end_moment = f"{report_day} 23:59:59"
        retail_store = self.find_retail_store(
            self.get_all_entities("retailstore"),
            city,
        )
        retail_filter = (
            f"moment>={start_moment};moment<={end_moment};"
            f"retailStore={reference_href(retail_store)}"
        )
        retail_demands = self.get_evening_entity_rows(
            "retaildemand",
            retail_filter,
            "positions.assortment,owner,state",
        )
        organization = self.find_organization(city)
        organization_href = reference_href(organization)
        order_filter = (
            f"moment>={start_moment};moment<={end_moment};"
            f"organization={organization_href}"
        )
        orders = self.get_evening_entity_rows(
            "customerorder",
            order_filter,
            "positions.assortment,payments,demands,owner",
        )
        _organization, expense_agent = self.find_outgoing_expense_references(
            city,
            organization,
        )
        expense_agent_href = reference_href(expense_agent)
        if not expense_agent_href:
            raise RuntimeError(
                f"У контрагента расходов для города «{city}» отсутствует meta.href."
            )
        expense_filter = (
            f"moment>={start_moment};moment<={end_moment};"
            f"applicable=true;agent={expense_agent_href}"
        )
        outgoing_payments = self.get_evening_entity_rows(
            "paymentout",
            expense_filter,
            "agent,expenseItem,owner",
        )
        gift_folder_href = self.find_gift_product_folder_href()
        retail_items = []
        order_items = []
        expenses = []
        payment_totals = {}
        owner_cache = {}
        demand_cache = {}

        for demand in retail_demands:
            if not isinstance(demand, dict):
                continue
            author = self._evening_author_surname(demand, owner_cache)
            payment_methods, amounts = self._evening_document_payment_info(demand)
            positions, eligible_ratio = self._evening_report_positions(
                demand,
                gift_folder_href,
            )
            payment_label = " / ".join(payment_methods) or "Не оплачен"
            for method, amount in amounts.items():
                payment_totals[method] = (
                    payment_totals.get(method, Decimal(0))
                    + self._scale_evening_total(amount, eligible_ratio)
                )
            for position in positions:
                retail_items.append(
                    {
                        **position,
                        "payment": payment_label,
                        "author": author,
                    }
                )

        for order in orders:
            if not isinstance(order, dict):
                continue
            if self._evening_order_has_retail_demand(order):
                continue
            author = self._evening_author_surname(order, owner_cache)
            order_sum = cents_to_amount(order.get("sum", 0), "sum")
            if order_sum <= 0:
                continue
            shipped_sum = cents_to_amount(
                order.get("shippedSum", 0),
                "shippedSum",
            )
            if shipped_sum < order_sum:
                continue

            positions, eligible_ratio = self._evening_report_positions(
                order,
                gift_folder_href,
            )
            payment_methods, amounts = self._evening_order_payment_info(
                order,
                demand_cache,
            )
            payed_sum = cents_to_amount(order.get("payedSum", 0), "payedSum")
            eligible_payed_sum = self._scale_evening_total(
                payed_sum,
                eligible_ratio,
            )
            if amounts:
                for method, amount in amounts.items():
                    payment_totals[method] = (
                        payment_totals.get(method, Decimal(0))
                        + self._scale_evening_total(amount, eligible_ratio)
                    )
            elif len(payment_methods) == 1 and eligible_payed_sum > 0:
                method = payment_methods[0]
                payment_totals[method] = (
                    payment_totals.get(method, Decimal(0))
                    + eligible_payed_sum
                )
            payment_label = ", ".join(payment_methods) or "Не оплачен"

            for position in positions:
                order_items.append(
                    {
                        **position,
                        "payment": payment_label,
                        "author": author,
                    }
                )

        for payment in outgoing_payments:
            if (
                not isinstance(payment, dict)
                or payment.get("applicable") is not True
                or reference_href(payment.get("agent")) != expense_agent_href
            ):
                continue
            expense_item = payment.get("expenseItem")
            expense_item_name = (
                str(expense_item.get("name") or "").strip()
                if isinstance(expense_item, dict)
                else ""
            )
            purpose = str(
                payment.get("paymentPurpose") or payment.get("description") or ""
            ).strip()
            if purpose and expense_item_name:
                expense_name = (
                    purpose
                    if purpose.casefold() == expense_item_name.casefold()
                    else f"{purpose} ({expense_item_name})"
                )
            else:
                expense_name = purpose or expense_item_name or "Расход без назначения"
            expenses.append(
                {
                    "name": expense_name,
                    "amount": cents_to_amount(payment.get("sum", 0), "sum расхода"),
                    "author": self._evening_author_surname(payment, owner_cache),
                }
            )

        return {
            "day": report_day,
            "retail_items": retail_items,
            "order_items": order_items,
            "expenses": expenses,
            "payment_totals": payment_totals,
        }

    def load_cash_values(self, city, report_day=None):
        """Загружает баланс кассы и розничные продажи для выбранного города."""
        retail_store = self.find_retail_store(
            self.get_all_entities("retailstore"),
            city,
        )

        report_day = report_day or datetime.now().astimezone().strftime("%Y-%m-%d")
        moment_from = f"{report_day} 00:00:00"
        moment_to = f"{report_day} 23:59:59"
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
        borisoglebsk_matches = []
        account_names = []
        is_borisoglebsk = (
            self.normalize_entity_name(city) == "борисоглебск"
        )
        requires_cash_register = (
            is_borisoglebsk or city in CITY_TO_RETAILSTORE_NAME
        )
        cash_account_city_name = CITY_TO_RETAILSTORE_NAME.get(city, city)
        expected_account_names = tuple(
            dict.fromkeys(
                (
                    f"{CASH_ACCOUNT_PREFIX}{city}",
                    f"{CASH_ACCOUNT_PREFIX}{cash_account_city_name}",
                )
            )
        )
        normalized_expected_names = tuple(
            self.normalize_entity_name(name)
            for name in expected_account_names
        )
        flexible_matches = []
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

            normalized_account_name = self.normalize_entity_name(account_name)
            if is_borisoglebsk:
                if (
                    account_name.strip().lower()
                    in {
                        "борисоглебск (ип лифановский)",
                        "наличные борисоглебск",
                    }
                    and not account.get("accountNumber")
                ):
                    borisoglebsk_matches.append(row)
            elif (
                selected_row is None
                and normalized_account_name in normalized_expected_names
                and (
                    not requires_cash_register
                    or not account.get("accountNumber")
                )
            ):
                selected_row = row

            account_words = set(normalized_account_name.split())
            if (
                not is_borisoglebsk
                and "наличные" in account_words
                and not account_number_text
                and any(
                    set(expected_name.split()).issubset(account_words)
                    for expected_name in normalized_expected_names
                )
            ):
                flexible_matches.append(row)

        cash_account_names = [
            name
            for name in account_names
            if "наличные" in self.normalize_entity_name(name).split()
        ]
        cash_names_text = ", ".join(cash_account_names) if cash_account_names else "нет"
        if self.normalize_entity_name(city) == "борисоглебск":
            if len(borisoglebsk_matches) == 1:
                selected_row = borisoglebsk_matches[0]
            elif len(borisoglebsk_matches) > 1:
                raise RuntimeError(
                    "В отчете МойСклад найдено несколько подходящих касс "
                    "для города «Борисоглебск»."
                )
        elif selected_row is None:
            if len(flexible_matches) == 1:
                selected_row = flexible_matches[0]
            elif len(flexible_matches) > 1:
                matching_names = ", ".join(
                    str((row.get("account") or {}).get("name", "")).strip()
                    or "без названия"
                    for row in flexible_matches
                )
                raise RuntimeError(
                    f"В отчете МойСклад найдено несколько подходящих "
                    f"наличных счетов для города «{city}»: {matching_names}. "
                    f"Найденные счета со словом «наличные»: {cash_names_text}."
                )

        if selected_row is None:
            raise RuntimeError(
                f"В отчете МойСклад не найден наличный счет для города "
                f"«{city}». Найденные счета со словом «наличные»: "
                f"{cash_names_text}."
            )
        if "balance" not in selected_row:
            raise RuntimeError(
                f"В строке наличного счета для города «{city}» "
                "не найден баланс."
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

        self.cached_retail_cash_sum = cash_sales
        self.cached_retail_cash_sum_loaded = True
        return cash_balance, cash_sales


def main():
    # Идентификатор задается до создания окна, чтобы Windows использовала иконку KS-MS.
    app_id_error = set_windows_app_user_model_id()
    root = tk.Tk()
    root.title(f"KS-MS (ver{APP_VERSION})")
    root.tk.call("tk", "appname", f"KS-MS (ver{APP_VERSION})")
    root.resizable(True, True)
    root.configure(background="#141416")
    screen_h = root.winfo_screenheight()
    is_compact = screen_h <= 820
    icon_error = ""
    try:
        root.iconbitmap(resource_path("app.ico"))
    except (OSError, tk.TclError) as error:
        icon_error = f"Не удалось загрузить иконку приложения: {error}"

    background_color = "#141416"
    card_color = "#1E1E22"
    field_color = "#25252A"
    border_color = "#2E2E34"
    text_color = "#F5F5F7"
    muted_color = "#9E9EA7"
    accent_color = "#F7A81B"
    accent_hover_color = "#FFB938"
    error_color = "#FF707A"
    success_color = "#57C785"

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=card_color, foreground=text_color)
    style.configure("App.TFrame", background=card_color)
    style.configure(
        "Title.TLabel",
        background=card_color,
        foreground=text_color,
        font=("Segoe UI", 21, "bold"),
    )
    style.configure(
        "BrandName.TLabel",
        background=card_color,
        foreground=text_color,
        font=("Segoe UI", 14, "bold"),
    )
    style.configure(
        "BrandVersion.TLabel",
        background=card_color,
        foreground="#A0A0A0",
        font=("Segoe UI", 10),
    )
    style.configure(
        "Copyright.TLabel",
        background=card_color,
        foreground="#7A828E",
        font=("Segoe UI", 8),
    )
    style.configure(
        "Description.TLabel",
        background=card_color,
        foreground=muted_color,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Field.TLabel",
        background=card_color,
        foreground=text_color,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Section.TLabel",
        background=card_color,
        foreground=text_color,
        font=("Segoe UI", 11, "bold"),
    )
    style.configure(
        "ResultCaption.TLabel",
        background=card_color,
        foreground=muted_color,
        font=("Segoe UI", 10),
    )
    style.configure(
        "Result.TLabel",
        background=card_color,
        foreground=accent_color,
        font=("Segoe UI", 25, "bold"),
    )
    style.configure(
        "HomeTotal.TLabel",
        background=card_color,
        foreground=accent_color,
        font=("Segoe UI", 18, "bold"),
    )
    style.configure(
        "Logo.TLabel",
        background=card_color,
    )
    style.configure(
        "TEntry",
        fieldbackground=field_color,
        foreground=text_color,
        bordercolor=border_color,
        lightcolor=border_color,
        darkcolor=border_color,
        padding=(9, 7),
    )
    style.map(
        "TEntry",
        bordercolor=[("focus", accent_color), ("!focus", border_color)],
        lightcolor=[("focus", accent_color), ("!focus", border_color)],
        darkcolor=[("focus", accent_color), ("!focus", border_color)],
    )
    style.configure(
        "TCombobox",
        fieldbackground=field_color,
        background=field_color,
        foreground=text_color,
        arrowcolor=text_color,
        bordercolor=border_color,
        lightcolor=border_color,
        darkcolor=border_color,
        padding=(9, 7),
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", field_color), ("focus", field_color)],
        foreground=[("readonly", text_color)],
        selectbackground=[("readonly", field_color)],
        selectforeground=[("readonly", text_color)],
        bordercolor=[("focus", accent_color), ("!focus", border_color)],
        lightcolor=[("focus", accent_color), ("!focus", border_color)],
        darkcolor=[("focus", accent_color), ("!focus", border_color)],
    )
    style.configure("TSeparator", background=border_color)
    style.configure(
        "Action.TButton",
        background=accent_color,
        foreground=background_color,
        bordercolor=accent_color,
        borderwidth=0,
        relief="flat",
        font=("Segoe UI", 10, "bold"),
        padding=(14, 11),
    )
    style.configure(
        "Payout.TButton",
        background=accent_color,
        foreground=background_color,
        bordercolor=accent_color,
        borderwidth=0,
        relief="flat",
        font=("Segoe UI", 11, "bold"),
        padding=(12, 10),
    )
    style.map(
        "Payout.TButton",
        background=[
            ("disabled", border_color),
            ("pressed", accent_hover_color),
            ("active", accent_hover_color),
        ],
        foreground=[("disabled", muted_color), ("!disabled", background_color)],
        bordercolor=[("active", accent_hover_color), ("!active", accent_color)],
    )
    style.map(
        "Action.TButton",
        background=[
            ("disabled", border_color),
            ("pressed", accent_hover_color),
            ("active", accent_hover_color),
        ],
        foreground=[("disabled", muted_color), ("!disabled", background_color)],
        bordercolor=[("active", accent_hover_color), ("!active", accent_color)],
    )
    style.configure(
        "HeaderAction.TButton",
        background=accent_color,
        foreground=background_color,
        bordercolor=accent_color,
        borderwidth=0,
        relief="flat",
        font=("Segoe UI", 9, "bold"),
        padding=(10, 5),
    )
    style.map(
        "HeaderAction.TButton",
        background=[
            ("disabled", border_color),
            ("pressed", accent_hover_color),
            ("active", accent_hover_color),
        ],
        foreground=[("disabled", muted_color), ("!disabled", background_color)],
        bordercolor=[("active", accent_hover_color), ("!active", accent_color)],
    )
    style.configure(
        "Secondary.TButton",
        background=field_color,
        foreground=text_color,
        bordercolor=border_color,
        borderwidth=1,
        relief="flat",
        font=("Segoe UI", 10),
        padding=(12, 9),
    )
    style.map(
        "Secondary.TButton",
        background=[
            ("disabled", field_color),
            ("pressed", accent_color),
            ("active", accent_color),
        ],
        foreground=[("disabled", muted_color), ("active", background_color)],
        bordercolor=[("active", accent_color), ("!active", border_color)],
    )
    style.configure(
        "Navigation.TButton",
        background=field_color,
        foreground=text_color,
        bordercolor=border_color,
        borderwidth=1,
        relief="flat",
        font=("Segoe UI", 10),
        padding=(12, 9),
    )
    style.map(
        "Navigation.TButton",
        background=[
            ("disabled", field_color),
            ("pressed", accent_color),
            ("active", accent_color),
        ],
        foreground=[("disabled", muted_color), ("active", background_color)],
        bordercolor=[("active", accent_color), ("!active", border_color)],
    )
    style.configure(
        "Settings.TButton",
        background=field_color,
        foreground=text_color,
        bordercolor=border_color,
        borderwidth=1,
        relief="flat",
        font=("Segoe UI Symbol", 12),
        padding=(7, 5),
    )
    style.map(
        "Settings.TButton",
        background=[
            ("disabled", field_color),
            ("pressed", accent_color),
            ("active", accent_color),
        ],
        foreground=[("disabled", muted_color), ("active", background_color)],
        bordercolor=[("active", accent_color), ("!active", border_color)],
    )
    style.configure(
        "SectionToggle.TButton",
        background=field_color,
        foreground=text_color,
        bordercolor=border_color,
        borderwidth=1,
        relief="flat",
        anchor="w",
        font=("Segoe UI", 10),
        padding=(10, 7),
    )
    style.map(
        "SectionToggle.TButton",
        background=[
            ("disabled", field_color),
            ("pressed", accent_color),
            ("active", accent_color),
        ],
        foreground=[("disabled", muted_color), ("active", background_color)],
        bordercolor=[("active", accent_color), ("!active", border_color)],
    )
    style.configure(
        "Menu.TButton",
        background=field_color,
        foreground=text_color,
        bordercolor=border_color,
        borderwidth=1,
        relief="flat",
        font=("Segoe UI", 13, "bold"),
        padding=(18, 18),
    )
    style.map(
        "Menu.TButton",
        background=[
            ("disabled", field_color),
            ("pressed", accent_color),
            ("active", accent_color),
        ],
        foreground=[("disabled", muted_color), ("active", background_color)],
        bordercolor=[("active", accent_color), ("!active", border_color)],
    )
    style.configure(
        "StockMenu.TButton",
        background=field_color,
        foreground=text_color,
        bordercolor=border_color,
        borderwidth=1,
        relief="flat",
        font=("Segoe UI", 10, "bold"),
        padding=(9, 10),
    )
    style.map(
        "StockMenu.TButton",
        background=[
            ("disabled", field_color),
            ("pressed", accent_color),
            ("active", accent_color),
        ],
        foreground=[("disabled", muted_color), ("active", background_color)],
        bordercolor=[("active", accent_color), ("!active", border_color)],
    )
    style.configure(
        "Stock.Treeview",
        background=field_color,
        fieldbackground=field_color,
        foreground=text_color,
        bordercolor=border_color,
        rowheight=30,
        font=("Segoe UI", 9),
    )
    style.configure(
        "Stock.Treeview.Heading",
        background=card_color,
        foreground=text_color,
        relief="flat",
        font=("Segoe UI", 9, "bold"),
    )
    style.configure(
        "Stock.Horizontal.TProgressbar",
        background=accent_color,
        troughcolor=field_color,
        bordercolor=border_color,
        lightcolor=accent_color,
        darkcolor=accent_color,
    )
    style.map(
        "Stock.Treeview",
        background=[("selected", accent_color)],
        foreground=[("selected", background_color)],
    )
    if is_compact:
        style.configure("Title.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("BrandName.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("BrandVersion.TLabel", font=("Segoe UI", 8.5))
        style.configure("Copyright.TLabel", font=("Segoe UI", 8))
        style.configure("Description.TLabel", font=("Segoe UI", 8.5))
        style.configure("Field.TLabel", font=("Segoe UI", 8.5))
        style.configure("Section.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("ResultCaption.TLabel", font=("Segoe UI", 8.5))
        style.configure("Result.TLabel", font=("Segoe UI", 20, "bold"))
        style.configure("HomeTotal.TLabel", font=("Segoe UI", 13, "bold"))
        style.configure("TEntry", padding=(6, 5))
        style.configure("TCombobox", padding=(6, 5))
        style.configure("Action.TButton", font=("Segoe UI", 9, "bold"), padding=(10, 7))
        style.configure("Payout.TButton", font=("Segoe UI", 9, "bold"), padding=(9, 7))
        style.configure("HeaderAction.TButton", font=("Segoe UI", 9, "bold"), padding=(7, 4))
        style.configure("Secondary.TButton", font=("Segoe UI", 9), padding=(9, 6))
        style.configure("Navigation.TButton", font=("Segoe UI", 9), padding=(9, 6))
        style.configure("Settings.TButton", font=("Segoe UI Symbol", 10), padding=(5, 4))
        style.configure("SectionToggle.TButton", font=("Segoe UI", 9), padding=(7, 5))
        style.configure("Menu.TButton", font=("Segoe UI", 9, "bold"), padding=(12, 11))
        style.configure("StockMenu.TButton", font=("Segoe UI", 9, "bold"), padding=(7, 7))
        style.configure("Stock.Treeview", rowheight=24, font=("Segoe UI", 8.5))
        style.configure("Stock.Treeview.Heading", font=("Segoe UI", 8.5, "bold"))
    root.option_add("*TCombobox*Listbox.background", field_color)
    root.option_add("*TCombobox*Listbox.foreground", text_color)
    root.option_add("*TCombobox*Listbox.selectBackground", accent_color)
    root.option_add("*TCombobox*Listbox.selectForeground", background_color)
    root.option_add("*TCombobox*Listbox.highlightColor", accent_color)

    layout = ttk.Frame(root, style="App.TFrame")
    layout.pack(fill="both", expand=True)
    app_shell_padding = (20, 14) if is_compact else (32, 25)
    app_shell = ttk.Frame(layout, style="App.TFrame", padding=app_shell_padding)
    app_shell.pack(side="left", fill="both", expand=True)
    stock_panel = ttk.Frame(
        layout,
        style="App.TFrame",
        padding=(16, 20),
        width=580,
    )
    stock_panel.pack_propagate(False)
    outgoing_panel = ttk.Frame(
        layout,
        style="App.TFrame",
        padding=(16, 20),
        width=390,
    )
    outgoing_panel.pack_propagate(False)
    money_calculator_panel = ttk.Frame(
        layout,
        style="App.TFrame",
        padding=(16, 20),
        width=390,
    )
    money_calculator_panel.pack_propagate(False)
    evening_report_panel = ttk.Frame(
        layout,
        style="App.TFrame",
        padding=(16, 20),
        width=520,
    )
    evening_report_panel.pack_propagate(False)

    logo_error = ""
    try:
        logo_image = load_brand_logo()
    except (OSError, ValueError) as error:
        logo_image = None
        logo_error = f"Не удалось загрузить логотип KINGSTORE: {error}"
    root.logo_image = logo_image

    header = ttk.Frame(app_shell, style="App.TFrame")
    header.pack(fill="x", pady=(0, 7))
    if logo_image is not None:
        ttk.Label(
            header,
            image=logo_image,
            style="Logo.TLabel",
        ).pack(side="left")
    branding = ttk.Frame(header, style="App.TFrame")
    branding.pack(side="left", fill="y", padx=(10, 0))
    ttk.Label(
        branding,
        text="KS-MS",
        style="BrandName.TLabel",
    ).pack(side="left", anchor="center")
    ttk.Label(
        branding,
        text=f"(ver{APP_VERSION})",
        style="BrandVersion.TLabel",
    ).pack(side="left", anchor="center", padx=(4, 0))

    if is_compact:
        work_canvas = tk.Canvas(
            app_shell,
            background=card_color,
            borderwidth=0,
            highlightthickness=0,
        )
        work_scrollbar = ttk.Scrollbar(
            app_shell,
            orient="vertical",
            command=work_canvas.yview,
        )
        work_canvas.configure(yscrollcommand=work_scrollbar.set)
        work_scrollbar.pack(side="right", fill="y")
        work_canvas.pack(side="left", fill="both", expand=True)
        work_area = ttk.Frame(work_canvas, style="App.TFrame")
        work_window = work_canvas.create_window(
            (0, 0),
            window=work_area,
            anchor="nw",
        )

        def sync_work_scrollregion(_event=None):
            work_canvas.configure(scrollregion=work_canvas.bbox("all"))

        def sync_work_width(event):
            work_canvas.itemconfigure(work_window, width=event.width)

        def on_compact_mousewheel(event):
            work_canvas.yview_scroll(
                -1 if event.delta > 0 else 1,
                "units",
            )
            return "break"

        work_area.bind("<Configure>", sync_work_scrollregion)
        work_canvas.bind("<Configure>", sync_work_width)
        work_canvas.bind("<MouseWheel>", on_compact_mousewheel)
        work_area.bind("<MouseWheel>", on_compact_mousewheel)
    else:
        work_area = app_shell

    selected_city = tk.StringVar(root, value=STORE_PLACEHOLDER)
    selected_employee = tk.StringVar(root, value=EMPLOYEE_PLACEHOLDER)
    employee_meta_by_name = {}

    def create_nav_bar(parent, back_command, text="← Назад"):
        nav_bar = ttk.Frame(parent, style="App.TFrame")
        button = ttk.Button(
            nav_bar,
            text=text,
            style="Navigation.TButton",
            command=back_command,
            cursor="hand2",
        )
        button.pack(anchor="w")
        return nav_bar

    def require_selected_city():
        if selected_city.get() != STORE_PLACEHOLDER:
            return True
        messagebox.showwarning(
            "Магазин не выбран",
            "Сначала выберите магазин в верхнем меню",
            parent=root,
        )
        city_combo.focus_set()
        return False

    def require_selected_employee():
        employee_meta = employee_meta_by_name.get(selected_employee.get())
        if isinstance(employee_meta, dict) and reference_href(employee_meta):
            return employee_meta
        messagebox.showwarning(
            "Сотрудник не выбран",
            "Сначала выберите сотрудника в верхнем меню",
            parent=root,
        )
        employee_combo.focus_set()
        return None

    home_screen = ttk.Frame(work_area, style="App.TFrame")
    cash_screen = ttk.Frame(work_area, style="App.TFrame")
    warehouse_screen = ttk.Frame(work_area, style="App.TFrame")
    admin_screen = ttk.Frame(work_area, style="App.TFrame")
    transfer_screen = ttk.Frame(work_area, style="App.TFrame")
    current_screen = {"value": home_screen}
    active_navigation_panel = {"value": None}

    home_total_var = tk.StringVar(value="—")
    total_card = ttk.Frame(
        home_screen,
        style="App.TFrame",
        padding=(14, 10),
    )
    total_card.configure(width=280, height=88)
    total_card.pack_propagate(False)
    total_card.pack(anchor="e", pady=(5, 28))
    ttk.Label(
        total_card,
        text="Итого наличных",
        style="ResultCaption.TLabel",
    ).pack(anchor="e")
    ttk.Label(
        total_card,
        textvariable=home_total_var,
        style="HomeTotal.TLabel",
        width=24,
        anchor="e",
        wraplength=0,
    ).pack(anchor="e")

    menu_frame = ttk.Frame(home_screen, style="App.TFrame")
    menu_frame.pack(fill="x", expand=True, pady=(18, 30))
    menu_frame.columnconfigure(0, weight=1)

    content = ttk.Frame(cash_screen, style="App.TFrame")
    content.pack(fill="both", expand=True)
    cash_header = ttk.Frame(content, style="App.TFrame")
    cash_header.pack(fill="x", pady=(0, 12))

    ttk.Label(
        content,
        text="Загрузите наличные данные из МойСклад и введите остаток",
        style="Description.TLabel",
        wraplength=480,
    ).pack(anchor="w", pady=(4, 17))

    def update_navigation_visibility():
        if (
            current_screen["value"] is home_screen
            and active_navigation_panel["value"] is None
        ):
            navigation_bar.pack_forget()
            return
        navigation_bar.pack(
            fill="x",
            before=current_screen["value"],
            pady=(0, 12),
        )

    def show_screen(screen):
        for screen_frame in (
            home_screen,
            cash_screen,
            warehouse_screen,
            admin_screen,
            transfer_screen,
        ):
            screen_frame.pack_forget()
        screen.pack(fill="both", expand=True)
        current_screen["value"] = screen
        update_navigation_visibility()
        resize_main_window()
        if (
            screen is cash_screen
            and selected_city.get() != STORE_PLACEHOLDER
            and loaded_city["value"] != selected_city.get()
            and load_button["state"] != "disabled"
        ):
            begin_data_load()

    def return_home():
        show_screen(home_screen)

    navigation_bar = create_nav_bar(
        work_area,
        back_command=lambda: navigate_back(),
    )
    ttk.Label(
        warehouse_screen,
        text="Товарные остатки",
        style="Title.TLabel",
    ).pack(anchor="w", pady=(10, 22))
    ttk.Label(
        warehouse_screen,
        text="Выберите складской отчет",
        style="Description.TLabel",
    ).pack(anchor="w", pady=(0, 10))
    stock_reports_frame = ttk.Frame(warehouse_screen, style="App.TFrame")
    stock_reports_frame.pack(fill="x", pady=(0, 12))
    stock_reports_frame.columnconfigure(0, weight=1, uniform="stock-report")
    stock_reports_frame.columnconfigure(1, weight=1, uniform="stock-report")
    for index, (report_name, group_names) in enumerate(STOCK_REPORTS):
        row, column = divmod(index, 2)
        column_span = 2 if index == len(STOCK_REPORTS) - 1 and column == 0 else 1
        ttk.Button(
            stock_reports_frame,
            text=report_name,
            style="StockMenu.TButton",
            command=lambda name=report_name, groups=group_names: (
                open_stock_report(name, groups)
            ),
            cursor="hand2",
        ).grid(
            row=row,
            column=column,
            columnspan=column_span,
            sticky="ew",
            padx=(0, 5) if column == 0 and column_span == 1 else (
                (5, 0) if column == 1 else 0
            ),
            pady=5,
        )
    ttk.Label(
        admin_screen,
        text="Администраторские операции",
        style="Title.TLabel",
    ).pack(anchor="w", pady=(10, 22))
    ttk.Label(
        admin_screen,
        text="Управление финансовыми документами",
        style="Description.TLabel",
    ).pack(anchor="w", pady=(0, 10))
    ttk.Button(
        admin_screen,
        text="Списание (Исх.платеж)",
        style="StockMenu.TButton",
        command=lambda: open_outgoing_panel(),
        cursor="hand2",
    ).pack(fill="x", pady=(0, 12))
    ttk.Button(
        admin_screen,
        text="Перемещение ДС",
        style="StockMenu.TButton",
        command=lambda: open_money_transfer_screen(),
        cursor="hand2",
    ).pack(fill="x", pady=(0, 12))

    transfer_title = ttk.Label(
        transfer_screen,
        text="Перемещение ДС",
        style="Title.TLabel",
    )
    transfer_title.pack(anchor="w", pady=(10, 12))
    ttk.Label(
        transfer_screen,
        text="Получатель: ИП Чаплиев Артем Валерьевич, счёт «Наличка ОФИС».",
        style="Description.TLabel",
        wraplength=640,
    ).pack(anchor="w", pady=(0, 18))
    transfer_form = ttk.Frame(
        transfer_screen,
        style="App.TFrame",
        padding=(18, 16),
    )
    transfer_form.pack(fill="x", anchor="n")
    transfer_form.columnconfigure(0, weight=1)
    transfer_source_var = tk.StringVar()
    transfer_author_var = tk.StringVar()
    transfer_status_var = tk.StringVar(value="Загрузите справочники.")
    transfer_source_options = {}
    transfer_author_options = {}

    ttk.Label(
        transfer_form,
        text="Откуда (Филиал / Организация):",
        style="Field.TLabel",
    ).grid(row=0, column=0, sticky="w")
    transfer_source_combo = ttk.Combobox(
        transfer_form,
        textvariable=transfer_source_var,
        state="disabled",
    )
    transfer_source_combo.grid(row=1, column=0, sticky="ew", pady=(4, 12))

    ttk.Label(
        transfer_form,
        text="Автор (Сотрудник):",
        style="Field.TLabel",
    ).grid(row=2, column=0, sticky="w")
    transfer_author_combo = ttk.Combobox(
        transfer_form,
        textvariable=transfer_author_var,
        state="disabled",
    )
    transfer_author_combo.grid(row=3, column=0, sticky="ew", pady=(4, 12))

    ttk.Label(
        transfer_form,
        text="Сумма (руб.):",
        style="Field.TLabel",
    ).grid(row=4, column=0, sticky="w")
    transfer_amount_entry = ttk.Entry(transfer_form)
    transfer_amount_entry.grid(row=5, column=0, sticky="ew", pady=(4, 12))

    ttk.Label(
        transfer_form,
        text="Комментарий:",
        style="Field.TLabel",
    ).grid(row=6, column=0, sticky="w")
    transfer_comment_entry = ttk.Entry(transfer_form)
    transfer_comment_entry.insert(0, "перемещение ДС ")
    transfer_comment_entry.grid(row=7, column=0, sticky="ew", pady=(4, 14))

    transfer_status_label = ttk.Label(
        transfer_form,
        textvariable=transfer_status_var,
        style="Description.TLabel",
        wraplength=600,
        justify="left",
    )
    transfer_status_label.grid(row=8, column=0, sticky="w", pady=(0, 10))
    transfer_progress = ttk.Progressbar(
        transfer_form,
        mode="indeterminate",
        style="Stock.Horizontal.TProgressbar",
    )
    transfer_progress.grid(row=9, column=0, sticky="ew", pady=(0, 10))
    transfer_progress.grid_remove()
    transfer_submit_button = ttk.Button(
        transfer_form,
        text="Провести перемещение",
        style="Action.TButton",
        command=lambda: begin_money_transfer(),
        state="disabled",
    )
    transfer_submit_button.grid(row=10, column=0, sticky="ew")
    stock_panel_header = ttk.Frame(stock_panel, style="App.TFrame")
    stock_panel_header.pack(fill="x", pady=(0, 12))
    stock_panel_title_label = ttk.Label(
        stock_panel_header,
        text=f"Остатки: iPhone 18ой серии ({selected_city.get()})",
        style="Section.TLabel",
        wraplength=285,
    )
    stock_panel_title_label.pack(side="left", fill="x", expand=True)
    ttk.Button(
        stock_panel_header,
        text="✕",
        style="Settings.TButton",
        width=3,
        command=lambda: close_iphone_stock_panel(),
        cursor="hand2",
    ).pack(side="right", padx=(8, 0))

    evening_report_header = ttk.Frame(
        evening_report_panel,
        style="App.TFrame",
    )
    evening_report_header.pack(fill="x", pady=(0, 12))
    ttk.Label(
        evening_report_header,
        text="Вечерняя выгрузка отчёта",
        style="Section.TLabel",
        wraplength=420,
    ).pack(side="left", fill="x", expand=True)
    ttk.Button(
        evening_report_header,
        text="✕",
        style="Settings.TButton",
        width=3,
        command=lambda: close_evening_report_panel(),
        cursor="hand2",
    ).pack(side="right", padx=(8, 0))
    evening_report_controls = ttk.Frame(
        evening_report_panel,
        style="App.TFrame",
    )
    evening_report_controls.pack(fill="x", pady=(0, 8))
    show_author_var = tk.BooleanVar(root, value=False)
    ttk.Checkbutton(
        evening_report_controls,
        text="Указывать автора",
        variable=show_author_var,
        command=lambda: refresh_evening_report_display(),
    ).pack(anchor="w")
    evening_report_status = tk.StringVar(
        value="Выберите магазин и нажмите кнопку выгрузки."
    )
    ttk.Label(
        evening_report_panel,
        textvariable=evening_report_status,
        style="Description.TLabel",
        wraplength=470,
        justify="left",
    ).pack(fill="x", pady=(0, 8))
    evening_report_progress = ttk.Progressbar(
        evening_report_panel,
        mode="indeterminate",
        style="Stock.Horizontal.TProgressbar",
    )
    evening_report_progress.pack(fill="x", pady=(0, 8))
    evening_report_text_frame = ttk.Frame(
        evening_report_panel,
        style="App.TFrame",
    )
    evening_report_text_frame.pack(fill="both", expand=True, pady=(0, 10))
    evening_report_text = tk.Text(
        evening_report_text_frame,
        wrap="word",
        font=("Segoe UI", 9),
        background=field_color,
        foreground=text_color,
        insertbackground=text_color,
        relief="flat",
        padx=10,
        pady=10,
        undo=False,
    )
    evening_report_scrollbar = ttk.Scrollbar(
        evening_report_text_frame,
        orient="vertical",
        command=evening_report_text.yview,
    )
    evening_report_text.configure(
        yscrollcommand=evening_report_scrollbar.set,
        state="disabled",
    )
    evening_report_text.pack(side="left", fill="both", expand=True)
    evening_report_scrollbar.pack(side="right", fill="y")
    evening_report_copy_button = ttk.Button(
        evening_report_panel,
        text="Скопировать отчёт",
        style="Action.TButton",
        command=lambda: copy_evening_report(),
        state="disabled",
        cursor="hand2",
    )
    evening_report_copy_button.pack(fill="x", pady=(0, 4))

    stock_controls = ttk.Frame(stock_panel, style="App.TFrame")
    stock_controls.pack(fill="x", pady=(0, 8))
    stock_status_var = tk.StringVar(value="Нажмите «Обновить», чтобы загрузить остатки.")
    stock_status_label = ttk.Label(
        stock_controls,
        textvariable=stock_status_var,
        style="Description.TLabel",
        wraplength=340,
        justify="left",
    )
    stock_status_label.pack(side="left", fill="x", expand=True)
    stock_controls.bind(
        "<Configure>",
        lambda event: stock_status_label.configure(
            wraplength=max(200, event.width - 8)
        ),
    )
    stock_progress = ttk.Progressbar(
        stock_panel,
        mode="indeterminate",
        style="Stock.Horizontal.TProgressbar",
    )
    stock_progress.pack(fill="x", pady=(0, 8))
    stock_refresh_button = ttk.Button(
        stock_panel,
        text="Обновить",
        style="Action.TButton",
        command=lambda: load_stock_report(),
        cursor="hand2",
    )
    stock_refresh_button.pack(fill="x", pady=(0, 10))
    stock_tree_frame = ttk.Frame(stock_panel, style="App.TFrame")
    stock_tree_frame.pack(fill="both", expand=True)
    stock_tree = ttk.Treeview(
        stock_tree_frame,
        columns=("name", "cost", "stock"),
        show="headings",
        style="Stock.Treeview",
        height=15,
    )
    stock_tree.heading("name", text="Наименование", anchor="w")
    stock_tree.heading("cost", text="Себестоимость", anchor="e")
    stock_tree.heading("stock", text="Остаток (шт.)", anchor="e")
    stock_tree.column("name", anchor="w", width=280, stretch=True)
    stock_tree.column(
        "cost",
        anchor="e",
        width=0,
        minwidth=0,
        stretch=False,
    )
    stock_tree.column("stock", anchor="e", width=85, stretch=False)
    stock_scrollbar = ttk.Scrollbar(
        stock_tree_frame,
        orient="vertical",
        command=stock_tree.yview,
    )
    stock_tree.configure(yscrollcommand=stock_scrollbar.set)
    stock_tree.pack(side="left", fill="both", expand=True)
    stock_scrollbar.pack(side="right", fill="y")

    outgoing_panel_header = ttk.Frame(outgoing_panel, style="App.TFrame")
    outgoing_panel_header.pack(fill="x", pady=(0, 12))
    outgoing_panel_title_label = ttk.Label(
        outgoing_panel_header,
        text=f"Исходящий платёж ({selected_city.get()})",
        style="Section.TLabel",
        wraplength=285,
    )
    outgoing_panel_title_label.pack(side="left", fill="x", expand=True)
    ttk.Button(
        outgoing_panel_header,
        text="✕",
        style="Settings.TButton",
        width=3,
        command=lambda: close_outgoing_panel(),
        cursor="hand2",
    ).pack(side="right", padx=(8, 0))

    outgoing_status_var = tk.StringVar(
        value="Выберите статью расходов и укажите сумму."
    )
    ttk.Label(
        outgoing_panel,
        textvariable=outgoing_status_var,
        style="Description.TLabel",
        wraplength=340,
        justify="left",
    ).pack(fill="x", pady=(0, 10))
    outgoing_progress = ttk.Progressbar(
        outgoing_panel,
        mode="indeterminate",
        style="Stock.Horizontal.TProgressbar",
    )
    outgoing_progress.pack(fill="x", pady=(0, 10))

    ttk.Label(
        outgoing_panel,
        text="Статья расходов",
        style="Field.TLabel",
    ).pack(anchor="w")
    outgoing_expense_combo = ttk.Combobox(
        outgoing_panel,
        state="readonly",
        style="TCombobox",
    )
    outgoing_expense_combo.pack(fill="x", pady=(4, 12))

    ttk.Label(
        outgoing_panel,
        text="Сумма платежа (руб.)",
        style="Field.TLabel",
    ).pack(anchor="w")
    outgoing_amount_entry = ttk.Entry(outgoing_panel)
    outgoing_amount_entry.pack(fill="x", pady=(4, 12))

    ttk.Label(
        outgoing_panel,
        text="Комментарий",
        style="Field.TLabel",
    ).pack(anchor="w")
    outgoing_comment_entry = ttk.Entry(outgoing_panel)
    outgoing_comment_entry.pack(fill="x", pady=(4, 12))

    outgoing_submit_button = ttk.Button(
        outgoing_panel,
        text="Провести списание",
        style="Action.TButton",
        command=lambda: begin_outgoing_payment(),
        state="disabled",
        cursor="hand2",
    )
    outgoing_submit_button.pack(fill="x", pady=(8, 10))

    money_calculator_panel_header = ttk.Frame(
        money_calculator_panel,
        style="App.TFrame",
    )
    money_calculator_panel_header.pack(fill="x", pady=(0, 12))
    ttk.Label(
        money_calculator_panel_header,
        text="Денежный калькулятор",
        style="Section.TLabel",
    ).pack(side="left", fill="x", expand=True)
    ttk.Button(
        money_calculator_panel_header,
        text="✕",
        style="Settings.TButton",
        width=3,
        command=lambda: close_money_calculator_panel(),
        cursor="hand2",
    ).pack(side="right", padx=(8, 0))

    denomination_entries = []
    denomination_line_totals = []
    denomination_rows = ttk.Frame(
        money_calculator_panel,
        style="App.TFrame",
    )
    denomination_rows.pack(fill="x", expand=True)
    denomination_rows.columnconfigure(1, weight=1)

    def validate_denomination_quantity(proposed_value):
        return (
            not proposed_value
            or proposed_value.isascii() and proposed_value.isdigit()
        )

    denomination_validation = (
        root.register(validate_denomination_quantity),
        "%P",
    )
    for row_index, denomination in enumerate(CASH_DENOMINATIONS):
        ttk.Label(
            denomination_rows,
            text=f"{denomination} ₽ :",
            style="Field.TLabel",
            width=11,
        ).grid(row=row_index, column=0, sticky="w", pady=4)
        count_entry = ttk.Entry(
            denomination_rows,
            justify="center",
            width=8,
            validate="key",
            validatecommand=denomination_validation,
        )
        count_entry.grid(
            row=row_index,
            column=1,
            sticky="ew",
            padx=(8, 10),
            pady=4,
        )
        line_total = tk.StringVar(value="= 0 ₽")
        denomination_line_totals.append(line_total)
        ttk.Label(
            denomination_rows,
            textvariable=line_total,
            style="Description.TLabel",
            width=13,
            anchor="e",
        ).grid(row=row_index, column=2, sticky="e", pady=4)
        count_entry.bind(
            "<KeyRelease>",
            lambda _event: update_denomination_totals(),
        )
        denomination_entries.append(count_entry)

    ttk.Separator(money_calculator_panel).pack(fill="x", pady=(12, 10))
    denomination_total_var = tk.StringVar(value="Итого: 0 ₽")
    ttk.Label(
        money_calculator_panel,
        textvariable=denomination_total_var,
        style="Result.TLabel",
        anchor="center",
        wraplength=0,
    ).pack(fill="x", pady=(0, 12))
    ttk.Button(
        money_calculator_panel,
        text="Очистить",
        style="Secondary.TButton",
        command=lambda: clear_denomination_fields(),
        cursor="hand2",
    ).pack(fill="x", padx=4, pady=(0, 4))

    ttk.Button(
        menu_frame,
        text="Наличные в кассе",
        style="Menu.TButton",
        command=lambda: show_screen(cash_screen),
        cursor="hand2",
    ).grid(row=0, column=0, sticky="ew", pady=(0, 12))
    ttk.Button(
        menu_frame,
        text="Товарные остатки",
        style="Menu.TButton",
        command=lambda: show_screen(warehouse_screen),
        cursor="hand2",
    ).grid(row=1, column=0, sticky="ew", pady=(0, 12))
    ttk.Button(
        menu_frame,
        text="Администраторские операции",
        style="Menu.TButton",
        command=lambda: show_screen(admin_screen),
        cursor="hand2",
    ).grid(row=2, column=0, sticky="ew")
    evening_report_button = ttk.Button(
        menu_frame,
        text="Вечерняя выгрузка отчёта",
        style="Menu.TButton",
        command=lambda: begin_evening_report(),
        cursor="hand2",
    )
    evening_report_button.grid(
        row=3,
        column=0,
        sticky="ew",
        pady=(12, 0),
    )
    home_footer = ttk.Frame(home_screen, style="App.TFrame")
    home_footer.pack(fill="x", pady=(0, 4))
    ttk.Label(
        home_footer,
        text="© RashDevilson",
        style="Copyright.TLabel",
    ).pack(side="left", anchor="s")
    ttk.Button(
        home_footer,
        text="☕ Поддержать автора",
        style="Secondary.TButton",
        command=lambda: open_donation_window(),
        cursor="hand2",
    ).pack(side="right")

    def open_donation_window():
        """Показывает реквизиты для добровольной поддержки автора."""
        donation_window = tk.Toplevel(root)
        donation_window.title("Поддержать разработку KS-MS")
        try:
            donation_window.iconbitmap(resource_path("app.ico"))
        except (OSError, tk.TclError):
            pass
        donation_window.configure(background=background_color)
        donation_window.resizable(False, False)
        donation_window.transient(root)

        donation_content = ttk.Frame(
            donation_window,
            style="App.TFrame",
            padding=(24, 20),
        )
        donation_content.pack(fill="both", expand=True)
        ttk.Label(
            donation_content,
            text="Поддержать разработку KS-MS",
            style="Section.TLabel",
            font=("Segoe UI", 14, "bold"),
        ).pack(anchor="center", pady=(0, 10))
        ttk.Label(
            donation_content,
            text=(
                "Если программа экономит вам время и упрощает работу с кассой, "
                "вы можете поблагодарить автора по СБП:"
            ),
            style="Description.TLabel",
            wraplength=360,
            justify="center",
        ).pack(fill="x", pady=(0, 14))

        try:
            with Image.open(resource_path("donate_qr.png")) as source_image:
                qr_image = source_image.convert("RGB").resize(
                    (220, 220),
                    Image.Resampling.NEAREST,
                )
            qr_photo = ImageTk.PhotoImage(qr_image)
        except (OSError, ValueError):
            qr_photo = None
        if qr_photo is not None:
            qr_background = tk.Frame(
                donation_content,
                background="white",
                padx=8,
                pady=8,
            )
            qr_background.pack(pady=(0, 12))
            ttk.Label(
                qr_background,
                image=qr_photo,
                background="white",
            ).pack()
            donation_window.donate_qr_image = qr_photo

        ttk.Label(
            donation_content,
            text=f"{DONATE_PHONE} — {DONATE_BANK}",
            style="Field.TLabel",
            font=("Segoe UI", 10, "bold"),
        ).pack(pady=(0, 10))

        copy_button = ttk.Button(
            donation_content,
            text="📋 Скопировать номер",
            style="Secondary.TButton",
        )

        def copy_donation_phone():
            try:
                donation_window.clipboard_clear()
                donation_window.clipboard_append("+79064041047")
                donation_window.update_idletasks()
            except tk.TclError as error:
                messagebox.showerror(
                    "Ошибка буфера обмена",
                    f"Не удалось скопировать номер: {error}",
                    parent=donation_window,
                )
                return
            copy_button.configure(text="✅ Номер скопирован!")

        copy_button.configure(command=copy_donation_phone)
        copy_button.pack(fill="x", pady=(0, 8))

        def open_donation_link():
            try:
                opened = webbrowser.open(DONATE_URL, new=2)
            except (OSError, webbrowser.Error) as error:
                messagebox.showerror(
                    "Не удалось открыть ссылку",
                    f"Не удалось открыть ссылку СБП: {error}",
                    parent=donation_window,
                )
                return
            if not opened:
                messagebox.showerror(
                    "Не удалось открыть ссылку",
                    "Браузер не смог открыть ссылку СБП.",
                    parent=donation_window,
                )

        ttk.Button(
            donation_content,
            text="🌐 Открыть ссылку СБП",
            style="Secondary.TButton",
            command=open_donation_link,
        ).pack(fill="x")
        ttk.Label(
            donation_content,
            text="© RashDevilson",
            style="Copyright.TLabel",
        ).pack(pady=(13, 8))
        ttk.Button(
            donation_content,
            text="Закрыть",
            style="Secondary.TButton",
            command=donation_window.destroy,
        ).pack(fill="x")

        donation_window.update_idletasks()
        window_width = donation_window.winfo_reqwidth()
        window_height = donation_window.winfo_reqheight()
        position_x = root.winfo_rootx() + (
            root.winfo_width() - window_width
        ) // 2
        position_y = root.winfo_rooty() + (
            root.winfo_height() - window_height
        ) // 2
        donation_window.geometry(
            f"{window_width}x{window_height}+{position_x}+{position_y}"
        )
        donation_window.grab_set()

    def set_status(message, color=muted_color):
        status_label.config(text=message, foreground=color)

    # Токен хранится в памяти, чтобы запросы главного окна не зависели от диалога.
    api_token = ""

    def open_settings():
        """Открывает модальное окно для управления токеном МойСклад."""
        settings_window = tk.Toplevel(root)
        settings_window.title("Настройки подключения")
        try:
            settings_window.iconbitmap(resource_path("app.ico"))
        except (OSError, tk.TclError) as error:
            set_status(f"Не удалось загрузить иконку настроек: {error}", error_color)
        settings_window.configure(background=background_color)
        settings_window.resizable(False, False)
        settings_window.transient(root)
        settings_window.grab_set()

        settings_content = ttk.Frame(
            settings_window,
            style="App.TFrame",
            padding=(32, 25),
        )
        settings_content.pack(fill="both", expand=True)
        create_nav_bar(
            settings_content,
            back_command=settings_window.destroy,
        ).pack(fill="x", pady=(0, 12))
        ttk.Label(
            settings_content,
            text="Подключение к МойСклад",
            style="Section.TLabel",
        ).pack(anchor="w", pady=(0, 8))
        token_entry = ttk.Entry(
            settings_content,
            font=("Segoe UI", 10),
            show="*",
        )
        token_entry.pack(fill="x", ipady=5)
        token_entry.insert(0, api_token)
        ttk.Label(
            settings_content,
            text="Токен хранится локально в файле config.json.",
            style="Description.TLabel",
        ).pack(anchor="w", pady=(7, 13))

        def save_token_from_settings():
            nonlocal api_token
            token = token_entry.get().strip()
            if not token:
                messagebox.showwarning(
                    "Не указан токен",
                    "Введите API-токен МойСклад.",
                    parent=settings_window,
                )
                token_entry.focus_set()
                return
            try:
                save_settings(token)
            except (OSError, ValueError, json.JSONDecodeError) as error:
                set_status(f"Не удалось сохранить настройки: {error}", error_color)
                messagebox.showerror(
                    "Ошибка настроек",
                    f"Не удалось сохранить настройки: {error}",
                    parent=settings_window,
                )
                return

            api_token = token
            load_employee_list(token)
            settings_window.destroy()
            set_status("Настройки сохранены. Обновление данных...", success_color)
            begin_data_load()

        ttk.Button(
            settings_content,
            text="Сохранить",
            style="Action.TButton",
            command=save_token_from_settings,
            cursor="hand2",
        ).pack(fill="x")
        token_entry.bind(
            "<Return>",
            lambda _event: save_token_from_settings(),
        )
        settings_window.update_idletasks()
        window_width = max(390, settings_window.winfo_reqwidth())
        window_height = settings_window.winfo_reqheight()
        position_x = root.winfo_rootx() + (root.winfo_width() - window_width) // 2
        position_y = root.winfo_rooty() + (root.winfo_height() - window_height) // 2
        settings_window.geometry(
            f"{window_width}x{window_height}+{position_x}+{position_y}"
        )
        token_entry.focus_set()

    settings_button = ttk.Button(
        header,
        text="⚙",
        style="Settings.TButton",
        width=3,
        command=open_settings,
        cursor="hand2",
    )
    settings_button.pack(side="right", padx=(8, 0))

    city_controls = ttk.Frame(
        header,
        style="App.TFrame",
        width=320,
        height=76,
    )
    city_controls.pack(side="right", padx=(8, 0))
    city_controls.pack_propagate(False)
    city_controls.columnconfigure(1, weight=1)
    ttk.Label(
        city_controls,
        text="Город:",
        style="Field.TLabel",
        width=12,
        anchor="e",
    ).grid(row=0, column=0, sticky="ew", padx=(0, 8), pady=(0, 4))
    city_combo = ttk.Combobox(
        city_controls,
        textvariable=selected_city,
        values=CITIES,
        state="readonly",
        width=24,
        font=("Segoe UI", 9),
    )
    city_combo.grid(row=0, column=1, sticky="ew", pady=(0, 4))
    ttk.Label(
        city_controls,
        text="Сотрудник:",
        style="Field.TLabel",
        width=12,
        anchor="e",
    ).grid(row=1, column=0, sticky="ew", padx=(0, 8))
    employee_combo = ttk.Combobox(
        city_controls,
        textvariable=selected_employee,
        values=(),
        state="readonly",
        width=24,
        font=("Segoe UI", 9),
    )
    employee_combo.set(EMPLOYEE_PLACEHOLDER)
    employee_combo.grid(row=1, column=1, sticky="ew")

    load_button = ttk.Button(
        header,
        text="Обновить данные",
        style="HeaderAction.TButton",
        command=lambda: begin_data_load(),
        cursor="hand2",
    )
    load_button.pack(side="right", padx=(8, 0))

    def save_selected_income_item():
        """Сохраняет выбранную статью, не затрагивая остальные настройки."""
        selected_name = income_item_combo.get().strip()
        if not selected_name:
            raise ValueError("Выберите статью дохода.")
        config = load_config()
        config["last_income_item"] = selected_name
        save_config(config)

    ttk.Label(
        content,
        text="Наличные в кассе",
        style="Title.TLabel",
    ).pack(anchor="w", pady=(8, 12))

    income_item_row = ttk.Frame(content, style="App.TFrame")
    income_item_row.pack(fill="x", pady=(0, 9))
    ttk.Label(
        income_item_row,
        text="Статья дохода:",
        style="Field.TLabel",
        width=38,
    ).pack(side="left")
    income_item_combo = ttk.Combobox(
        income_item_row,
        values=(DEFAULT_INCOME_ITEM_NAME,),
        state="readonly",
        font=("Segoe UI", 10),
    )
    income_item_combo.set(DEFAULT_INCOME_ITEM_NAME)
    income_item_combo.pack(side="right", fill="x", expand=True, ipady=4)

    entries = []
    field_definitions = (
        ("Наличные Веб", "cash_balance"),
        ("Наличные Пр.Касса", "cash_sales"),
        ("Инкассировано", "remaining"),
    )
    remaining_row = None
    results_separator = None
    remaining_section_open = {"value": False}

    def resize_main_window():
        """Сохраняет пользовательский размер, не допуская обрезки интерфейса."""
        root.update_idletasks()
        minimum_width = 860 if is_compact else 720
        if active_navigation_panel["value"] is not None:
            minimum_width = 860 if is_compact else 746
        minimum_height = 580 if is_compact else MIN_WINDOW_HEIGHT
        root.minsize(minimum_width, minimum_height)
        window_width = max(
            minimum_width,
            root.winfo_width(),
        )
        window_height = max(
            minimum_height,
            root.winfo_height(),
            root.winfo_reqheight(),
        )
        window_x = root.winfo_x()
        window_y = root.winfo_y()
        root.geometry(
            f"{window_width}x{window_height}+{window_x}+{window_y}"
        )

    def toggle_remaining_section():
        if remaining_section_open["value"]:
            remaining_row.pack_forget()
            remaining_section_open["value"] = False
            remaining_toggle.config(text="▶ Инкассировано")
        else:
            remaining_row.pack(
                fill="x",
                pady=5,
                before=results_separator,
            )
            remaining_section_open["value"] = True
            remaining_toggle.config(text="▼ Инкассировано")
        resize_main_window()

    remaining_toggle = None
    for index, (label_text, _field_name) in enumerate(field_definitions):
        if index == 2:
            remaining_toggle = ttk.Button(
                content,
                text="▶ Инкассировано",
                style="SectionToggle.TButton",
                command=toggle_remaining_section,
                cursor="hand2",
            )
            remaining_toggle.pack(fill="x", pady=(10, 3))
            row = ttk.Frame(content, style="App.TFrame")
            remaining_row = row
        else:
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

    # Скрываем только контейнер поля: само Entry и его значение сохраняются.
    results_separator = ttk.Separator(content)
    results_separator.pack(fill="x", pady=(16, 13))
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
        width=28,
        wraplength=0,
        padding=(8, 5),
    )
    result_label.pack(fill="x", pady=(3, 0))

    error_label = tk.Label(
        content,
        text="",
        background=card_color,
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
            home_total_var.set("—")
            error_label.config(text=str(error))
            refresh_payout_button_state()
            return "break"

        result = cash_balance + cash_sales - remaining
        formatted_result = format_total_amount(result)
        result_label.config(text=formatted_result)
        home_total_var.set(formatted_result)
        refresh_payout_button_state()
        return "break"

    def format_integer_amount(amount):
        return f"{amount:,}".replace(",", " ")

    def update_denomination_totals():
        total = 0
        for denomination, count_entry, line_total in zip(
            CASH_DENOMINATIONS,
            denomination_entries,
            denomination_line_totals,
        ):
            try:
                count = int(count_entry.get()) if count_entry.get() else 0
            except ValueError:
                count = 0
            line_amount = denomination * count
            total += line_amount
            line_total.set(f"= {format_integer_amount(line_amount)} ₽")
        denomination_total_var.set(
            f"Итого: {format_integer_amount(total)} ₽"
        )
        return total

    def clear_denomination_fields():
        for count_entry in denomination_entries:
            count_entry.delete(0, tk.END)
        update_denomination_totals()

    result_queue = queue.Queue()
    loaded_city = {"value": None}
    employee_load_generation = {"value": 0}
    last_payout = {"key": None}
    incoming_payment_created = tk.BooleanVar(root, value=False)
    cached_retail_cash_sum = {"value": Decimal(0), "loaded": False}
    daily_payment_state = {"date": None, "cities": {}}
    income_attr_meta = None
    income_items_map = {}
    outgoing_expense_items = {}
    outgoing_panel_open = {"value": False}
    outgoing_animation_id = {"value": None}
    outgoing_loading = {"value": False}
    stock_panel_open = {"value": False}
    stock_request_generation = {"value": 0}
    stock_report_selection = {
        "name": STOCK_REPORTS[0][0],
        "groups": STOCK_REPORTS[0][1],
    }
    stock_animation_id = {"value": None}
    money_calculator_panel_open = {"value": False}
    money_calculator_animation_id = {"value": None}
    evening_report_panel_open = {"value": False}
    evening_report_animation_id = {"value": None}
    evening_report_generation = {"value": 0}
    evening_report_content = {"value": ""}
    evening_report_result = {"value": None}

    def load_employee_list(token=None):
        token = token or api_token
        if not token:
            return
        employee_load_generation["value"] += 1
        generation = employee_load_generation["value"]

        def worker():
            try:
                rows = MoySkladClient(token).get_active_employees()
                employees = {}
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    name = str(row.get("name") or "").strip()
                    meta = row.get("meta")
                    if (
                        not name
                        or not isinstance(meta, dict)
                        or not reference_href(meta)
                    ):
                        continue
                    if name in employees and employees[name] != meta:
                        raise RuntimeError(
                            f"Найдено несколько активных сотрудников "
                            f"с именем «{name}»."
                        )
                    employees[name] = meta
                names = sorted(employees, key=str.casefold)
                result_queue.put(
                    ("employees_loaded", (generation, names, employees))
                )
            except (
                ArithmeticError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                result_queue.put(
                    ("employees_error", (generation, str(error)))
                )

        threading.Thread(target=worker, daemon=True).start()

    def refresh_money_transfer_submit_state(_event=None):
        source_ready = transfer_source_var.get() in transfer_source_options
        author_ready = transfer_author_var.get() in transfer_author_options
        amount_ready = bool(transfer_amount_entry.get().strip())
        transfer_submit_button.config(
            state=(
                "normal"
                if (
                    source_ready
                    and author_ready
                    and amount_ready
                    and api_token
                )
                else "disabled"
            )
        )

    def populate_money_transfer_options():
        previous_source = transfer_source_var.get()
        previous_author = transfer_author_var.get()
        transfer_source_options.clear()
        transfer_author_options.clear()

        for city in CITIES:
            transfer_source_options[city] = city
        for name, meta in employee_meta_by_name.items():
            if isinstance(meta, dict) and reference_href(meta):
                transfer_author_options[name] = {"name": name, "meta": meta}

        transfer_source_combo.configure(values=CITIES, state="readonly")
        author_names = tuple(sorted(transfer_author_options, key=str.casefold))
        transfer_author_combo.configure(
            values=author_names,
            state="readonly" if author_names else "disabled",
        )

        if previous_source in transfer_source_options:
            transfer_source_var.set(previous_source)
        elif selected_city.get() in transfer_source_options:
            transfer_source_var.set(selected_city.get())
        else:
            transfer_source_var.set("")
        if previous_author in transfer_author_options:
            transfer_author_var.set(previous_author)
        elif selected_employee.get() in transfer_author_options:
            transfer_author_var.set(selected_employee.get())
        else:
            transfer_author_var.set("")

        transfer_progress.stop()
        transfer_progress.grid_remove()
        if not api_token:
            transfer_status_var.set(
                "Укажите API-токен в настройках подключения (⚙)."
            )
        elif not author_names:
            transfer_status_var.set(
                "Филиалы готовы. Список сотрудников ещё не загружен."
            )
        else:
            transfer_status_var.set(
                "Выберите филиал и сотрудника, затем введите сумму."
            )
        refresh_money_transfer_submit_state()

    def open_money_transfer_screen():
        if outgoing_panel_open["value"]:
            close_outgoing_panel()
        show_screen(transfer_screen)
        populate_money_transfer_options()

    def begin_money_transfer():
        source_city = transfer_source_options.get(transfer_source_var.get())
        author = transfer_author_options.get(transfer_author_var.get())
        if not isinstance(source_city, str):
            messagebox.showwarning(
                "Не выбрано «Откуда»",
                "Выберите организацию-отправителя.",
                parent=root,
            )
            return
        if not isinstance(author, dict):
            messagebox.showwarning(
                "Не выбран автор",
                "Выберите сотрудника, который будет автором платежа.",
                parent=root,
            )
            return

        raw_amount = transfer_amount_entry.get().strip().replace(",", ".")
        if not raw_amount:
            messagebox.showwarning(
                "Не указана сумма",
                "Введите сумму перемещения в рублях.",
                parent=root,
            )
            return
        if not NUMBER_PATTERN.fullmatch(raw_amount):
            messagebox.showwarning(
                "Некорректная сумма",
                "Сумма должна быть числом без букв и спецсимволов.",
                parent=root,
            )
            return
        try:
            amount = Decimal(raw_amount)
        except InvalidOperation:
            messagebox.showwarning(
                "Некорректная сумма",
                "Введите целое или дробное число.",
                parent=root,
            )
            return
        if not amount.is_finite() or amount <= 0:
            messagebox.showwarning(
                "Некорректная сумма",
                "Сумма перемещения должна быть больше нуля.",
                parent=root,
            )
            return
        amount_cents = int(round(amount * 100))
        if amount_cents <= 0:
            messagebox.showwarning(
                "Слишком маленькая сумма",
                "Сумма после перевода в копейки равна 0.",
                parent=root,
            )
            return

        token = api_token
        comment = transfer_comment_entry.get()
        transfer_submit_button.config(state="disabled")
        transfer_source_combo.config(state="disabled")
        transfer_author_combo.config(state="disabled")
        transfer_progress.grid()
        transfer_progress.start(10)
        transfer_status_var.set("Проверка реквизитов исходящего платежа…")

        def worker():
            try:
                client = MoySkladClient(token)
                references = client.prepare_interbranch_money_transfer(
                    source_city, author
                )
                result_queue.put(
                    (
                        "transfer_references_found",
                        (
                            client,
                            references,
                            amount,
                            amount_cents,
                            comment,
                            source_city,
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
                result_queue.put(("transfer_error", str(error)))

        threading.Thread(target=worker, daemon=True).start()

    transfer_source_combo.bind(
        "<<ComboboxSelected>>",
        refresh_money_transfer_submit_state,
    )
    transfer_author_combo.bind(
        "<<ComboboxSelected>>",
        refresh_money_transfer_submit_state,
    )
    transfer_amount_entry.bind(
        "<KeyRelease>",
        refresh_money_transfer_submit_state,
    )

    def get_recorded_payment_cents(city):
        today = datetime.now().astimezone().strftime("%Y-%m-%d")
        if daily_payment_state["date"] != today:
            config = load_config()
            daily_payment_state["date"] = today
            daily_payment_state["cities"] = load_daily_payment_totals(
                config,
                today,
            )
        return daily_payment_state["cities"].get(city, 0)

    def record_successful_payment(city, amount_cents):
        today = datetime.now().astimezone().strftime("%Y-%m-%d")
        config = load_config()
        city_totals = load_daily_payment_totals(config, today)
        if daily_payment_state["date"] == today:
            for saved_city, saved_cents in daily_payment_state["cities"].items():
                city_totals[saved_city] = max(
                    city_totals.get(saved_city, 0),
                    saved_cents,
                )
        config[DAILY_PAYMENT_TOTALS_KEY] = {
            "date": today,
            "cities": city_totals,
        }
        updated_config, updated_city_totals = add_daily_payment_total(
            config,
            city,
            amount_cents,
            today,
        )
        daily_payment_state["date"] = today
        daily_payment_state["cities"] = updated_city_totals
        save_config(updated_config)

    def refresh_payout_button_state():
        try:
            cash_sales = parse_entry(entries[1], field_definitions[1][0])
        except ValueError:
            cash_sales = Decimal(0)
        can_create_payment = selected_city.get() == STORE_PLACEHOLDER or (
            bool(api_token)
            and loaded_city["value"] == selected_city.get()
            and cash_sales > 0
            and not incoming_payment_created.get()
        )
        payout_button.config(
            state="normal" if can_create_payment else "disabled"
        )

    def apply_incoming_payment_checkbox():
        """Применяет состояние галки к Пр.Касса и цвету статуса мгновенно."""
        if incoming_payment_created.get():
            entries[1].delete(0, tk.END)
            entries[1].insert(0, "0")
            payout_check_status.config(
                text="создан вх.платеж",
                foreground="#1e8e3e",
            )
        else:
            payout_check_status.config(
                text="вх. платеж не создан",
                foreground="#d93025",
            )
            entries[1].delete(0, tk.END)
            if cached_retail_cash_sum["loaded"]:
                entries[1].insert(
                    0,
                    format_amount(cached_retail_cash_sum["value"]),
                )
            else:
                entries[1].insert(0, "0")
                if api_token and loaded_city["value"] == selected_city.get():
                    begin_data_load()
        calculate()

    def animate_side_panel(
        panel,
        panel_name,
        open_panel,
        panel_open_state,
        animation_id,
        requested_width,
    ):
        if animation_id["value"] is not None:
            root.after_cancel(animation_id["value"])
            animation_id["value"] = None

        if open_panel:
            if panel_open_state["value"]:
                return
            for other_panel, other_name, other_open, other_animation in (
                (
                    stock_panel,
                    "stock",
                    stock_panel_open,
                    stock_animation_id,
                ),
                (
                    outgoing_panel,
                    "outgoing",
                    outgoing_panel_open,
                    outgoing_animation_id,
                ),
                (
                    money_calculator_panel,
                    "calculator",
                    money_calculator_panel_open,
                    money_calculator_animation_id,
                ),
                (
                    evening_report_panel,
                    "evening_report",
                    evening_report_panel_open,
                    evening_report_animation_id,
                ),
            ):
                if other_name == panel_name or not other_open["value"]:
                    continue
                if other_animation["value"] is not None:
                    root.after_cancel(other_animation["value"])
                    other_animation["value"] = None
                other_panel.pack_forget()
                other_open["value"] = False

            panel.pack(side="right", fill="both", expand=True)
            panel_open_state["value"] = True
            active_navigation_panel["value"] = panel_name
            update_navigation_visibility()
            root.update_idletasks()
            root.minsize(
                860 if is_compact else 746,
                580 if is_compact else MIN_WINDOW_HEIGHT,
            )
            target_width = max(
                root.winfo_width(),
                app_shell.winfo_reqwidth() + requested_width + 6,
                746,
            )
        else:
            if not panel_open_state["value"]:
                return
            root.minsize(
                860 if is_compact else 720,
                580 if is_compact else MIN_WINDOW_HEIGHT,
            )
            target_width = max(
                860 if is_compact else 720,
                app_shell.winfo_reqwidth(),
            )

        start_width = max(root.winfo_width(), 720)
        step_count = 12
        step_state = {"value": 0}
        window_x = root.winfo_x()
        window_y = root.winfo_y()

        def animate_step():
            step_state["value"] += 1
            progress = min(step_state["value"] / step_count, 1)
            current_width = round(
                start_width + (target_width - start_width) * progress
            )
            root.geometry(
                f"{current_width}x{root.winfo_height()}+{window_x}+{window_y}"
            )
            if progress < 1:
                animation_id["value"] = root.after(15, animate_step)
                return

            animation_id["value"] = None
            if not open_panel:
                panel.pack_forget()
                panel_open_state["value"] = False
                if active_navigation_panel["value"] == panel_name:
                    active_navigation_panel["value"] = None
                update_navigation_visibility()
            resize_main_window()

        animate_step()

    def animate_iphone_stock_panel(open_panel):
        animate_side_panel(
            stock_panel,
            "stock",
            open_panel,
            stock_panel_open,
            stock_animation_id,
            580,
        )

    def close_iphone_stock_panel():
        animate_iphone_stock_panel(False)

    def animate_outgoing_panel(open_panel):
        animate_side_panel(
            outgoing_panel,
            "outgoing",
            open_panel,
            outgoing_panel_open,
            outgoing_animation_id,
            390,
        )

    def close_outgoing_panel():
        animate_outgoing_panel(False)

    def animate_money_calculator_panel(open_panel):
        animate_side_panel(
            money_calculator_panel,
            "calculator",
            open_panel,
            money_calculator_panel_open,
            money_calculator_animation_id,
            390,
        )

    def open_money_calculator_panel():
        if evening_report_panel_open["value"]:
            close_evening_report_panel()
        animate_money_calculator_panel(True)

    def close_money_calculator_panel():
        animate_money_calculator_panel(False)

    def animate_evening_report_panel(open_panel):
        animate_side_panel(
            evening_report_panel,
            "evening_report",
            open_panel,
            evening_report_panel_open,
            evening_report_animation_id,
            520,
        )

    def close_evening_report_panel():
        animate_evening_report_panel(False)

    def navigate_back():
        panel_closers = {
            "stock": close_iphone_stock_panel,
            "outgoing": close_outgoing_panel,
            "calculator": close_money_calculator_panel,
            "evening_report": close_evening_report_panel,
        }
        close_panel = panel_closers.get(active_navigation_panel["value"])
        if close_panel is not None:
            close_panel()
        else:
            return_home()

    def display_evening_report(text):
        evening_report_content["value"] = text
        evening_report_text.config(state="normal")
        evening_report_text.delete("1.0", tk.END)
        evening_report_text.insert("1.0", text)
        evening_report_text.config(state="disabled")
        evening_report_copy_button.config(state="normal")

    def refresh_evening_report_display():
        result = evening_report_result["value"]
        if result is None:
            return
        city, report_data, safe_total_text = result
        display_evening_report(
            format_evening_report(
                city,
                report_data,
                safe_total_text,
                show_author=show_author_var.get(),
            )
        )

    def copy_evening_report():
        text = evening_report_content["value"]
        if not text:
            return
        try:
            root.clipboard_clear()
            root.clipboard_append(text)
            root.update_idletasks()
        except tk.TclError as error:
            evening_report_status.set(
                f"Не удалось скопировать отчёт в буфер обмена: {error}"
            )
            return
        evening_report_status.set("Отчёт скопирован в буфер обмена.")

    def begin_evening_report():
        if not require_selected_city():
            return
        calculate()
        safe_total_text = str(result_label.cget("text") or "").strip()
        if not safe_total_text or safe_total_text == "—":
            messagebox.showwarning(
                "Некорректный итог",
                "Проверьте значения полей: невозможно получить "
                "сумму из виджета «Итого к сдаче».",
                parent=root,
            )
            return
        if not api_token:
            evening_report_status.set(
                "Укажите API-токен МойСклад в настройках подключения (⚙)."
            )
            settings_button.focus_set()
            animate_evening_report_panel(True)
            return

        city = selected_city.get()
        report_day = datetime.now().astimezone().strftime("%Y-%m-%d")
        try:
            remaining = parse_entry(
                entries[2],
                field_definitions[2][0],
            )
            already_paid_cents = get_recorded_payment_cents(city)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            evening_report_status.set(
                f"Не удалось определить остаток кассы: {error}"
            )
            return
        evening_report_generation["value"] += 1
        request_generation = evening_report_generation["value"]
        evening_report_button.config(state="disabled")
        evening_report_status.set(
            f"Сбор розничных продаж и заказов за {report_day}..."
        )
        evening_report_progress.start(12)
        evening_report_result["value"] = None
        display_evening_report("")
        evening_report_copy_button.config(state="disabled")
        animate_evening_report_panel(True)
        token = api_token

        def worker():
            try:
                client = MoySkladClient(token)
                report_data = client.get_evening_report_data(
                    city,
                    report_day,
                )
                cash_balance, cash_sales = client.load_cash_values(
                    city,
                    report_day,
                )
                available_cash_sales = max(
                    Decimal(0),
                    cash_sales - Decimal(already_paid_cents) / Decimal(100),
                )
                safe_total = cash_balance + available_cash_sales - remaining
                safe_total_text = format_total_amount(safe_total)
            except (
                ArithmeticError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                result_queue.put(
                    ("evening_report_error", (request_generation, str(error)))
                )
            else:
                result_queue.put(
                    (
                        "evening_report_loaded",
                        (
                            request_generation,
                            city,
                            report_data,
                            safe_total_text,
                        ),
                    )
                )

        threading.Thread(target=worker, daemon=True).start()

    def open_outgoing_panel():
        if not require_selected_city():
            return
        if evening_report_panel_open["value"]:
            close_evening_report_panel()
        outgoing_panel_title_label.config(
            text=f"Исходящий платёж ({selected_city.get()})"
        )
        if stock_panel_open["value"]:
            close_iphone_stock_panel()
        if money_calculator_panel_open["value"]:
            close_money_calculator_panel()
        animate_outgoing_panel(True)
        load_expense_items()

    def load_expense_items():
        if not require_selected_city():
            return
        if outgoing_loading["value"]:
            return
        if not api_token:
            outgoing_status_var.set(
                "Укажите API-токен в настройках подключения (⚙)."
            )
            return
        outgoing_loading["value"] = True
        outgoing_status_var.set("Загрузка статей расходов...")
        outgoing_progress.start(12)
        outgoing_expense_combo.config(state="disabled")
        outgoing_submit_button.config(state="disabled")

        def worker():
            try:
                rows = MoySkladClient(api_token).get_limited_entities(
                    "expenseitem",
                    limit=100,
                )
                result_queue.put(("expense_items_loaded", rows))
            except (
                ArithmeticError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                result_queue.put(("expense_items_error", str(error)))

        threading.Thread(target=worker, daemon=True).start()

    def open_stock_report(report_name, group_names):
        if not require_selected_city():
            return
        if evening_report_panel_open["value"]:
            close_evening_report_panel()
        stock_report_selection["name"] = report_name
        stock_report_selection["groups"] = group_names
        is_trade_in = report_name.strip().casefold() == "trade in"
        stock_tree.column(
            "cost",
            width=110 if is_trade_in else 0,
            minwidth=110 if is_trade_in else 0,
            stretch=False,
        )
        if outgoing_panel_open["value"]:
            close_outgoing_panel()
        if money_calculator_panel_open["value"]:
            close_money_calculator_panel()
        if not stock_panel_open["value"]:
            animate_iphone_stock_panel(True)
        load_stock_report()

    def render_stock_rows(rows):
        for item_id in stock_tree.get_children():
            stock_tree.delete(item_id)
        for name, cost, quantity in rows:
            stock_tree.insert(
                "",
                tk.END,
                values=(name, cost, quantity),
            )

    def copy_stock_row(event):
        item_id = stock_tree.identify_row(event.y)
        if not item_id:
            return
        values = stock_tree.item(item_id, "values")
        if len(values) < 3:
            return
        detail = (
            values[1]
            if stock_report_selection["name"].strip().casefold() == "trade in"
            else values[2]
        )
        try:
            root.clipboard_clear()
            root.clipboard_append(f"{values[0]} — {detail}")
            root.update_idletasks()
        except tk.TclError as error:
            messagebox.showerror(
                "Ошибка буфера обмена",
                f"Не удалось скопировать строку: {error}",
                parent=root,
            )

    stock_tree.bind("<Double-1>", copy_stock_row)

    def load_stock_report():
        if not require_selected_city():
            return
        city = selected_city.get()
        stock_panel_title_label.config(
            text=f"Остатки: {stock_report_selection['name']} ({city})"
        )
        if not api_token:
            stock_status_var.set(
                "Укажите API-токен в настройках подключения (⚙)."
            )
            return

        report_name = stock_report_selection["name"]
        group_names = stock_report_selection["groups"]
        stock_request_generation["value"] += 1
        request_generation = stock_request_generation["value"]
        stock_refresh_button.config(state="disabled")
        stock_status_var.set("Загрузка остатков из МойСклад...")
        stock_progress.start(12)
        for item_id in stock_tree.get_children():
            stock_tree.delete(item_id)

        token = api_token

        def worker():
            try:
                rows = MoySkladClient(token).get_stock_rows(
                    city,
                    group_names,
                    report_name,
                )
            except (
                ArithmeticError,
                KeyError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as error:
                result_queue.put(
                    ("stock_error", (request_generation, str(error)))
                )
            else:
                result_queue.put(
                    (
                        "stock_loaded",
                        (request_generation, rows),
                    )
                )

        threading.Thread(target=worker, daemon=True).start()

    def begin_data_load():
        if not require_selected_city():
            return
        token = api_token
        if not token:
            set_status(
                "Укажите API-токен в настройках подключения (⚙).",
                error_color,
            )
            settings_button.focus_set()
            return
        city = selected_city.get()
        if not city:
            set_status("Выберите город / кассу.", error_color)
            city_combo.focus_set()
            return
        try:
            already_paid_cents = get_recorded_payment_cents(city)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            set_status(
                f"Не удалось прочитать историю входящих платежей: {error}",
                error_color,
            )
            return
        try:
            save_settings(token)
        except (OSError, ValueError, json.JSONDecodeError) as error:
            set_status(f"Не удалось сохранить настройки: {error}", error_color)
            return

        loaded_city["value"] = None
        load_button.config(state="disabled")
        settings_button.config(state="disabled")
        payout_button.config(state="disabled")
        cashout_button.config(state="disabled")
        city_combo.config(state="disabled")
        income_item_combo.config(state="disabled")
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

            income_item_error = ""
            loaded_income_attr_meta = None
            loaded_income_items_map = {}
            if client is not None:
                try:
                    (
                        loaded_income_attr_meta,
                        loaded_income_items_map,
                    ) = client.get_income_items_data()
                except Exception as error:
                    metadata_http_status = (
                        client.income_metadata_http_status
                        if client is not None
                        else None
                    )
                    metadata_fields = (
                        client.income_metadata_fields
                        if client is not None
                        else "метаданные не запрашивались"
                    )
                    income_item_error = (
                        f"{error}\n"
                        f"HTTP-код /entity/paymentin/metadata: "
                        f"{metadata_http_status or 'не получен'}.\n"
                        f"HTTP-код списка атрибутов/статей: "
                        f"{client.income_attributes_http_status or client.last_http_status or 'не получен'}.\n"
                        f"Дополнительные поля (name и type): {metadata_fields}.\n"
                        "В предыдущей версии статьи также искались в "
                        "/entity/expenseitem и attributes платежа 01950; "
                        "текущая версия использует ссылку customEntityMeta "
                        "из метаданных."
                    )
            else:
                income_item_error = (
                    "Не удалось создать API-клиент для загрузки статей. "
                    f"Ошибка загрузки данных: {data_error or 'неизвестная ошибка'}. "
                    "HTTP-код /entity/paymentin/metadata: не получен; "
                    "названия и типы дополнительных полей недоступны. "
                    "В предыдущей версии статьи также искались в "
                    "/entity/expenseitem и attributes платежа 01950."
                )

            result_queue.put(
                (
                    "data_loaded",
                    (
                        city,
                        values,
                        data_error,
                        already_paid_cents,
                        loaded_income_attr_meta,
                        loaded_income_items_map,
                        income_item_error,
                    ),
                )
            )

        threading.Thread(target=worker, daemon=True).start()

    def refresh_outgoing_submit_state(_event=None):
        selected_name = outgoing_expense_combo.get().strip()
        outgoing_submit_button.config(
            state="normal"
            if selected_name and selected_name in outgoing_expense_items
            and bool(api_token)
            else "disabled"
        )

    outgoing_expense_combo.bind(
        "<<ComboboxSelected>>",
        refresh_outgoing_submit_state,
    )
    outgoing_amount_entry.bind("<KeyRelease>", refresh_outgoing_submit_state)

    def begin_outgoing_payment():
        employee_meta = require_selected_employee()
        if employee_meta is None:
            return
        if not require_selected_city():
            return
        selected_name = outgoing_expense_combo.get().strip()
        expense_meta = outgoing_expense_items.get(selected_name)
        if not selected_name or not isinstance(expense_meta, dict):
            messagebox.showerror(
                "Статья расходов не выбрана",
                "Выберите статью расходов из загруженного списка.",
                parent=root,
            )
            return
        raw_amount = outgoing_amount_entry.get().strip().replace(",", ".")
        if not raw_amount:
            messagebox.showerror(
                "Не указана сумма",
                "Введите сумму платежа.",
                parent=root,
            )
            return
        if not NUMBER_PATTERN.fullmatch(raw_amount):
            messagebox.showerror(
                "Некорректная сумма",
                "Сумма должна быть числом без букв и спецсимволов.",
                parent=root,
            )
            return
        try:
            amount = Decimal(raw_amount)
        except InvalidOperation:
            messagebox.showerror(
                "Некорректная сумма",
                "Сумма должна быть целым или дробным числом.",
                parent=root,
            )
            return
        if amount <= 0:
            messagebox.showwarning(
                "Некорректная сумма",
                "Сумма списания должна быть больше нуля.",
                parent=root,
            )
            return
        amount_cents = int(round(amount * 100))
        if amount_cents <= 0:
            messagebox.showwarning(
                "Слишком маленькая сумма",
                "Сумма после перевода в копейки равна 0.",
                parent=root,
            )
            return
        city = selected_city.get()
        comment = outgoing_comment_entry.get().strip()
        outgoing_status_var.set("Поиск организации и контрагента...")
        outgoing_submit_button.config(state="disabled")

        def worker():
            try:
                references = MoySkladClient(api_token).prepare_outgoing_payment(
                    city,
                    expense_meta,
                )
                references["owner"] = {"meta": employee_meta}
                result_queue.put(
                    (
                        "outgoing_references_found",
                        (
                            city,
                            selected_name,
                            comment,
                            amount,
                            amount_cents,
                            references,
                            api_token,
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
                result_queue.put(("outgoing_references_error", str(error)))

        threading.Thread(target=worker, daemon=True).start()

    def begin_payout():
        employee_meta = require_selected_employee()
        if employee_meta is None:
            return
        if not require_selected_city():
            return
        selected_income_item_name = income_item_combo.get().strip()
        selected_item_meta = income_items_map.get(selected_income_item_name)
        if (
            not isinstance(income_attr_meta, dict)
            or not income_attr_meta.get("href")
            or not isinstance(selected_item_meta, dict)
            or not selected_item_meta.get("href")
        ):
            messagebox.showerror(
                "Статья дохода не выбрана",
                "Выберите статью из загруженного списка и повторите попытку.",
                parent=root,
            )
            return
        if selected_income_item_name:
            try:
                save_selected_income_item()
            except (OSError, ValueError, json.JSONDecodeError) as error:
                messagebox.showerror(
                    "Ошибка настроек",
                    f"Не удалось сохранить выбранную статью дохода: {error}",
                    parent=root,
                )
                return

        city = selected_city.get()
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
        payment_day = datetime.now().astimezone().strftime("%Y-%m-%d")
        payout_key = (
            payment_day,
            city,
            cash_sales,
            selected_income_item_name,
        )
        if last_payout["key"] == payout_key:
            messagebox.showwarning(
                "Входящий платеж уже создан",
                "Входящий платеж с этой суммой для выбранного города "
                "уже создан. Проверьте документ, прежде чем отправлять повторно.",
                parent=root,
            )
            return

        token = api_token
        if not token:
            messagebox.showwarning(
                "Не указан токен",
                "Укажите API-токен в настройках подключения (⚙).",
                parent=root,
            )
            settings_button.focus_set()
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
        settings_button.config(state="disabled")
        payout_button.config(state="disabled")
        city_combo.config(state="disabled")
        income_item_combo.config(state="disabled")
        set_status("Поиск реквизитов входящего платежа...", accent_color)

        def find_payment_references_worker():
            try:
                references = MoySkladClient(token).prepare_incoming_payment(
                    city,
                    selected_income_item_name,
                    income_attr_meta,
                    selected_item_meta,
                )
                references["owner"] = {"meta": employee_meta}
                result_queue.put(
                    (
                        "payment_references_found",
                        (
                            city,
                            cash_sales,
                            amount_cents,
                            selected_income_item_name,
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

    def restore_cashout_controls():
        cashout_button.config(state="normal")
        load_button.config(state="normal")
        settings_button.config(state="normal")
        payout_button.config(state="normal")
        city_combo.config(state="readonly")
        employee_combo.config(state="readonly")
        refresh_payout_button_state()

    def begin_retail_drawer_cashout():
        employee_meta = require_selected_employee()
        if employee_meta is None:
            return
        if not require_selected_city():
            return
        try:
            cash_amount = parse_entry(
                entries[1],
                field_definitions[1][0],
            )
        except ValueError as error:
            messagebox.showwarning(
                "Некорректная сумма",
                str(error),
                parent=root,
            )
            return
        if cash_amount <= 0:
            messagebox.showwarning(
                "Некорректная сумма",
                'Сумма в графе "Наличные Пр.Касса" должна быть больше 0',
                parent=root,
            )
            return
        if not api_token:
            messagebox.showwarning(
                "Не указан токен",
                "Укажите API-токен в настройках подключения (⚙).",
                parent=root,
            )
            settings_button.focus_set()
            return

        amount_cents = int(round(cash_amount * 100))
        if amount_cents <= 0:
            messagebox.showwarning(
                "Некорректная сумма",
                'Сумма в графе "Наличные Пр.Касса" должна быть больше 0',
                parent=root,
            )
            return
        city = selected_city.get()
        employee_name = selected_employee.get().strip()
        token = api_token
        cashout_button.config(state="disabled")
        load_button.config(state="disabled")
        settings_button.config(state="disabled")
        payout_button.config(state="disabled")
        city_combo.config(state="disabled")
        employee_combo.config(state="disabled")
        set_status(
            f"Поиск открытой смены точки «{city}»...",
            accent_color,
        )

        def find_cashout_references_worker():
            try:
                references = MoySkladClient(
                    token
                ).prepare_retail_drawer_cashout(
                    city,
                    employee_meta,
                    employee_name,
                )
                result_queue.put(
                    (
                        "cashout_references_found",
                        (
                            city,
                            cash_amount,
                            amount_cents,
                            employee_name,
                            references,
                            token,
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
                result_queue.put(
                    ("cashout_references_error", str(error))
                )

        threading.Thread(
            target=find_cashout_references_worker,
            daemon=True,
        ).start()

    def create_retail_drawer_cashout(
        city,
        cash_amount,
        amount_cents,
        employee_name,
        cashout_references,
        token,
    ):
        set_status(
            f"Создание выплаты для точки «{city}»...",
            accent_color,
        )

        def create_cashout_worker():
            try:
                payment = MoySkladClient(
                    token
                ).create_retail_drawer_cashout(
                    cashout_references,
                    amount_cents,
                )
                result_queue.put(
                    (
                        "cashout_success",
                        (
                            payment,
                            city,
                            cash_amount,
                            employee_name,
                            cashout_references["retail_shift"],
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
                result_queue.put(("cashout_error", str(error)))

        threading.Thread(
            target=create_cashout_worker,
            daemon=True,
        ).start()

    def create_confirmed_payout(
        amount_cents,
        payment_references,
        token,
        payout_key,
    ):
        """Создает платеж только после явного подтверждения пользователя."""
        payout_button.config(state="disabled")
        set_status("Создание входящего платежа...", accent_color)

        def worker():
            payment_error = None
            history_error = ""
            try:
                MoySkladClient(token).create_incoming_payment(
                    payment_references,
                    amount_cents,
                )
                try:
                    record_successful_payment(city, amount_cents)
                except Exception as error:
                    history_error = str(error)
            except Exception as error:
                payment_error = error
            finally:
                completion_data = (
                    payout_key,
                    payment_error,
                    history_error,
                )
                try:
                    root.after(
                        0,
                        complete_incoming_payment,
                        completion_data,
                    )
                except Exception as dispatch_error:
                    result_queue.put(
                        ("payout_completion", completion_data)
                    )
                    print(
                        "Не удалось сразу передать результат платежа "
                        f"в интерфейс: {dispatch_error}"
                    )

        threading.Thread(target=worker, daemon=True).start()

    def complete_incoming_payment(result_data):
        payout_key, payment_error, history_error = result_data
        completion_error = ""
        try:
            if payment_error is not None:
                raise payment_error
            last_payout["key"] = payout_key
            incoming_payment_created.set(True)
            payout_check_status.config(
                text="создан вх.платеж",
                foreground="#1e8e3e",
            )
            entries[1].delete(0, tk.END)
            entries[1].insert(0, "0")
            completion_status = "Входящий платёж создан"
        except Exception as error:
            completion_error = str(error)
            completion_status = (
                "Ошибка создания входящего платежа: "
                f"{completion_error}"
            )
        finally:
            try:
                payout_button.config(state="normal")
            except Exception as error:
                completion_error = completion_error or str(error)
            try:
                set_status(
                    completion_status
                    if not completion_error
                    else (
                        "Ошибка создания входящего платежа: "
                        f"{completion_error}"
                    ),
                    success_color if not completion_error else error_color,
                )
            except Exception as error:
                print(
                    "Не удалось обновить статус входящего платежа: "
                    f"{error}"
                )


    def restore_request_controls():
        load_button.config(state="normal")
        settings_button.config(state="normal")
        cashout_button.config(state="normal")
        city_combo.config(state="readonly")
        income_item_combo.config(state="readonly")
        refresh_payout_button_state()

    payout_status_row = ttk.Frame(content, style="App.TFrame")
    payout_status_row.pack(fill="x", pady=(5, 6))
    payout_status_content = ttk.Frame(
        payout_status_row,
        style="App.TFrame",
    )
    payout_status_content.pack(anchor="center")
    payout_check_status = tk.Label(
        payout_status_content,
        text="вх. платеж не создан",
        background=card_color,
        foreground="#d93025",
        font=("Segoe UI", 9),
        anchor="w",
        justify="left",
    )
    payout_check_status.pack(side="left")
    payout_checkbox = tk.Checkbutton(
        payout_status_content,
        variable=incoming_payment_created,
        state="normal",
        command=lambda: apply_incoming_payment_checkbox(),
        background=card_color,
        activebackground=card_color,
        foreground=text_color,
        selectcolor=field_color,
        highlightthickness=0,
        bd=0,
        cursor="hand2",
    )
    payout_checkbox.pack(side="left", padx=(4, 0))

    payout_row = ttk.Frame(content, style="App.TFrame")
    payout_row.pack(fill="x", pady=(0, 3))
    payout_row.columnconfigure(0, weight=1, uniform="payout-buttons")
    payout_row.columnconfigure(1, weight=1, uniform="payout-buttons")
    payout_button = ttk.Button(
        payout_row,
        text="Входящий платёж",
        style="Payout.TButton",
        command=begin_payout,
        state="disabled",
        cursor="hand2",
    )
    payout_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
    cashout_button = ttk.Button(
        payout_row,
        text="Выплата",
        style="Payout.TButton",
        command=begin_retail_drawer_cashout,
        cursor="hand2",
    )
    cashout_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))
    for entry in entries:
        entry.bind("<KeyRelease>", calculate)
    entries[1].bind(
        "<FocusOut>",
        lambda _event: refresh_payout_button_state(),
    )
    refresh_payout_button_state()

    def on_city_selected(_event=None):
        """Применяет выбранный город к открытым кассовым и складским данным."""
        city = selected_city.get()
        cached_retail_cash_sum["loaded"] = False
        cached_retail_cash_sum["value"] = Decimal(0)
        stock_panel_title_label.config(
            text=f"Остатки: {stock_report_selection['name']} ({city})"
        )
        outgoing_panel_title_label.config(
            text=f"Исходящий платёж ({city})"
        )
        if current_screen["value"] is transfer_screen:
            transfer_source_var.set(
                city if city in transfer_source_options else ""
            )
            refresh_money_transfer_submit_state()
        refresh_payout_button_state()
        if cash_screen.winfo_ismapped():
            begin_data_load()
        if stock_panel_open["value"]:
            load_stock_report()

    city_combo.bind("<<ComboboxSelected>>", on_city_selected)

    def on_employee_selected(_event=None):
        if (
            current_screen["value"] is transfer_screen
            and selected_employee.get() in transfer_author_options
        ):
            transfer_author_var.set(selected_employee.get())
            refresh_money_transfer_submit_state()

    employee_combo.bind("<<ComboboxSelected>>", on_employee_selected)

    def on_income_item_selected(_event=None):
        try:
            save_selected_income_item()
        except (OSError, ValueError, json.JSONDecodeError) as error:
            messagebox.showerror(
                "Ошибка настроек",
                f"Не удалось сохранить выбранную статью дохода: {error}",
                parent=root,
            )

    income_item_combo.bind(
        "<<ComboboxSelected>>",
        on_income_item_selected,
    )

    ttk.Button(
        content,
        text="Денежный калькулятор",
        style="Secondary.TButton",
        command=open_money_calculator_panel,
        cursor="hand2",
    ).pack(fill="x", pady=(0, 8))

    status_label = tk.Label(
        content,
        text="",
        background=card_color,
        foreground=muted_color,
        font=("Segoe UI", 9),
        wraplength=480,
        justify="left",
        anchor="w",
    )
    status_label.pack(fill="x", pady=(5, 0))

    def apply_income_item_data(
        loaded_income_attr_meta,
        loaded_income_items_map,
        income_item_error,
        data_error,
    ):
        nonlocal income_attr_meta, income_items_map
        income_attr_meta = loaded_income_attr_meta
        income_items_map = loaded_income_items_map
        income_item_names = sorted(income_items_map, key=str.casefold)
        income_item_combo.configure(values=income_item_names)
        article_load_error = income_item_error
        settings_error = ""
        try:
            saved_income_item = load_config().get("last_income_item")
        except (OSError, ValueError, json.JSONDecodeError) as error:
            saved_income_item = None
            settings_error = f"Не удалось прочитать сохраненную статью: {error}"
        if saved_income_item in income_item_names:
            income_item_combo.set(saved_income_item)
        elif DEFAULT_INCOME_ITEM_NAME in income_item_names:
            income_item_combo.set(DEFAULT_INCOME_ITEM_NAME)
        elif income_item_names:
            income_item_combo.set(income_item_names[0])
        else:
            income_item_combo.set("")

        if not income_item_names and not article_load_error:
            article_load_error = (
                "Список статей пуст. HTTP-код /entity/paymentin/metadata: "
                "неизвестен; названия и типы дополнительных полей "
                "не получены. В предыдущей версии статьи также искались "
                "в /entity/expenseitem и attributes платежа 01950."
            )

        status_errors = []
        if data_error:
            status_errors.append(f"Не удалось загрузить суммы: {data_error}")
        if article_load_error:
            status_errors.append("Список статей не загружен; см. диагностику.")
        if settings_error:
            status_errors.append(settings_error)
        if status_errors:
            set_status(" ".join(status_errors), error_color)
        else:
            set_status("Денежные данные и статьи обновлены.", success_color)
        if article_load_error:
            try:
                root.clipboard_clear()
                root.clipboard_append(article_load_error)
                root.update_idletasks()
            except tk.TclError as error:
                article_load_error += (
                    f"\nНе удалось скопировать диагностику в буфер обмена: {error}"
                )
            messagebox.showwarning(
                "Диагностика статей",
                article_load_error,
                parent=root,
            )

    def poll_worker_results():
        try:
            result_type, result_data = result_queue.get_nowait()
        except queue.Empty:
            root.after(100, poll_worker_results)
            return

        if result_type == "employees_loaded":
            generation, names, employees = result_data
            if generation == employee_load_generation["value"]:
                employee_meta_by_name.clear()
                employee_meta_by_name.update(employees)
                employee_combo.configure(values=names, state="readonly")
                if selected_employee.get() not in employee_meta_by_name:
                    selected_employee.set(EMPLOYEE_PLACEHOLDER)
                if current_screen["value"] is transfer_screen:
                    populate_money_transfer_options()
        elif result_type == "transfer_references_found":
            (
                client,
                references,
                amount,
                amount_cents,
                comment,
                source_name,
            ) = result_data
            transfer_progress.stop()
            transfer_progress.grid_remove()
            confirmation = (
                "Будет создан один применённый исходящий платёж:\n\n"
                f"Откуда: {source_name}\n"
                f"Получатель: {TRANSFER_OFFICE_IP_NAME}\n"
                f"Счёт получателя: {TRANSFER_OFFICE_AGENT_NAME}\n"
                f"Сумма: {format_amount(amount)} руб."
            )
            if comment:
                confirmation += f"\nКомментарий: {comment}"
            if not messagebox.askyesno(
                "Подтверждение перемещения ДС",
                confirmation,
                parent=root,
            ):
                transfer_status_var.set("Перемещение отменено.")
                transfer_source_combo.configure(state="readonly")
                transfer_author_combo.configure(state="readonly")
                refresh_money_transfer_submit_state()
            else:
                transfer_status_var.set(
                    "Создание исходящего платежа…"
                )
                transfer_progress.grid()
                transfer_progress.start(10)

                def create_transfer_worker():
                    try:
                        payment = client.create_interbranch_money_transfer(
                            references,
                            amount_cents,
                            comment,
                        )
                        result_queue.put(
                            ("transfer_success", (payment, amount_cents))
                        )
                    except InterbranchOutgoingPaymentError as error:
                        result_type = (
                            "transfer_outgoing_uncertain"
                            if error.outcome_uncertain
                            else "transfer_error"
                        )
                        result_queue.put((result_type, str(error)))
                    except (
                        ArithmeticError,
                        KeyError,
                        OSError,
                        RuntimeError,
                        TypeError,
                        ValueError,
                    ) as error:
                        result_queue.put(("transfer_error", str(error)))

                threading.Thread(
                    target=create_transfer_worker,
                    daemon=True,
                ).start()
        elif result_type == "transfer_success":
            outgoing_payment, amount_cents = result_data
            transfer_progress.stop()
            transfer_progress.grid_remove()
            transfer_source_combo.configure(state="readonly")
            transfer_author_combo.configure(state="readonly")
            transfer_amount_entry.delete(0, tk.END)
            transfer_status_var.set("Исходящий платёж успешно создан.")
            refresh_money_transfer_submit_state()

            def document_number(payment):
                return str(
                    payment.get("name") or payment.get("id") or "не указан"
                ).strip()

            amount_text = format_amount(Decimal(amount_cents) / Decimal(100))
            messagebox.showinfo(
                "Перемещение проведено",
                "Исходящий платёж успешно создан:\n"
                f"№ {document_number(outgoing_payment)}\n"
                f"Сумма: {amount_text} ₽",
                parent=root,
            )
        elif result_type == "transfer_outgoing_uncertain":
            transfer_progress.stop()
            transfer_progress.grid_remove()
            transfer_source_combo.configure(state="readonly")
            transfer_author_combo.configure(state="readonly")
            transfer_status_var.set(
                "Исходящий платёж не подтверждён; проверьте документы "
                "в МойСклад перед повтором."
            )
            transfer_submit_button.config(state="disabled")
            messagebox.showerror(
                "Неопределённый результат исходящего платежа",
                "Ответ API при отправке исходящего платежа не получен. "
                "Документ мог быть создан. Проверьте исходящие платежи в МойСклад "
                "перед повторной попыткой.\n\n"
                f"Причина: {result_data}",
                parent=root,
            )
        elif result_type == "transfer_error":
            transfer_progress.stop()
            transfer_progress.grid_remove()
            transfer_source_combo.configure(state="readonly")
            transfer_author_combo.configure(state="readonly")
            transfer_status_var.set(f"Перемещение не выполнено: {result_data}")
            refresh_money_transfer_submit_state()
            messagebox.showerror(
                "Ошибка перемещения ДС",
                result_data,
                parent=root,
            )
        elif result_type == "employees_error":
            generation, error_message = result_data
            if generation == employee_load_generation["value"]:
                employee_combo.configure(state="readonly")
                set_status(
                    f"Не удалось загрузить список сотрудников: {error_message}",
                    error_color,
                )
        elif result_type == "data_loaded":
            restore_request_controls()
            (
                city,
                values,
                data_error,
                already_paid_cents,
                loaded_income_attr_meta,
                loaded_income_items_map,
                income_item_error,
            ) = result_data
            root.after(
                0,
                apply_income_item_data,
                loaded_income_attr_meta,
                loaded_income_items_map,
                income_item_error,
                data_error,
            )

            if values is not None:
                loaded_city["value"] = city
                cash_balance, cash_sales = values
                cash_sales = max(
                    Decimal(0),
                    cash_sales - Decimal(already_paid_cents) / Decimal(100),
                )
                cached_retail_cash_sum["value"] = cash_sales
                cached_retail_cash_sum["loaded"] = True
                entries[0].delete(0, tk.END)
                entries[0].insert(0, format_amount(cash_balance))
                entries[1].delete(0, tk.END)
                entries[1].insert(
                    0,
                    "0"
                    if incoming_payment_created.get()
                    else format_amount(cash_sales),
                )
                calculate()
            else:
                loaded_city["value"] = None
        elif result_type == "payment_references_found":
            restore_request_controls()
            (
                city,
                cash_sales,
                amount_cents,
                selected_income_item_name,
                payment_references,
                token,
                payout_key,
            ) = result_data
            agent_display_name = (
                payment_references.get("agent_display_name")
                or payment_references.get("agent_name")
                or CITY_TO_ORG_NAME.get(city, city)
            )
            confirmation = (
                f"Создать входящий платеж для города {city} "
                f"на сумму {format_amount(cash_sales)} руб.?"
                f"\n\nОрганизация: {payment_references['organization_name']}"
                f"\nКонтрагент: {agent_display_name}"
                f"\nПроект: {payment_references['project_name']}"
                f"\nСтатья дохода: {payment_references['income_item_name']}"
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
        elif result_type == "payout_completion":
            complete_incoming_payment(result_data)
        elif result_type == "cashout_references_found":
            (
                city,
                cash_amount,
                amount_cents,
                employee_name,
                cashout_references,
                token,
            ) = result_data
            create_retail_drawer_cashout(
                city,
                cash_amount,
                amount_cents,
                employee_name,
                cashout_references,
                token,
            )
        elif result_type == "cashout_references_error":
            restore_cashout_controls()
            messagebox.showerror(
                "Не удалось подготовить выплату",
                result_data,
                parent=root,
            )
            set_status(result_data, error_color)
        elif result_type == "cashout_success":
            payment, city, cash_amount, employee_name, retail_shift = result_data
            restore_cashout_controls()
            document_name = str(payment.get("name") or "").strip()
            document_id = str(payment.get("id") or "").strip()
            document_number = document_name or document_id or "не указан"
            shift_name = (
                str(retail_shift.get("name") or "").strip()
                if isinstance(retail_shift, dict)
                else ""
            )
            shift_number = shift_name or (
                str(retail_shift.get("id") or "").strip()
                if isinstance(retail_shift, dict)
                else ""
            ) or "не указан"
            messagebox.showinfo(
                "Выплата создана",
                f"Выплата № {document_number} создана и проведена.\n"
                f"Смена № {shift_number}\n"
                f"Получатель: {employee_name}\n"
                f"Сумма: {format_amount(cash_amount)} руб.",
                parent=root,
            )
            if selected_city.get() == city:
                begin_data_load()
        elif result_type == "cashout_error":
            restore_cashout_controls()
            messagebox.showerror(
                "Ошибка создания выплаты",
                result_data,
                parent=root,
            )
            set_status(result_data, error_color)
        elif result_type == "expense_items_loaded":
            outgoing_loading["value"] = False
            outgoing_progress.stop()
            outgoing_expense_combo.config(state="readonly")
            rows = result_data
            outgoing_expense_items.clear()
            names = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                name = str(row.get("name", "")).strip()
                meta = row.get("meta")
                if name and isinstance(meta, dict) and reference_href(meta):
                    outgoing_expense_items[name] = meta
                    names.append(name)
            names.sort(key=str.casefold)
            outgoing_expense_combo.configure(values=names)
            if names:
                outgoing_expense_combo.set(names[0])
                outgoing_status_var.set(
                    f"Загружено статей расходов: {len(names)}."
                )
            else:
                outgoing_expense_combo.set("")
                outgoing_status_var.set("Статьи расходов в МойСклад не найдены.")
            refresh_outgoing_submit_state()
        elif result_type == "expense_items_error":
            outgoing_loading["value"] = False
            outgoing_progress.stop()
            outgoing_expense_combo.config(state="readonly")
            outgoing_status_var.set(
                f"Не удалось загрузить статьи расходов: {result_data}"
            )
            refresh_outgoing_submit_state()
        elif result_type == "outgoing_references_found":
            (
                city,
                expense_name,
                comment,
                amount,
                amount_cents,
                payment_references,
                token,
            ) = result_data
            confirmation = (
                f"Провести списание для города «{city}»?\n\n"
                f"Контрагент: {payment_references['agent_name']}\n"
                f"Статья расходов: {expense_name}\n"
                f"Сумма: {format_amount(amount)} руб."
            )
            if comment:
                confirmation += f"\nКомментарий: {comment}"
            if not messagebox.askyesno(
                "Подтверждение исходящего платежа",
                confirmation,
                parent=root,
            ):
                outgoing_status_var.set("Списание отменено.")
                refresh_outgoing_submit_state()
                return

            outgoing_status_var.set("Создание исходящего платежа...")
            outgoing_submit_button.config(state="disabled")
            outgoing_expense_combo.config(state="disabled")

            def create_worker():
                try:
                    payment = MoySkladClient(token).create_outgoing_payment(
                        payment_references,
                        amount_cents,
                        comment,
                    )
                    result_queue.put(
                        (
                            "outgoing_success",
                            (payment, city, amount_cents),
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
                    result_queue.put(("outgoing_error", str(error)))

            threading.Thread(target=create_worker, daemon=True).start()
        elif result_type == "outgoing_references_error":
            outgoing_status_var.set(result_data)
            outgoing_expense_combo.config(state="readonly")
            refresh_outgoing_submit_state()
            messagebox.showerror(
                "Ошибка подготовки исходящего платежа",
                result_data,
                parent=root,
            )
        elif result_type == "outgoing_success":
            payment, city, amount_cents = result_data
            outgoing_expense_combo.config(state="readonly")
            outgoing_amount_entry.delete(0, tk.END)
            outgoing_comment_entry.delete(0, tk.END)
            outgoing_status_var.set("Исходящий платеж успешно проведён.")
            refresh_outgoing_submit_state()
            document_name = str(payment.get("name", "")).strip()
            document_id = str(payment.get("id", "")).strip()
            document_number = document_name or document_id or "не указан"
            messagebox.showinfo(
                "Исходящий платеж создан",
                f"Исходящий платеж создан. Номер документа: "
                f"{document_number}.",
                parent=root,
            )
            if cash_screen.winfo_ismapped():
                begin_data_load()
            else:
                root.after(0, begin_data_load)
        elif result_type == "outgoing_error":
            outgoing_expense_combo.config(state="readonly")
            outgoing_status_var.set(result_data)
            refresh_outgoing_submit_state()
            messagebox.showerror(
                "Ошибка создания исходящего платежа",
                result_data,
                parent=root,
            )
        elif result_type == "stock_loaded":
            request_generation, rows = result_data
            if request_generation == stock_request_generation["value"]:
                stock_progress.stop()
                stock_refresh_button.config(state="normal")
                render_stock_rows(rows)
                if rows:
                    stock_status_var.set(f"Найдено товаров: {len(rows)}.")
                else:
                    stock_status_var.set("Товары в наличии не найдены.")
        elif result_type == "stock_error":
            request_generation, error_message = result_data
            if request_generation == stock_request_generation["value"]:
                stock_progress.stop()
                stock_refresh_button.config(state="normal")
                stock_status_var.set(
                    f"Не удалось загрузить остатки: {error_message}"
                )
        elif result_type == "evening_report_loaded":
            request_generation, city, report_data, safe_total_text = result_data
            if request_generation == evening_report_generation["value"]:
                evening_report_progress.stop()
                evening_report_button.config(state="normal")
                evening_report_result["value"] = (
                    city,
                    report_data,
                    safe_total_text,
                )
                refresh_evening_report_display()
                evening_report_status.set("Отчёт за сегодня сформирован.")
        elif result_type == "evening_report_error":
            request_generation, error_message = result_data
            if request_generation == evening_report_generation["value"]:
                evening_report_progress.stop()
                evening_report_button.config(state="normal")
                evening_report_copy_button.config(state="disabled")
                evening_report_status.set(
                    f"Не удалось сформировать отчёт: {error_message}"
                )
        root.after(100, poll_worker_results)

    try:
        saved_config = load_config()
        token = saved_config.get("api_token", "")
        if not isinstance(token, str):
            raise ValueError("Поле api_token в config.json должно быть строкой.")
        api_token = token.strip()
    except (OSError, ValueError, json.JSONDecodeError) as error:
        set_status(f"Не удалось прочитать config.json: {error}", error_color)
    else:
        set_status(
            "Укажите токен в настройках подключения (⚙), "
            "затем загрузите данные.",
            muted_color,
        )
    startup_errors = [
        error for error in (app_id_error, icon_error, logo_error) if error
    ]
    if startup_errors:
        set_status(" ".join(startup_errors), error_color)

    root.bind("<Return>", calculate)
    entries[0].focus_set()
    home_screen.pack(fill="both", expand=True)
    root.after(100, poll_worker_results)
    if api_token:
        load_employee_list(api_token)
    if api_token and selected_city.get() != STORE_PLACEHOLDER:
        root.after(0, begin_data_load)
    root.update_idletasks()
    screen_width = root.winfo_screenwidth()
    screen_height = root.winfo_screenheight()
    window_width = max(860 if is_compact else 720, root.winfo_reqwidth())
    window_height = max(
        580 if is_compact else MIN_WINDOW_HEIGHT,
        root.winfo_reqheight(),
    )
    if is_compact:
        window_width = min(window_width, screen_width)
        window_height = min(window_height, screen_height)
    root.minsize(
        860 if is_compact else 720,
        580 if is_compact else MIN_WINDOW_HEIGHT,
    )
    position_x = (screen_width - window_width) // 2
    position_y = (screen_height - window_height) // 2
    root.geometry(
        f"{window_width}x{window_height}+{position_x}+{position_y}"
    )
    root.mainloop()


if __name__ == "__main__":
    main()
