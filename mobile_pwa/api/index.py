"""Vercel API entrypoint for the KS-MS Mobile PWA."""

import hmac
import json
import os
import sys
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

MOBILE_PWA_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = MOBILE_PWA_ROOT.parent
for search_path in (str(MOBILE_PWA_ROOT), str(PROJECT_ROOT)):
    if search_path not in sys.path:
        sys.path.insert(0, search_path)

from moysklad_api import MoySkladApiClient  # noqa: E402
from server import (  # noqa: E402
    CITIES,
    MAX_REQUEST_BYTES,
    cents_to_amount,
    create_transfer,
    list_employees,
    load_cash_balances,
)

ROUTE_METHODS = {
    "/api/health": {"GET"},
    "/api/employees": {"GET"},
    "/api/balances": {"POST"},
    "/api/cash-balances": {"POST"},
    "/api/transfer": {"POST"},
}


class RequestPayloadError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _resolve_path(path, query_string=""):
    path = urlsplit(path).path
    if path in {"/api", "/api/index"}:
        routed_path = parse_qs(query_string).get("path", [""])[0].strip("/")
        if routed_path:
            return f"/api/{routed_path}"
    return path


def _error(status, message):
    return status, {"error": str(message)}


def _get_token(headers):
    authorization = headers.get("authorization", "")
    scheme, separator, token = authorization.partition(" ")
    if separator and scheme.casefold() == "bearer":
        token = token.strip()
    else:
        token = headers.get("x-api-token", "").strip()
        token_scheme, token_separator, token_value = token.partition(" ")
        if token_separator and token_scheme.casefold() == "bearer":
            token = token_value.strip()
    if not token or "\r" in token or "\n" in token:
        return ""
    return token


def _read_payload(body):
    if len(body) > MAX_REQUEST_BYTES:
        raise RequestPayloadError("Request body exceeds the allowed size.", 413)
    try:
        payload = json.loads(body.decode("utf-8") if body else "{}")
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RequestPayloadError("Request body must contain valid JSON.") from error
    if not isinstance(payload, dict):
        raise RequestPayloadError("Expected a JSON object.")
    return payload


def _new_api_client(token):
    client = MoySkladApiClient(token, timeout=8)
    client.session.trust_env = False
    return client


def handle_api_request(method, path, headers=None, body=b"", query_string=""):
    """Return a JSON API response as a (status, payload) pair."""
    method = method.upper()
    headers = {
        str(name).casefold(): str(value)
        for name, value in (headers or {}).items()
    }
    path = _resolve_path(path, query_string)

    if path not in ROUTE_METHODS:
        return _error(404, "API route not found.")
    if method not in ROUTE_METHODS[path]:
        return _error(405, "Method not allowed.")
    if path == "/api/health":
        return 200, {"status": "ok", "cities": list(CITIES)}

    configured_access_key = os.environ.get("KSMS_PWA_ACCESS_KEY", "").strip()
    if configured_access_key and not hmac.compare_digest(
        headers.get("x-pwa-access-key", "").encode("utf-8"),
        configured_access_key.encode("utf-8"),
    ):
        return _error(401, "Invalid server access key.")

    token = _get_token(headers)
    if not token:
        return _error(401, "Provide a MoySklad API token.")

    try:
        payload = _read_payload(body) if method == "POST" else {}
    except RequestPayloadError as error:
        return _error(error.status, error)

    client = None
    try:
        client = _new_api_client(token)
        if path == "/api/employees":
            return 200, {"employees": list_employees(client)}
        if path in {"/api/balances", "/api/cash-balances"}:
            return 200, {"balances": load_cash_balances(client, payload.get("day"))}
        payment = create_transfer(client, payload)
        return 201, {
            "name": str(payment.get("name") or payment.get("id") or ""),
            "sum": str(cents_to_amount(payment.get("sum"), "sum")),
            "message": "Outgoing payment created.",
        }
    except ValueError as error:
        return _error(400, error)
    except RuntimeError as error:
        return _error(502, error)
    except Exception:
        return _error(500, "Internal server error.")
    finally:
        if client is not None:
            client.session.close()


def app(environ, start_response):
    """WSGI application loaded by Vercel's Python runtime."""
    try:
        content_length = int(environ.get("CONTENT_LENGTH") or "0")
    except ValueError:
        status, payload = _error(400, "Invalid Content-Length.")
    else:
        if content_length < 0:
            status, payload = _error(400, "Invalid Content-Length.")
        elif content_length > MAX_REQUEST_BYTES:
            status, payload = _error(413, "Request body exceeds the allowed size.")
        else:
            body = environ["wsgi.input"].read(content_length) if content_length else b""
            headers = {
                name[5:].replace("_", "-"): value
                for name, value in environ.items()
                if name.startswith("HTTP_")
            }
            if environ.get("CONTENT_TYPE"):
                headers["Content-Type"] = environ["CONTENT_TYPE"]
            status, payload = handle_api_request(
                environ.get("REQUEST_METHOD", "GET"),
                environ.get("PATH_INFO", "/"),
                headers,
                body,
                environ.get("QUERY_STRING", ""),
            )

    response_body = json.dumps(
        payload,
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    start_response(
        f"{status} {HTTPStatus(status).phrase}",
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(response_body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )
    return [response_body]
