import unittest

from mobile_pwa.server import (
    _cash_row_for_city,
    _find_office_counterparty_and_account,
    create_transfer,
)


class FakeApi:
    def __init__(self):
        self.posted = None

    def get_json(self, path, params=None):
        fixtures = {
            "entity/organization": [
                {
                    "name": "Михайловка",
                    "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/organization/org-1"},
                }
            ],
            "entity/organization/org-1/accounts": [
                {
                    "name": "Наличные Михайловка",
                    "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/organizationaccount/org-account-1"},
                }
            ],
            "entity/expenseitem": [
                {
                    "name": "Перемещение",
                    "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/expenseitem/expense-1"},
                }
            ],
            "entity/paymentout": [
                {
                    "agent": {
                        "name": "ИП Чаплиев Артем Валерьевич",
                        "inn": "344599541037",
                        "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/counterparty/agent-1"},
                    },
                    "agentAccount": {
                        "name": "Наличка ОФИС",
                        "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/counterpartyaccount/agent-account-1"},
                    },
                }
            ],
            "entity/project": [
                {
                    "name": "Михайловка",
                    "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/project/project-1"},
                }
            ],
        }
        rows = fixtures.get(path, [])
        if path == "entity/counterparty":
            return {"rows": []}
        return {"rows": rows}

    def get_all_entities(self, path):
        if path == "employee":
            return [
                {
                    "name": "Иванов Иван",
                    "meta": {
                        "href": "https://api.moysklad.ru/api/remap/1.2/entity/employee/employee-1",
                        "type": "employee",
                        "mediaType": "application/json",
                    },
                }
            ]
        return []

    def post_json(self, path, body):
        self.posted = (path, body)
        return {"name": "00042", "sum": body["sum"]}


class CashBalanceTests(unittest.TestCase):
    def test_selects_city_cash_account_and_ignores_other_city(self):
        rows = [
            {
                "account": {"name": "Наличные Ижевск", "accountNumber": ""},
                "balance": 50000,
            },
            {
                "account": {"name": "Наличные Михайловка", "accountNumber": ""},
                "balance": 12345,
            },
        ]
        self.assertEqual(
            _cash_row_for_city("Михайловка", rows)["balance"],
            12345,
        )

    def test_ambiguous_city_accounts_fail_closed(self):
        rows = [
            {
                "account": {"name": "Наличные Михайловка", "accountNumber": ""},
                "balance": 100,
            },
            {
                "account": {"name": "Наличные Михайловка", "accountNumber": ""},
                "balance": 200,
            },
        ]
        with self.assertRaisesRegex(RuntimeError, "не удалось определить однозначно"):
            _cash_row_for_city("Михайловка", rows)

    def test_selects_borisoglebsk_branch_cash_register(self):
        rows = [
            {
                "account": {
                    "name": "Борисоглебск (ИП Лифановский)",
                    "accountNumber": "",
                },
                "balance": 5000,
            },
            {
                "account": {"name": "Наличные Ижевск", "accountNumber": ""},
                "balance": 9000,
            },
        ]
        self.assertEqual(
            _cash_row_for_city("Борисоглебск", rows)["balance"],
            5000,
        )


class ReceiverFallbackTests(unittest.TestCase):
    def test_prefers_entrepreneur_with_office_account(self):
        class CandidateApi:
            def get_json(self, path, params=None):
                if path == "entity/paymentout":
                    return {"rows": []}
                if path == "entity/counterparty":
                    return {
                        "rows": [
                            {
                                "name": "Чаплиев Артем Валерьевич",
                                "companyType": "individual",
                                "inn": "344599541038",
                                "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/counterparty/person"},
                            },
                            {
                                "name": "ИП Чаплиев Артем Валерьевич",
                                "companyType": "entrepreneur",
                                "inn": "344599541037",
                                "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/counterparty/ip"},
                            },
                        ],
                    }
                if path.endswith("/person/accounts"):
                    return {"rows": []}
                if path.endswith("/ip/accounts"):
                    return {
                        "rows": [
                            {
                                "name": "Касса",
                                "bankName": "Наличка ОФИС",
                                "meta": {"href": "https://api.moysklad.ru/api/remap/1.2/entity/counterpartyaccount/office"},
                            }
                        ],
                    }
                raise AssertionError(f"Unexpected API path: {path}")

        agent, account = _find_office_counterparty_and_account(CandidateApi())
        self.assertEqual(_entity_href_for_test(agent).rsplit("/", 1)[-1], "ip")
        self.assertEqual(_entity_href_for_test(account).rsplit("/", 1)[-1], "office")


class TransferTests(unittest.TestCase):
    def test_transfer_uses_fixed_receiver_account_and_amount(self):
        api = FakeApi()
        payment = create_transfer(
            api,
            {
                "city": "Михайловка",
                "employee_id": "employee-1",
                "amount": "125,50",
                "comment": "перемещение ДС тест",
            },
        )

        self.assertEqual(payment["name"], "00042")
        endpoint, body = api.posted
        self.assertEqual(endpoint, "entity/paymentout")
        self.assertEqual(body["sum"], 12550)
        self.assertEqual(body["agent"]["meta"]["href"].rsplit("/", 1)[-1], "agent-1")
        self.assertEqual(
            body["agentAccount"]["meta"]["href"].rsplit("/", 1)[-1],
            "agent-account-1",
        )
        self.assertEqual(body["owner"]["meta"]["href"].rsplit("/", 1)[-1], "employee-1")
        self.assertEqual(body["expenseItem"]["meta"]["href"].rsplit("/", 1)[-1], "expense-1")
        self.assertEqual(body["project"]["meta"]["href"].rsplit("/", 1)[-1], "project-1")
        self.assertEqual(body["paymentPurpose"], "перемещение ДС тест")
        self.assertEqual(body["description"], "перемещение ДС тест")
        self.assertTrue(body["applicable"])

    def test_unknown_employee_is_rejected_before_payment(self):
        api = FakeApi()
        with self.assertRaisesRegex(ValueError, "сотрудник не найден"):
            create_transfer(
                api,
                {
                    "city": "Михайловка",
                    "employee_id": "unknown",
                    "amount": "100",
                    "comment": "",
                },
            )
        self.assertIsNone(api.posted)


def _entity_href_for_test(entity):
    return entity["meta"]["href"]


if __name__ == "__main__":
    unittest.main()
