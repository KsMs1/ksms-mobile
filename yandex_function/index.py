"""HTTP-trigger entrypoint for the KS-MS Mobile Yandex Cloud Function."""

import base64
import binascii
import json
import mimetypes
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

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
STATIC_ROOT = FUNCTION_ROOT / "static"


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


def _static_response(path):
    static_path = unquote(path).lstrip("/")
    if not static_path:
        static_path = "index.html"
    try:
        file_path = (STATIC_ROOT / static_path).resolve()
        if not file_path.is_relative_to(STATIC_ROOT.resolve()):
            return _response(404, {"error": "Static file not found."})
        content = file_path.read_bytes()
    except (OSError, ValueError):
        return _response(404, {"error": "Static file not found."})

    content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
    if file_path.suffix.lower() == ".js":
        content_type = "application/javascript"
    elif file_path.name == "manifest.json":
        content_type = "application/manifest+json"
    elif file_path.suffix.lower() == ".css":
        content_type = "text/css"

    response_headers = dict(CORS_HEADERS)
    if file_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"}:
        response_headers["Content-Type"] = content_type
        return {
            "statusCode": 200,
            "headers": response_headers,
            "body": base64.b64encode(content).decode("ascii"),
            "isBase64Encoded": True,
        }
    if content_type.startswith("text/") or content_type.endswith("+json") or content_type in {
        "application/json",
        "application/javascript",
    }:
        content_type = f"{content_type}; charset=utf-8"
    response_headers["Content-Type"] = content_type
    return {
        "statusCode": 200,
        "headers": response_headers,
        "body": content.decode("utf-8"),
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
    request_url = event.get("url") or event.get("path") or "/"
    url_query_parameters = parse_qs(
        urlsplit(str(request_url)).query,
        keep_blank_values=True,
    )
    if "route" in query_parameters:
        route = query_parameters.get("route") or "/"
    elif "file" in query_parameters:
        route = query_parameters.get("file") or "/"
    elif "route" in url_query_parameters:
        route = url_query_parameters["route"][0] or "/"
    elif "file" in url_query_parameters:
        route = url_query_parameters["file"][0] or "/"
    else:
        route = request_url
        route_path = urlsplit(str(route)).path
        if (
            method == "GET"
            and route_path not in {"", "/"}
            and not route_path.startswith("/api/")
            and not Path(unquote(route_path)).suffix
        ):
            route = "/"
    path = urlsplit(str(route)).path
    if path and not path.startswith("/"):
        path = f"/{path}"

    is_api_request = path.startswith("/api/") or method == "POST"
    if method == "OPTIONS":
        return _response(200, "")
    if not is_api_request:
        if method != "GET":
            return _response(405, {"error": "Method not allowed."})
        return _static_response(path)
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
