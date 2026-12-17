import base64
import json
import unittest
from unittest.mock import patch

from yandex_function import index


class FakeSession:
    def __init__(self):
        self.trust_env = True
        self.closed = False

    def close(self):
        self.closed = True


class FakeApi:
    def __init__(self, token):
        self.token = token
        self.session = FakeSession()


class YandexFunctionTests(unittest.TestCase):
    def test_options_response_has_required_cors_headers(self):
        response = index.handler({"httpMethod": "OPTIONS"}, None)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(response["body"], "")
        self.assertEqual(
            response["headers"],
            {
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
                "Access-Control-Allow-Headers": (
                    "Content-Type, Authorization, X-Ms-Token, X-API-Token"
                ),
                "Content-Type": "application/json; charset=utf-8",
            },
        )
        self.assertIs(response["headers"], index.CORS_HEADERS)

    def test_headers_are_case_insensitive_and_bearer_auth_works(self):
        client = FakeApi("secret")
        with (
            patch.object(index, "_new_api_client", return_value=client),
            patch.object(index, "list_employees", return_value=[{"id": "e1"}]),
        ):
            response = index.handler(
                {
                    "httpMethod": "GET",
                    "path": "/ignored",
                    "queryStringParameters": {"route": "/api/employees"},
                    "headers": {"aUtHoRiZaTiOn": "Bearer secret"},
                },
                None,
            )
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"]), {"employees": [{"id": "e1"}]})
        self.assertTrue(client.session.closed)

    def test_x_ms_token_and_transfer_route(self):
        client = FakeApi("secret")
        with (
            patch.object(index, "_new_api_client", return_value=client),
            patch.object(
                index,
                "create_transfer",
                return_value={"name": "P-42", "sum": 12500},
            ) as create_transfer,
        ):
            response = index.handler(
                {
                    "httpMethod": "POST",
                    "path": "/ignored",
                    "queryStringParameters": {"route": "/api/transfer"},
                    "headers": {"X-Ms-Token": "secret"},
                    "body": '{"amount":"125"}',
                },
                None,
            )
        self.assertEqual(response["statusCode"], 201)
        self.assertEqual(json.loads(response["body"])["name"], "P-42")
        create_transfer.assert_called_once()

    def test_timeout_error_is_json_and_has_cors(self):
        with (
            patch.object(index, "_new_api_client", return_value=FakeApi("secret")),
            patch.object(
                index,
                "list_employees",
                side_effect=RuntimeError(
                    "Сервер МойСклад не ответил за 8 сек "
                    "(возможно, блокировка зарубежного IP Vercel)"
                ),
            ),
        ):
            response = index.handler(
                {
                    "httpMethod": "GET",
                    "path": "/api/employees",
                    "headers": {"X-Ms-Token": "secret"},
                },
                None,
            )
        self.assertEqual(response["statusCode"], 502)
        self.assertIs(response["headers"], index.CORS_HEADERS)
        self.assertIn("8 сек", json.loads(response["body"])["error"])


    def test_all_error_responses_include_cors_headers(self):
        unknown_route = index.handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {"route": "/api/missing"},
            },
            None,
        )
        missing_token = index.handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {"route": "/api/employees"},
            },
            None,
        )
        for response in (unknown_route, missing_token):
            self.assertIs(response["headers"], index.CORS_HEADERS)

    def test_route_falls_back_to_url_then_path(self):
        for event in (
            {"httpMethod": "GET", "url": "https://example.test/api/health"},
            {"httpMethod": "GET", "path": "/api/health"},
        ):
            with self.subTest(event=event):
                response = index.handler(event, None)
                self.assertEqual(response["statusCode"], 200)
                self.assertIs(response["headers"], index.CORS_HEADERS)

    def test_function_url_query_route_and_empty_route(self):
        javascript = index.handler(
            {
                "httpMethod": "GET",
                "url": "https://functions.yandexcloud.net/id?route=%2Fapp.js",
            },
            None,
        )
        index_page = index.handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {"route": ""},
                "path": "/function-id",
            },
            None,
        )
        function_root = index.handler(
            {"httpMethod": "GET", "path": "/function-id"},
            None,
        )
        self.assertEqual(javascript["statusCode"], 200)
        self.assertIn("application/javascript", javascript["headers"]["Content-Type"])
        self.assertEqual(index_page["statusCode"], 200)
        self.assertIn("text/html", index_page["headers"]["Content-Type"])
        self.assertEqual(function_root["statusCode"], 200)
        self.assertIn("text/html", function_root["headers"]["Content-Type"])

    def test_function_serves_embedded_html_javascript_and_png(self):
        html = index.handler({"httpMethod": "GET", "path": "/"}, None)
        resources = {
            "app.js": "application/javascript",
            "styles.css": "text/css",
            "manifest.json": "application/manifest+json",
            "sw.js": "application/javascript",
        }
        for filename, expected_type in resources.items():
            with self.subTest(filename=filename):
                response = index.handler(
                    {
                        "httpMethod": "GET",
                        "queryStringParameters": {"file": filename},
                    },
                    None,
                )
                self.assertEqual(response["statusCode"], 200)
                self.assertIn(expected_type, response["headers"]["Content-Type"])
                self.assertFalse(response.get("isBase64Encoded", False))
        png = index.handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {"route": "/icons/icon-192.png"},
            },
            None,
        )
        self.assertEqual(html["statusCode"], 200)
        self.assertIn("text/html", html["headers"]["Content-Type"])
        self.assertIn("?route=%2Fapp.js", html["body"])
        self.assertEqual(png["statusCode"], 200)
        self.assertTrue(png["isBase64Encoded"])
        self.assertEqual(png["headers"]["Content-Type"], "image/png")
        self.assertTrue(base64.b64decode(png["body"]).startswith(b"\x89PNG\r\n\x1a\n"))

    def test_static_paths_are_confined_and_not_api_proxies(self):
        traversal = index.handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {"route": "/../requirements.txt"},
            },
            None,
        )
        missing = index.handler(
            {
                "httpMethod": "GET",
                "queryStringParameters": {"route": "/missing.css"},
            },
            None,
        )
        self.assertEqual(traversal["statusCode"], 404)
        self.assertEqual(missing["statusCode"], 404)
        self.assertEqual(traversal["headers"], index.CORS_HEADERS)


if __name__ == "__main__":
    unittest.main()
