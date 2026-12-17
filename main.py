import asyncio
from datetime import date
from decimal import Decimal, InvalidOperation

import flet as ft

from moysklad_api import (
    CASH_DENOMINATIONS,
    CITIES,
    load_saved_token,
    STORE_PLACEHOLDER,
    STOCK_REPORTS,
    MoySkladApiClient,
    amount_to_cents,
    format_amount,
)


TOKEN_STORAGE_KEY = "ks_ms_api_token"
PAYMENT_HISTORY_KEY = "ks_ms_daily_payments"


def main(page: ft.Page):
    page.title = "KS-MS"
    page.adaptive = True
    page.padding = 0
    page.theme = ft.Theme(color_scheme_seed=ft.Colors.ORANGE)
    page.theme_mode = ft.ThemeMode.LIGHT

    saved_token = page.client_storage.get(TOKEN_STORAGE_KEY)
    configured_token = load_saved_token()
    token = (
        saved_token.strip()
        if isinstance(saved_token, str) and saved_token.strip()
        else configured_token
    )
    if not saved_token and token:
        page.client_storage.set(TOKEN_STORAGE_KEY, token)

    selected_city = STORE_PLACEHOLDER
    income_attribute_meta = None
    income_items = {}
    expense_items = {}
    payment_created = False
    loading = False
    denomination_entries = {}
    denomination_subtotals = {}
    denomination_total_ref = {"control": None}

    def show_message(message, color=ft.Colors.BLUE_GREY_900):
        page.open(
            ft.SnackBar(
                content=ft.Text(message, color=ft.Colors.WHITE),
                bgcolor=color,
                duration=4500,
            )
        )

    def require_city():
        if selected_city != STORE_PLACEHOLDER:
            return True
        show_message("Сначала выберите магазин", ft.Colors.ORANGE_800)
        return False

    def get_payment_history():
        today = date.today().isoformat()
        history = page.client_storage.get(PAYMENT_HISTORY_KEY)
        if not isinstance(history, dict) or history.get("date") != today:
            return {"date": today, "cities": {}}
        cities = history.get("cities")
        return {
            "date": today,
            "cities": cities if isinstance(cities, dict) else {},
        }

    def payment_recorded_for(city):
        return city in get_payment_history()["cities"]

    def record_payment_for(city, amount):
        history = get_payment_history()
        history["cities"][city] = amount_to_cents(amount)
        page.client_storage.set(PAYMENT_HISTORY_KEY, history)

    def format_money(value):
        return f"{format_amount(value)} ₽"

    def update_control(control):
        if getattr(control, "page", None) is not None:
            control.update()

    def parse_amount(value, label):
        try:
            amount = Decimal(str(value or "").strip().replace(",", ".") or "0")
        except InvalidOperation as error:
            raise ValueError(f"Проверьте поле «{label}».") from error
        if not amount.is_finite():
            raise ValueError(f"Проверьте поле «{label}».")
        return amount

    def update_total(_event=None):
        try:
            web_cash = parse_amount(web_cash_field.value, "Наличные Веб")
            retail_cash = parse_amount(retail_cash_field.value, "Наличные Пр.Касса")
            remaining = parse_amount(remaining_field.value, "Инкассировано")
        except ValueError as error:
            total_label.value = "Проверьте введённые суммы"
            total_label.color = ft.Colors.RED_700
            update_control(total_label)
            return
        total = web_cash + retail_cash - remaining
        total_label.value = format_money(total)
        total_label.color = ft.Colors.BLUE_GREY_900
        update_control(total_label)
        create_incoming_button.disabled = loading or total <= 0 or payment_created
        update_control(create_incoming_button)

    def set_loading(value, message=None):
        nonlocal loading
        loading = value
        progress_ring.visible = value
        refresh_button.disabled = value
        if message is not None:
            status_label.value = message
        page.update()

    async def on_refresh(_event=None):
        if not require_city():
            return
        if not token:
            show_message("Добавьте API-токен в настройках подключения.", ft.Colors.RED_700)
            return
        city = selected_city
        set_loading(True, f"Загружаю данные: {city}…")
        try:
            client = MoySkladApiClient(token)
            cash_values, income_data, expense_data = await asyncio.to_thread(
                _load_initial_data,
                client,
                city,
            )
        except (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            status_label.value = f"Ошибка загрузки: {error}"
            status_label.color = ft.Colors.RED_700
            show_message(str(error), ft.Colors.RED_700)
        else:
            nonlocal income_attribute_meta, income_items, expense_items, payment_created
            web_cash, retail_cash = cash_values
            income_attribute_meta, income_items = income_data
            expense_items = expense_data
            income_dropdown.options = [
                ft.dropdown.Option(key=name, text=name)
                for name in sorted(income_items, key=str.casefold)
            ]
            income_dropdown.value = (
                sorted(income_items, key=str.casefold)[0]
                if income_items
                else None
            )
            payment_created = payment_recorded_for(city)
            payment_switch.value = payment_created
            payment_status.value = (
                "создан вх.платеж" if payment_created else "вх. платеж не создан"
            )
            payment_status.color = (
                ft.Colors.GREEN_700 if payment_created else ft.Colors.RED_700
            )
            web_cash_field.value = str(web_cash)
            retail_cash_field.value = "0" if payment_created else str(retail_cash)
            expense_dropdown.options = [
                ft.dropdown.Option(key=name, text=name)
                for name in sorted(expense_items, key=str.casefold)
            ]
            expense_dropdown.value = None
            status_label.value = f"Данные обновлены: {city}"
            status_label.color = ft.Colors.GREEN_700
            show_message("Данные успешно обновлены", ft.Colors.GREEN_700)
            update_total()
        finally:
            set_loading(False)

    def _load_initial_data(client, city):
        cash_values = client.load_cash_values(city)
        income_data = client.get_income_items_data()
        expense_data = client.get_expense_items()
        return cash_values, income_data, expense_data

    async def on_city_change(event):
        nonlocal selected_city, payment_created
        selected_city = event.control.value or STORE_PLACEHOLDER
        payment_created = payment_recorded_for(selected_city)
        payment_switch.value = payment_created
        payment_status.value = (
            "создан вх.платеж" if payment_created else "вх. платеж не создан"
        )
        payment_status.color = (
            ft.Colors.GREEN_700 if payment_created else ft.Colors.RED_700
        )
        web_cash_field.value = "0"
        retail_cash_field.value = "0"
        remaining_field.value = "0"
        update_total()
        if selected_city != STORE_PLACEHOLDER:
            await on_refresh()

    async def on_create_incoming(_event=None):
        nonlocal payment_created
        if not require_city():
            return
        if payment_created:
            show_message("Входящий платёж уже создан для этих данных.")
            return
        if not token:
            show_message("Добавьте API-токен в настройках подключения.", ft.Colors.RED_700)
            return
        if not income_attribute_meta or not income_items:
            show_message("Сначала обновите данные из МойСклад.", ft.Colors.ORANGE_800)
            return
        try:
            amount = parse_amount(retail_cash_field.value, "Наличные Пр.Касса")
            amount_to_cents(amount)
            if amount <= 0:
                raise ValueError("Сумма «Наличные Пр.Касса» должна быть больше 0.")
        except ValueError as error:
            show_message(str(error), ft.Colors.RED_700)
            return
        income_name = income_dropdown.value
        if not income_name or income_name not in income_items:
            show_message("Выберите статью дохода.", ft.Colors.ORANGE_800)
            return

        create_incoming_button.disabled = True
        payment_status.value = "Создание входящего платежа…"
        payment_status.color = ft.Colors.ORANGE_800
        set_loading(True)
        try:
            result = await asyncio.to_thread(
                MoySkladApiClient(token).create_incoming_payment,
                selected_city,
                amount,
                income_attribute_meta,
                income_items[income_name],
            )
        except (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            payment_status.value = "вх. платеж не создан"
            payment_status.color = ft.Colors.RED_700
            show_message(str(error), ft.Colors.RED_700)
        else:
            payment_created = True
            record_payment_for(selected_city, amount)
            payment_switch.value = True
            payment_status.value = "создан вх.платеж"
            payment_status.color = ft.Colors.GREEN_700
            retail_cash_field.value = "0"
            total_label.value = format_money(
                parse_amount(web_cash_field.value, "Наличные Веб")
                - parse_amount(remaining_field.value, "Инкассировано")
            )
            total_label.color = ft.Colors.BLUE_GREY_900
            document_name = str(result.get("name") or "").strip()
            status_label.value = (
                f"Входящий платёж {document_name} создан"
                if document_name
                else "Входящий платёж создан"
            )
            status_label.color = ft.Colors.GREEN_700
            show_message("Входящий платёж создан", ft.Colors.GREEN_700)
        finally:
            set_loading(False)
            create_incoming_button.disabled = payment_created
            page.update()

    async def on_create_outgoing(_event=None):
        if not require_city():
            return
        if not token:
            show_message("Добавьте API-токен в настройках подключения.", ft.Colors.RED_700)
            return
        expense_name = expense_dropdown.value
        if not expense_name or expense_name not in expense_items:
            show_message("Выберите статью расходов.", ft.Colors.ORANGE_800)
            return
        try:
            amount = parse_amount(outgoing_amount_field.value, "Сумма списания")
            amount_to_cents(amount)
            if amount <= 0:
                raise ValueError("Сумма списания должна быть больше 0.")
        except ValueError as error:
            show_message(str(error), ft.Colors.RED_700)
            return
        comment = outgoing_comment_field.value or ""
        confirmation = ft.AlertDialog(
            modal=True,
            title=ft.Text("Подтверждение списания"),
            content=ft.Text(
                f"Провести списание {format_money(amount)} по статье "
                f"«{expense_name}» для магазина «{selected_city}»?"
            ),
            actions=[
                ft.TextButton("Отмена", on_click=lambda _: page.close(confirmation)),
                ft.FilledButton(
                    "Провести",
                    on_click=lambda _: confirm_outgoing(
                        confirmation,
                        selected_city,
                        expense_items[expense_name],
                        amount,
                        comment,
                    ),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.open(confirmation)

    async def confirm_outgoing(dialog, city, expense_meta, amount, comment):
        page.close(dialog)
        set_loading(True, "Провожу исходящий платёж…")
        try:
            await asyncio.to_thread(
                MoySkladApiClient(token).create_outgoing_payment,
                city,
                expense_meta,
                amount,
                comment,
            )
        except (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            status_label.value = f"Ошибка списания: {error}"
            status_label.color = ft.Colors.RED_700
            show_message(str(error), ft.Colors.RED_700)
        else:
            outgoing_amount_field.value = ""
            outgoing_comment_field.value = ""
            status_label.value = "Исходящий платёж создан"
            status_label.color = ft.Colors.GREEN_700
            show_message("Списание проведено", ft.Colors.GREEN_700)
        finally:
            set_loading(False)

    def open_settings(_event=None):
        token_field = ft.TextField(
            label="API-токен МойСклад",
            value=token,
            password=True,
            can_reveal_password=True,
            autofocus=True,
        )
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Настройки подключения"),
            content=ft.Container(content=token_field, width=360),
            actions=[
                ft.TextButton("Отмена", on_click=lambda _: page.close(dialog)),
                ft.FilledButton(
                    "Сохранить",
                    on_click=lambda _: save_token(dialog, token_field.value),
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        page.open(dialog)

    def save_token(dialog, value):
        nonlocal token
        new_token = str(value or "").strip()
        if not new_token:
            show_message("API-токен не может быть пустым.", ft.Colors.RED_700)
            return
        page.client_storage.set(TOKEN_STORAGE_KEY, new_token)
        token = new_token
        page.close(dialog)
        show_message("API-токен сохранён на устройстве.", ft.Colors.GREEN_700)

    def update_denomination_total(_event=None):
        total = 0
        for denomination in CASH_DENOMINATIONS:
            entry = denomination_entries[denomination]
            try:
                count = int(entry.value or "0")
                if count < 0:
                    count = 0
            except ValueError:
                count = 0
            subtotal = denomination * count
            total += subtotal
            denomination_subtotals[denomination].value = (
                f"= {subtotal:,}".replace(",", " ") + " ₽"
            )
            update_control(denomination_subtotals[denomination])
        total_control = denomination_total_ref["control"]
        if total_control is not None:
            total_control.value = f"Итого: {total:,}".replace(",", " ") + " ₽"
            update_control(total_control)

    def clear_denominations(_event=None):
        for entry in denomination_entries.values():
            entry.value = ""
            update_control(entry)
        update_denomination_total()

    def open_money_calculator(_event=None):
        rows = []
        for denomination in CASH_DENOMINATIONS:
            entry = ft.TextField(
                value="",
                width=74,
                text_align=ft.TextAlign.CENTER,
                keyboard_type=ft.KeyboardType.NUMBER,
                dense=True,
                on_change=update_denomination_total,
            )
            subtotal = ft.Text("= 0 ₽", width=112, text_align=ft.TextAlign.RIGHT)
            denomination_entries[denomination] = entry
            denomination_subtotals[denomination] = subtotal
            rows.append(
                ft.Row(
                    [
                        ft.Text(f"{denomination} ₽ :", width=86),
                        entry,
                        subtotal,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                )
            )
        denomination_total = ft.Text(
            "Итого: 0 ₽",
            size=24,
            weight=ft.FontWeight.BOLD,
            text_align=ft.TextAlign.CENTER,
        )
        denomination_total_ref["control"] = denomination_total
        sheet = ft.BottomSheet(
            content=ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text(
                                    "Денежный калькулятор",
                                    size=20,
                                    weight=ft.FontWeight.BOLD,
                                    expand=True,
                                ),
                                ft.IconButton(
                                    ft.Icons.CLOSE,
                                    tooltip="Закрыть",
                                    on_click=lambda _: page.close(sheet),
                                ),
                            ]
                        ),
                        ft.Column(rows, spacing=8, scroll=ft.ScrollMode.AUTO, expand=True),
                        ft.Divider(),
                        denomination_total,
                        ft.FilledButton(
                            "Очистить",
                            icon=ft.Icons.CLEAR,
                            on_click=clear_denominations,
                            width=320,
                        ),
                    ],
                    tight=True,
                    spacing=12,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                padding=20,
                height=560,
                width=min(page.width or 420, 480),
            ),
            show_drag_handle=True,
            is_scroll_controlled=True,
        )
        page.open(sheet)

    async def on_stock_category(report_name):
        if not require_city():
            return
        if not token:
            show_message("Добавьте API-токен в настройках подключения.", ft.Colors.RED_700)
            return
        city = selected_city
        set_loading(True, f"Загружаю остатки: {report_name}…")
        try:
            rows = await asyncio.to_thread(
                MoySkladApiClient(token).get_stock_rows,
                city,
                report_name,
            )
        except (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            show_message(str(error), ft.Colors.RED_700)
            status_label.value = f"Ошибка загрузки остатков: {error}"
            status_label.color = ft.Colors.RED_700
        else:
            product_list = ft.ListView(
                controls=[
                    ft.ListTile(
                        title=ft.Text(name),
                        trailing=ft.Text(format_amount(quantity)),
                    )
                    for name, quantity in rows
                ],
                spacing=2,
                height=420,
            )
            if not rows:
                product_list.controls = [ft.Text("Ненулевых остатков не найдено.")]
            dialog = ft.AlertDialog(
                modal=True,
                title=ft.Text(f"{report_name} · {city}"),
                content=ft.Container(content=product_list, width=420, height=440),
                actions=[ft.TextButton("Закрыть", on_click=lambda _: page.close(dialog))],
            )
            page.open(dialog)
            status_label.value = f"Остатки загружены: {report_name}"
            status_label.color = ft.Colors.GREEN_700
        finally:
            set_loading(False)

    web_cash_field = ft.TextField(
        label="Наличные Веб",
        value="0",
        read_only=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix_text="₽ ",
    )
    retail_cash_field = ft.TextField(
        label="Наличные Пр.Касса",
        value="0",
        read_only=True,
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix_text="₽ ",
    )
    remaining_field = ft.TextField(
        label="Инкассировано",
        value="0",
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix_text="₽ ",
        on_change=update_total,
    )
    total_label = ft.Text(
        "0,00 ₽",
        size=30,
        weight=ft.FontWeight.BOLD,
        text_align=ft.TextAlign.CENTER,
    )
    payment_switch = ft.Switch(value=False, disabled=True)
    payment_status = ft.Text("вх. платеж не создан", color=ft.Colors.RED_700)
    status_label = ft.Text("Выберите магазин, чтобы загрузить данные.", size=13)
    progress_ring = ft.ProgressRing(visible=False, width=22, height=22)
    create_incoming_button = ft.FilledButton(
        "Создать входящий платёж",
        icon=ft.Icons.ADD_CARD,
        on_click=on_create_incoming,
        expand=True,
        disabled=True,
    )
    refresh_button = ft.IconButton(
        icon=ft.Icons.REFRESH,
        tooltip="Обновить данные из МойСклад",
        on_click=on_refresh,
    )
    expense_dropdown = ft.Dropdown(
        label="Статья расходов",
        options=[],
        expand=True,
    )
    income_dropdown = ft.Dropdown(
        label="Статья дохода",
        options=[],
        expand=True,
    )
    outgoing_amount_field = ft.TextField(
        label="Сумма списания",
        keyboard_type=ft.KeyboardType.NUMBER,
        prefix_text="₽ ",
    )
    outgoing_comment_field = ft.TextField(
        label="Комментарий",
        multiline=True,
        min_lines=2,
        max_lines=4,
    )

    def build_card(title, controls, icon):
        return ft.Card(
            content=ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Icon(icon, color=ft.Colors.ORANGE_800),
                                ft.Text(title, size=17, weight=ft.FontWeight.BOLD),
                            ]
                        ),
                        *controls,
                    ],
                    spacing=14,
                ),
                padding=18,
            ),
            elevation=2,
        )

    cash_tab = ft.ListView(
        controls=[
            build_card(
                "Наличные в кассе",
                [
                    web_cash_field,
                    retail_cash_field,
                    remaining_field,
                    income_dropdown,
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text("Итого к сдаче", size=15),
                                total_label,
                            ],
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        padding=16,
                        bgcolor=ft.Colors.BLUE_GREY_50,
                        border_radius=12,
                    ),
                    ft.Row(
                        [
                            payment_switch,
                            payment_status,
                        ],
                        spacing=8,
                    ),
                    ft.Row(
                        [create_incoming_button],
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                    ft.FilledTonalButton(
                        "Денежный калькулятор",
                        icon=ft.Icons.CALCULATE_OUTLINED,
                        on_click=open_money_calculator,
                        expand=True,
                    ),
                ],
                ft.Icons.POINT_OF_SALE,
            ),
        ],
        spacing=12,
        padding=16,
        expand=True,
    )

    stock_controls = []
    for report_name, _groups in STOCK_REPORTS:
        async def open_category(_event, name=report_name):
            await on_stock_category(name)

        stock_controls.append(
            ft.Container(
                content=ft.FilledTonalButton(
                    report_name,
                    icon=ft.Icons.INVENTORY_2_OUTLINED,
                    on_click=open_category,
                    expand=True,
                ),
                col={"xs": 6, "md": 3},
            )
        )
    stock_tab = ft.ListView(
        controls=[
            ft.Text("Товарные остатки", size=20, weight=ft.FontWeight.BOLD),
            ft.Text("Выберите категорию для просмотра ненулевых остатков."),
            ft.ResponsiveRow(controls=stock_controls, spacing=10, run_spacing=10),
        ],
        spacing=12,
        padding=16,
        expand=True,
    )

    expense_tab = ft.ListView(
        controls=[
            build_card(
                "Списания (исходящий платёж)",
                [
                    expense_dropdown,
                    outgoing_amount_field,
                    outgoing_comment_field,
                    ft.FilledButton(
                        "Провести списание",
                        icon=ft.Icons.PAYMENTS_OUTLINED,
                        on_click=on_create_outgoing,
                        expand=True,
                    ),
                ],
                ft.Icons.MONEY_OFF,
            ),
            ft.Text("Контрагент платежа: «Расходы <Город>».", size=13),
        ],
        spacing=12,
        padding=16,
        expand=True,
    )

    page_content = ft.Container(expand=True)
    tabs = [cash_tab, stock_tab, expense_tab]

    def on_navigation_change(event):
        page_content.content.controls[0] = tabs[event.control.selected_index]
        page.update()

    city_dropdown = ft.Dropdown(
        value=STORE_PLACEHOLDER,
        options=[
            ft.dropdown.Option(STORE_PLACEHOLDER, STORE_PLACEHOLDER),
            *[ft.dropdown.Option(city, city) for city in CITIES],
        ],
        width=180,
        text_size=13,
        on_change=on_city_change,
    )
    page.appbar = ft.AppBar(
        title=ft.Text("KS-MS", weight=ft.FontWeight.BOLD),
        actions=[
            city_dropdown,
            refresh_button,
            ft.IconButton(
                ft.Icons.SETTINGS,
                tooltip="Настройки API-токена",
                on_click=open_settings,
            ),
        ],
    )
    page.navigation_bar = ft.NavigationBar(
        selected_index=0,
        on_change=on_navigation_change,
        destinations=[
            ft.NavigationBarDestination(
                icon=ft.Icons.POINT_OF_SALE_OUTLINED,
                selected_icon=ft.Icons.POINT_OF_SALE,
                label="Наличные",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.INVENTORY_2_OUTLINED,
                selected_icon=ft.Icons.INVENTORY_2,
                label="Остатки",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.MONEY_OFF,
                selected_icon=ft.Icons.MONEY_OFF,
                label="Списания",
            ),
        ],
    )
    page_content.content = ft.Column(
        [
            cash_tab,
            status_label,
            ft.Row([progress_ring], alignment=ft.MainAxisAlignment.CENTER),
        ],
        expand=True,
    )
    page.add(page_content)
    page.update()


if __name__ == "__main__":
    ft.app(target=main)
