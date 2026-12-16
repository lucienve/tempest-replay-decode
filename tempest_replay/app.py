"""Flask web application for Tempest Weather Replay decoding."""

import dataclasses
import pathlib
from typing import Any

import flask
import httpx
import werkzeug.exceptions

import tempest_replay.fetcher
import tempest_replay.formatter

_STATIC_DIR: pathlib.Path = pathlib.Path(__file__).resolve().parent / "static"
_MAX_REQUEST_BYTES: int = 16 * 1024


def _extract_request_url() -> str:
    """Extract the URL string from a JSON request body."""
    body: Any = flask.request.get_json(silent=True)
    if not isinstance(body, dict):
        raise tempest_replay.fetcher.InvalidReplayUrlError(
            "Request body must be a JSON object containing a 'url' field."
        )
    raw_url: Any = body.get("url")
    if not isinstance(raw_url, str):
        raise tempest_replay.fetcher.InvalidReplayUrlError(
            "Request JSON must include a string 'url' field."
        )
    return raw_url


def _error_response(message: str, status_code: int) -> tuple[flask.Response, int]:
    """Build a JSON error response."""
    return flask.jsonify({"error": message}), status_code


def create_app(http_client: httpx.Client | None = None) -> flask.Flask:
    """Create and configure the Flask application instance.

    Args:
        http_client: Optional shared httpx.Client (primarily for unit tests).

    Returns:
        Configured Flask application.
    """
    app: flask.Flask = flask.Flask(
        __name__,
        static_folder=str(_STATIC_DIR),
        static_url_path="/static",
    )
    app.config["MAX_CONTENT_LENGTH"] = _MAX_REQUEST_BYTES

    @app.after_request
    def apply_security_headers(response: flask.Response) -> flask.Response:
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        return response

    @app.errorhandler(tempest_replay.fetcher.InvalidReplayUrlError)
    def handle_invalid_url(
        exc: tempest_replay.fetcher.InvalidReplayUrlError,
    ) -> tuple[flask.Response, int]:
        return _error_response(str(exc), 400)

    @app.errorhandler(tempest_replay.fetcher.ReplayNotFoundError)
    def handle_not_found(
        exc: tempest_replay.fetcher.ReplayNotFoundError,
    ) -> tuple[flask.Response, int]:
        return _error_response(str(exc), 404)

    @app.errorhandler(tempest_replay.fetcher.ReplayDecodeError)
    def handle_decode_error(
        exc: tempest_replay.fetcher.ReplayDecodeError,
    ) -> tuple[flask.Response, int]:
        return _error_response(str(exc), 422)

    @app.errorhandler(tempest_replay.fetcher.ReplayFetchError)
    def handle_fetch_error(
        exc: tempest_replay.fetcher.ReplayFetchError,
    ) -> tuple[flask.Response, int]:
        return _error_response(str(exc), 502)

    @app.errorhandler(werkzeug.exceptions.RequestEntityTooLarge)
    def handle_request_too_large(
        _exc: werkzeug.exceptions.RequestEntityTooLarge,
    ) -> tuple[flask.Response, int]:
        return _error_response("Request payload is too large.", 413)

    @app.errorhandler(werkzeug.exceptions.HTTPException)
    def handle_http_exception(
        exc: werkzeug.exceptions.HTTPException,
    ) -> tuple[flask.Response, int]:
        message: str = exc.description or exc.name or "HTTP error."
        return _error_response(message, exc.code or 500)

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc: Exception) -> tuple[flask.Response, int]:
        app.logger.exception("Unhandled error type: %s", type(exc).__name__)
        return _error_response("An unexpected internal error occurred.", 500)

    @app.get("/")
    def index() -> flask.Response:
        return flask.send_from_directory(_STATIC_DIR, "index.html")

    @app.get("/healthz")
    def healthz() -> tuple[flask.Response, int]:
        return flask.jsonify({"status": "ok"}), 200

    @app.post("/api/preview")
    def api_preview() -> tuple[flask.Response, int]:
        raw_url: str = _extract_request_url()
        canonical_url, payload = tempest_replay.fetcher.fetch_replay_data(
            raw_url, client=http_client
        )
        formatted: tempest_replay.formatter.FormattedReplay = (
            tempest_replay.formatter.format_replay(payload)
        )
        return (
            flask.jsonify(
                {
                    "canonical_url": canonical_url,
                    "filename": formatted.filename,
                    "station": dataclasses.asdict(formatted.station),
                    "summary_rows": [
                        dataclasses.asdict(row) for row in formatted.summary_rows
                    ],
                    "monthly_rows": [
                        dataclasses.asdict(row) for row in formatted.monthly_rows
                    ],
                    "has_monthly": bool(formatted.monthly_rows),
                }
            ),
            200,
        )

    @app.post("/api/download")
    def api_download() -> flask.Response:
        raw_url: str = _extract_request_url()
        _canonical_url, payload = tempest_replay.fetcher.fetch_replay_data(
            raw_url, client=http_client
        )
        formatted: tempest_replay.formatter.FormattedReplay = (
            tempest_replay.formatter.format_replay(payload)
        )
        archive_bytes: bytes = tempest_replay.formatter.build_zip_archive(
            payload, formatted
        )
        response: flask.Response = flask.Response(
            archive_bytes,
            status=200,
            mimetype="application/zip",
        )
        response.headers["Content-Disposition"] = (
            f'attachment; filename="{formatted.filename}"'
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    return app
