"""Validate, fetch, and decode Tempest Weather Replay HTML pages."""

import base64
import binascii
import html.parser
import json
import re
import urllib.parse
from typing import Any

import httpx

ALLOWED_HOST: str = "replay.tempestwx.com"
MAX_RESPONSE_BYTES: int = 262144
REQUEST_TIMEOUT_SECONDS: float = 10.0
REPLAY_PATH_RE: re.Pattern[str] = re.compile(r"^/(20\d{2})/r/([0-9a-fA-F]{16,64})/?$")


class ReplayError(Exception):
    """Base exception for Tempest Replay retrieval and decoding errors."""


class InvalidReplayUrlError(ReplayError):
    """Raised when the user-supplied URL is not a valid Tempest Replay URL."""


class ReplayNotFoundError(ReplayError):
    """Raised when the requested Tempest Replay page does not exist."""


class ReplayFetchError(ReplayError):
    """Raised when fetching the Tempest Replay page fails or exceeds limits."""


class ReplayDecodeError(ReplayError):
    """Raised when the Replay HTML payload cannot be parsed or decoded."""


class _ReplayScriptParser(html.parser.HTMLParser):
    """HTML parser that extracts the inline replay-data script tag."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._in_replay_script: bool = False
        self.found: bool = False
        self.data_enc: str | None = None
        self._chunks: list[str] = []

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if tag.lower() != "script" or self.found:
            return
        attr_map: dict[str, str | None] = {key.lower(): value for key, value in attrs}
        if attr_map.get("id") == "replay-data":
            self._in_replay_script = True
            self.found = True
            self.data_enc = attr_map.get("data-enc")

    def handle_data(self, data: str) -> None:
        if self._in_replay_script:
            self._chunks.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self._in_replay_script and tag.lower() == "script":
            self._in_replay_script = False

    def raw_text(self) -> str:
        """Return the concatenated text inside the replay-data script tag."""
        return "".join(self._chunks)


def validate_replay_url(raw_url: str) -> str:
    """Validate and canonicalize a Tempest Replay URL.

    Args:
        raw_url: User-provided URL string.

    Returns:
        Canonical HTTPS URL reconstructed strictly from validated components,
        with any query string or fragment stripped.

    Raises:
        InvalidReplayUrlError: If the URL is malformed, points to an unexpected
            host, or is a station page URL instead of a Replay URL.
    """
    if not isinstance(raw_url, str):
        raise InvalidReplayUrlError("Replay URL must be a text string.")

    cleaned: str = raw_url.strip()
    if not cleaned:
        raise InvalidReplayUrlError("Please enter a Tempest Replay URL.")

    try:
        parsed: urllib.parse.SplitResult = urllib.parse.urlsplit(cleaned)
    except ValueError as exc:
        raise InvalidReplayUrlError("The provided URL could not be parsed.") from exc

    hostname: str = (parsed.hostname or "").lower()
    if hostname in {"tempestwx.com", "www.tempestwx.com"} and parsed.path.startswith(
        "/station/"
    ):
        raise InvalidReplayUrlError(
            "That looks like a Tempest station page URL. Station pages do not "
            "expose Replay links publicly. Open the Replay banner on your station "
            "page (or your Tempest app or email) and paste the "
            "https://replay.tempestwx.com/... link instead."
        )

    if parsed.scheme.lower() != "https" or hostname != ALLOWED_HOST:
        raise InvalidReplayUrlError(
            "URL must use https://replay.tempestwx.com/<year>/r/<token>."
        )

    try:
        port: int | None = parsed.port
    except ValueError as exc:
        raise InvalidReplayUrlError("URL port is invalid.") from exc

    if port is not None or parsed.username is not None or parsed.password is not None:
        raise InvalidReplayUrlError(
            "Replay URL must not include credentials or a custom port."
        )

    match: re.Match[str] | None = REPLAY_PATH_RE.match(parsed.path)
    if match is None:
        raise InvalidReplayUrlError(
            "URL path must match /<year>/r/<hex-token>, for example "
            "https://replay.tempestwx.com/2026/r/<token>."
        )

    year: str = match.group(1)
    token: str = match.group(2).lower()
    return f"https://{ALLOWED_HOST}/{year}/r/{token}"


def extract_replay_payload(html_text: str) -> dict[str, Any]:
    """Extract and decode the JSON payload from a Tempest Replay HTML page.

    Args:
        html_text: Full HTML document body from a Tempest Replay page.

    Returns:
        Decoded Replay payload dictionary.

    Raises:
        ReplayDecodeError: If the script tag is missing, uses an unsupported
            encoding, or contains invalid Base64/JSON data.
    """
    parser: _ReplayScriptParser = _ReplayScriptParser()
    parser.feed(html_text)
    parser.close()

    if not parser.found:
        raise ReplayDecodeError("Could not find the replay-data payload on that page.")

    raw_text: str = parser.raw_text().strip()
    if not raw_text:
        raise ReplayDecodeError("The replay-data payload on that page is empty.")

    encoding: str = (parser.data_enc or "").strip()
    if encoding == "":
        json_text: str = raw_text
    elif encoding == "b64-1":
        try:
            decoded_bytes: bytes = base64.b64decode(raw_text, validate=True)
            json_text = decoded_bytes.decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise ReplayDecodeError(
                "Could not decode base64 replay data from the page."
            ) from exc
    else:
        raise ReplayDecodeError(f"Unsupported replay data encoding: {encoding}.")

    try:
        payload: Any = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise ReplayDecodeError("Replay payload is not valid JSON.") from exc

    if not isinstance(payload, dict):
        raise ReplayDecodeError("Decoded replay payload must be a JSON object.")

    year_val: Any = payload.get("year")
    has_valid_year: bool = isinstance(year_val, int) and not isinstance(year_val, bool)
    if not isinstance(payload.get("cards"), dict) and not has_valid_year:
        raise ReplayDecodeError(
            "Decoded JSON does not look like a Tempest Replay payload."
        )

    return payload


def _read_bounded_body(response: httpx.Response) -> bytes:
    """Read an HTTP response body up to MAX_RESPONSE_BYTES."""
    content_length_raw: str | None = response.headers.get("content-length")
    if content_length_raw is not None:
        try:
            content_length: int = int(content_length_raw)
        except ValueError as exc:
            raise ReplayFetchError(
                "Upstream server returned an invalid Content-Length header."
            ) from exc
        if content_length < 0 or content_length > MAX_RESPONSE_BYTES:
            raise ReplayFetchError(
                "Upstream Replay page has an invalid or oversized Content-Length."
            )

    chunks: list[bytes] = []
    total_bytes: int = 0
    for chunk in response.iter_bytes():
        total_bytes += len(chunk)
        if total_bytes > MAX_RESPONSE_BYTES:
            raise ReplayFetchError(
                "Upstream Replay page exceeds the maximum allowed size."
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _stream_replay_html(client: httpx.Client, canonical_url: str) -> str:
    """Fetch and decode HTML using an active httpx.Client."""
    try:
        with client.stream("GET", canonical_url) as response:
            if response.status_code in {404, 410}:
                raise ReplayNotFoundError(
                    "Tempest Replay page was not found. Check that the URL is "
                    "complete and correct."
                )
            if response.status_code != 200:
                raise ReplayFetchError(
                    f"Tempest returned HTTP {response.status_code} while "
                    "loading the Replay page."
                )
            body_bytes: bytes = _read_bounded_body(response)
    except httpx.TimeoutException as exc:
        raise ReplayFetchError("Timed out waiting for replay.tempestwx.com.") from exc
    except httpx.HTTPError as exc:
        raise ReplayFetchError(
            "Network error while fetching the Tempest Replay page."
        ) from exc

    try:
        return body_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ReplayDecodeError(
            "Tempest Replay page response was not valid UTF-8 text."
        ) from exc


def fetch_replay_html(
    canonical_url: str,
    client: httpx.Client | None = None,
) -> str:
    """Fetch raw HTML from a canonicalized Tempest Replay URL.

    Args:
        canonical_url: Validated HTTPS URL on replay.tempestwx.com.
        client: Optional preconfigured httpx.Client (primarily for testing).

    Returns:
        UTF-8 HTML response text.

    Raises:
        ReplayNotFoundError: If the Replay page returns HTTP 404 or 410.
        ReplayFetchError: On redirects, unexpected HTTP status, timeout,
            network failure, or oversized response.
        ReplayDecodeError: If the response body is not valid UTF-8.
    """
    if client is not None:
        return _stream_replay_html(client, canonical_url)

    with httpx.Client(
        follow_redirects=False,
        trust_env=False,
        timeout=REQUEST_TIMEOUT_SECONDS,
    ) as managed_client:
        return _stream_replay_html(managed_client, canonical_url)


def fetch_replay_data(
    raw_url: str,
    client: httpx.Client | None = None,
) -> tuple[str, dict[str, Any]]:
    """Validate a Replay URL, fetch the page, and decode its JSON payload.

    Args:
        raw_url: User-provided Tempest Replay URL.
        client: Optional preconfigured httpx.Client.

    Returns:
        Tuple of (canonical_url, decoded_payload).
    """
    canonical_url: str = validate_replay_url(raw_url)
    html_text: str = fetch_replay_html(canonical_url, client=client)
    payload: dict[str, Any] = extract_replay_payload(html_text)
    return canonical_url, payload
