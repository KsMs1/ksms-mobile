import io
import json
import unittest
from unittest.mock import patch

import requests

from api import index
from mobile_pwa import server


class FakeSession:
    def __init__(self):
        self.trust_env = True
        self.closed = False
        self.headers = {}

    def close(self):
        self.closed = True


class FakeApi:
    def __init__(self, token):
        self.token = token
        self.session = FakeSession()


class TimeoutSession(FakeSession):
    def __init__(self):
        super().__init__()
        self.timeouts = []

    def get(self, *args, **kwargs):
        self.timeouts.append(kwargs["timeout"])
        raise requests.Timeout()

    def post(self, *args, **kwargs):
        self.timeouts.append(kwargs["timeout"])
        raise requests.Timeout()


class ApiHandlerTests(unittest.TestCase):
    def setUp(self):
        self.clients = []

        def create_client(token):
            client = FakeApi(token)
            self.clients.append(client)
            return client

        self.client_factory = create_client

    def request(self, method, path, body=b"", headers=None):
        with patch.object(index, "_new_api_client", self.client_factory):
            return index.handle_api_request(method, path, headers, body)

    def test_health_is_public_json(self):
        status, payload = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["cities"])
        self.assertEqual(self.clients, [])

    def test_employees_accept_bearer_token_and_use_secure_client(self):
        with patch.object(index, "list_employees", return_value=[{"id": "e1"}]):
            status, payload = self.request(
                "GET",
                "/api/employees",
                headers={"Authorization": "Bearer test-token"},
            )
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"employees": [{"id": "e1"}]})
        self.assertEqual(self.clients[0].token, "test-token")
        self.assertTrue(self.clients[0].session.closed)

    def test_api_client_uses_bearer_header_and_disables_environment_proxy(self):
        session = FakeSession()
        index.MoySkladApiClient("test-token", session=session)
        self.assertEqual(
            session.headers["Authorization"],
            "Bearer test-token",
        )
        client = FakeApi("test-token")
        with patch.object(index, "MoySkladApiClient", return_value=client):
            index._new_api_client("test-token")
        self.assertFalse(client.session.trust_env)

    def test_mobile_entrypoints_configure_eight_second_timeout(self):
        client = FakeApi("test-token")
        with patch.object(index, "MoySkladApiClient", return_value=client) as factory:
            index._new_api_client("test-token")
        factory.assert_called_once_with("test-token", timeout=8)
        self.assertFalse(client.session.trust_env)

        with patch.object(server, "MoySkladApiClient", return_value=client) as factory:
            handler = object.__new__(server.MobilePwaHandler)
            handler._api_client("test-token")
        factory.assert_called_once_with("test-token", timeout=8)
        self.assertFalse(client.session.trust_env)

    def test_api_get_and_post_use_timeout_and_return_requested_message(self):
        session = TimeoutSession()
        client = index.MoySkladApiClient("test-token", session=session, timeout=8)
        expected = (
            "Сервер МойСклад не ответил за 8 сек "
            "(возможно, блокировка зарубежного IP Vercel)"
        )
        for request in (
            lambda: client.get_json("entity/employee"),
            lambda: client.post_json("entity/paymentout", {}),
        ):
            with self.subTest(request=request):
                with self.assertRaises(RuntimeError) as error:
                    request()
                self.assertEqual(str(error.exception), expected)
        self.assertEqual(session.timeouts, [8, 8])

    def test_x_api_token_is_supported(self):
        with patch.object(index, "list_employees", return_value=[]):
            status, _ = self.request(
                "GET",
                "/api/employees",
                headers={"X-API-Token": "test-token"},
            )
        self.assertEqual(status, 200)
        self.assertEqual(self.clients[0].token, "test-token")

    def test_both_balance_routes_share_handler(self):
        for path in ("/api/balances", "/api/cash-balances"):
            with self.subTest(path=path):
                with patch.object(index, "load_cash_balances", return_value=[]):
                    status, payload = self.request(
                        "POST",
                        path,
                        b'{"day":"2026-12-17"}',
                        {"X-API-Token": "test-token"},
                    )
                self.assertEqual(status, 200)
                self.assertEqual(payload, {"balances": []})

    def test_transfer_returns_expected_payload(self):
        with patch.object(
            index,
            "create_transfer",
            return_value={"name": "P-42", "sum": 12500},
        ) as create_transfer:
            status, payload = self.request(
                "POST",
                "/api/transfer",
                b'{"amount":"125"}',
                {"Authorization": "Bearer test-token"},
            )
        self.assertEqual(status, 201)
        self.assertEqual(payload["name"], "P-42")
        self.assertEqual(payload["sum"], "125")
        create_transfer.assert_called_once()

    def test_invalid_json_and_wrong_methods_are_json_errors(self):
        invalid_status, invalid_payload = self.request(
            "POST",
            "/api/transfer",
            b"{",
            {"X-API-Token": "test-token"},
        )
        method_status, method_payload = self.request("POST", "/api/employees")
        self.assertEqual(invalid_status, 400)
        self.assertIsInstance(invalid_payload["error"], str)
        self.assertEqual(method_status, 405)
        self.assertIsInstance(method_payload["error"], str)

    def test_missing_token_unknown_route_and_upstream_failure(self):
        missing_status, missing_payload = self.request("GET", "/api/employees")
        unknown_status, unknown_payload = self.request("GET", "/api/unknown")
        with patch.object(index, "list_employees", side_effect=RuntimeError("upstream")):
            upstream_status, upstream_payload = self.request(
                "GET",
                "/api/employees",
                headers={"X-API-Token": "test-token"},
            )
        self.assertEqual(missing_status, 401)
        self.assertEqual(unknown_status, 404)
        self.assertEqual(upstream_status, 502)
        for payload in (missing_payload, unknown_payload, upstream_payload):
            self.assertIsInstance(payload["error"], str)

    def test_unexpected_error_is_still_json(self):
        with patch.object(index, "list_employees", side_effect=OSError("internal")):
            status, payload = self.request(
                "GET",
                "/api/employees",
                headers={"X-API-Token": "test-token"},
            )
        self.assertEqual(status, 500)
        self.assertEqual(payload, {"error": "Internal server error."})

    def test_wsgi_rewrite_route_returns_json(self):
        response = {}

        def start_response(status, headers):
            response["status"] = status
            response["headers"] = dict(headers)

        result = index.app(
            {
                "REQUEST_METHOD": "GET",
                "PATH_INFO": "/api",
                "QUERY_STRING": "path=health",
                "CONTENT_LENGTH": "0",
                "wsgi.input": io.BytesIO(b""),
            },
            start_response,
        )
        self.assertEqual(response["status"], "200 OK")
        payload = json.loads(result[0].decode("utf-8"))
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["cities"])

    def test_wsgi_api_errors_are_json(self):
        response = {}

        def start_response(status, headers):
            response["status"] = status
            response["headers"] = dict(headers)

        result = index.app(
            {
                "REQUEST_METHOD": "GET",
                "PATH_INFO": "/api",
                "QUERY_STRING": "path=unknown",
                "CONTENT_LENGTH": "0",
                "wsgi.input": io.BytesIO(b""),
            },
            start_response,
        )
        self.assertEqual(response["status"], "404 Not Found")
        self.assertEqual(
            response["headers"]["Content-Type"],
            "application/json; charset=utf-8",
        )
        self.assertIsInstance(
            json.loads(result[0].decode("utf-8"))["error"],
            str,
        )


if __name__ == "__main__":
    unittest.main()
