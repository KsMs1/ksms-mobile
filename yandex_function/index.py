"""HTTP-trigger entrypoint for the KS-MS Mobile Yandex Cloud Function."""

import base64
import binascii
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

FUNCTION_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = FUNCTION_ROOT.parent
if (FUNCTION_ROOT / "server.py").is_file():
    sys.path.insert(0, str(FUNCTION_ROOT))
else:
    sys.path.insert(0, str(PROJECT_ROOT))
    sys.path.insert(0, str(PROJECT_ROOT / "mobile_pwa"))

from moysklad_api import MoySkladApiClient  # noqa: E402
from server import (  # noqa: E402
    CITIES,
    MAX_REQUEST_BYTES,
    cents_to_amount,
    create_transfer,
    list_employees,
    load_cash_balances,
)

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Authorization, X-Ms-Token, X-API-Token",
    "Content-Type": "application/json; charset=utf-8",
}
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


def _response(status, payload):
    body = payload if isinstance(payload, str) else json.dumps(
        payload,
        ensure_ascii=True,
        allow_nan=False,
    )
    return {
        "statusCode": status,
        "headers": CORS_HEADERS,
        "body": body,
    }


def _read_payload(event):
    body = event.get("body")
    if not body:
        return {}
    if isinstance(body, dict):
        encoded_body = json.dumps(body).encode("utf-8")
        if len(encoded_body) > MAX_REQUEST_BYTES:
            raise RequestPayloadError("Request body exceeds the allowed size.", 413)
        return body
    if isinstance(body, bytes):
        body_bytes = body
    else:
        body_bytes = str(body).encode("utf-8")
    if event.get("isBase64Encoded"):
        try:
            body_bytes = base64.b64decode(body_bytes, validate=True)
        except (binascii.Error, ValueError) as error:
            raise RequestPayloadError("Request body must contain valid JSON.") from error
    if len(body_bytes) > MAX_REQUEST_BYTES:
        raise RequestPayloadError("Request body exceeds the allowed size.", 413)
    try:
        payload = json.loads(body_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RequestPayloadError("Request body must contain valid JSON.") from error
    if not isinstance(payload, dict):
        raise RequestPayloadError("Expected a JSON object.")
    return payload


def _get_token(headers_lower):
    authorization = str(headers_lower.get("authorization") or "")
    scheme, separator, token = authorization.partition(" ")
    if separator and scheme.casefold() == "bearer":
        token = token.strip()
    else:
        token = str(headers_lower.get("x-ms-token") or "").strip()
        token_scheme, token_separator, token_value = token.partition(" ")
        if token_separator and token_scheme.casefold() == "bearer":
            token = token_value.strip()
    return token if token and "\r" not in token and "\n" not in token else ""


def _new_api_client(token):
    client = MoySkladApiClient(token, timeout=8)
    client.session.trust_env = False
    return client


def handler(event, context):
    event = event if isinstance(event, dict) else {}
    request_context = event.get("requestContext")
    request_context = request_context if isinstance(request_context, dict) else {}
    http_context = request_context.get("http")
    http_context = http_context if isinstance(http_context, dict) else {}
    method = str(event.get("httpMethod") or http_context.get("method") or "GET").upper()
    if method == "OPTIONS":
        return {"statusCode": 200, "headers": CORS_HEADERS, "body": ""}

    request_headers = event.get("headers") or {}
    headers_lower = {
        str(key).lower(): value
        for key, value in request_headers.items()
    } if isinstance(request_headers, dict) else {}

    query_parameters = event.get("queryStringParameters")
    query_parameters = query_parameters if isinstance(query_parameters, dict) else {}
    route = query_parameters.get("route")
    if route is None:
        route = event.get("url") or event.get("path") or "/"
    path = urlsplit(str(route)).path

    if path not in ROUTE_METHODS:
        return _response(404, {"error": "API route not found."})
    if method not in ROUTE_METHODS[path]:
        return _response(405, {"error": "Method not allowed."})
    if path == "/api/health":
        return _response(200, {"status": "ok", "cities": list(CITIES)})

    token = _get_token(headers_lower)
    if not token:
        return _response(401, {"error": "Provide a MoySklad API token."})
    try:
        payload = _read_payload(event) if method == "POST" else {}
    except RequestPayloadError as error:
        return _response(error.status, {"error": str(error)})

    client = None
    try:
        client = _new_api_client(token)
        if path == "/api/employees":
            result = {"employees": list_employees(client)}
            return _response(200, result)
        if path in {"/api/balances", "/api/cash-balances"}:
            result = {
                "balances": load_cash_balances(client, payload.get("day")),
            }
            return _response(200, result)
        payment = create_transfer(client, payload)
        return _response(
            201,
            {
                "name": str(payment.get("name") or payment.get("id") or ""),
                "sum": str(cents_to_amount(payment.get("sum"), "sum")),
                "message": "Outgoing payment created.",
            },
        )
    except ValueError as error:
        return _response(400, {"error": str(error)})
    except RuntimeError as error:
        return _response(502, {"error": str(error)})
    except Exception:
        return _response(500, {"error": "Internal server error."})
    finally:
        if client is not None:
            client.session.close()
