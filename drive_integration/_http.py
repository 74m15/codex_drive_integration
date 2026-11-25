import asyncio
import json
import sys
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


@dataclass
class Response:
    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)

    def json(self):
        return json.loads(self.body) if self.body else None


class DriveError(Exception):
    """An HTTP error from a drive provider."""

    def __init__(self, status, detail=""):
        self.status = status
        super().__init__(f"HTTP {status}" + (f" ({detail})" if detail else ""))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _urllib_request(method, url, headers, body):
    request = Request(url, data=body, headers=headers, method=method)
    try:
        with build_opener(_NoRedirect()).open(request, timeout=60) as result:
            return Response(result.status, result.read(), {k.lower(): v for k, v in result.headers.items()})
    except HTTPError as error:
        with error:
            return Response(error.code, error.read(), {k.lower(): v for k, v in error.headers.items()})
    except URLError:
        raise ConnectionError("Richiesta HTTP al servizio drive non riuscita") from None


async def default_transport(method, url, headers, body):
    if sys.platform == "emscripten":
        from pyodide.http import AbortError, pyfetch

        options = {"method": method, "headers": headers, "redirect": "error", "credentials": "omit"}
        if body is not None:
            options["body"] = body
        try:
            response = await pyfetch(url, **options)
            return Response(response.status, await response.bytes(), response.headers)
        except AbortError:
            raise ConnectionError("Richiesta HTTP al servizio drive non riuscita") from None
    return await asyncio.to_thread(_urllib_request, method, url, headers, body)


class Client:
    base_url: str

    def __init__(self, access_token, *, transport=None):
        if not access_token:
            raise ValueError("access_token is required")
        self.access_token = access_token
        self._transport = default_transport if transport is None else transport

    async def _request(self, method, path, *, params=None, payload=None,
                       body=None, content_type=None, authenticate=True, headers=None):
        url = path if path.startswith("https://") else self.base_url + path
        parts = urlsplit(url)
        if authenticate and (parts.scheme, parts.netloc) != (
            "https", urlsplit(self.base_url).netloc
        ):
            raise ValueError("Unexpected authenticated endpoint")
        if not authenticate and (not path.startswith("https://") or not parts.hostname
                                 or parts.username is not None):
            raise ValueError("Expected an HTTPS transfer URL")
        if params:
            url += ("&" if parts.query else "?") + urlencode(params)
        headers = {} if headers is None else dict(headers)
        if authenticate:
            headers["Authorization"] = f"Bearer {self.access_token}"
        if payload is not None:
            body = json.dumps(payload).encode("utf-8")
            content_type = "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        response = await self._transport(method, url, headers, body)
        if not 200 <= response.status < 300:
            detail = ""
            if authenticate:
                try:
                    data = response.json()
                    error = data.get("error") if isinstance(data, dict) else None
                    if isinstance(error, dict):
                        candidate = error.get("message", "")
                        if isinstance(candidate, str):
                            detail = candidate.replace(self.access_token, "[redacted]")[:500]
                except (ValueError, UnicodeError):
                    pass
            raise DriveError(response.status, detail)
        return response
