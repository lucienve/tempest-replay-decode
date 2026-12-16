"""Unit tests for tempest_replay.app."""

import io
import json
import pathlib
import unittest.mock
import zipfile
from typing import Any

import flask.testing
import httpx
import pytest

import tempest_replay.app
import tempest_replay.fetcher

_SAMPLES_DIR: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent / "samples"


def _make_sample_client() -> httpx.Client:
    """Build an httpx.Client serving samples/data.b64 for the sample URL."""
    b64_fragment: str = (_SAMPLES_DIR / "data.b64").read_text(encoding="utf-8")
    html_page: str = f"<!doctype html><html><body>{b64_fragment}</body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/2026/r/2731ec41589e4101b17cfee9e63aecf2":
            return httpx.Response(200, text=html_page)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_index_and_healthz_routes_and_security_headers() -> None:
    """GET / and GET /healthz return expected payloads and security headers."""
    app = tempest_replay.app.create_app()
    client: flask.testing.FlaskClient = app.test_client()

    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert b"Tempest Weather Replay Decoder" in index_resp.data
    assert index_resp.headers["X-Content-Type-Options"] == "nosniff"
    assert index_resp.headers["Referrer-Policy"] == "no-referrer"

    health_resp = client.get("/healthz")
    assert health_resp.status_code == 200
    assert health_resp.get_json() == {"status": "ok"}


def test_api_preview_and_download_with_sample_station() -> None:
    """Preview and download endpoints decode the sample station cleanly."""
    sample_url: str = (_SAMPLES_DIR / "data.url").read_text(
        encoding="utf-8"
    ).strip() + "?utm_source=email#temperature"
    expected_json: dict[str, Any] = json.loads(
        (_SAMPLES_DIR / "data.json").read_text(encoding="utf-8")
    )

    with _make_sample_client() as mock_http:
        app = tempest_replay.app.create_app(http_client=mock_http)
        client: flask.testing.FlaskClient = app.test_client()

        preview_resp = client.post("/api/preview", json={"url": sample_url})
        assert preview_resp.status_code == 200
        preview_data: dict[str, Any] = preview_resp.get_json()
        assert preview_data["canonical_url"] == (
            "https://replay.tempestwx.com/2026/r/2731ec41589e4101b17cfee9e63aecf2"
        )
        assert preview_data["station"]["display_name"] == "Dingmans Ferry, PA"
        assert preview_data["has_monthly"] is True
        assert len(preview_data["monthly_rows"]) == 11

        download_resp = client.post("/api/download", json={"url": sample_url})
        assert download_resp.status_code == 200
        assert download_resp.mimetype == "application/zip"
        assert (
            download_resp.headers["Content-Disposition"]
            == 'attachment; filename="tempest-replay-2026-dingmans-ferry-pa.zip"'
        )
        with zipfile.ZipFile(io.BytesIO(download_resp.data), "r") as archive:
            assert archive.namelist() == [
                "replay.json",
                "summary.csv",
                "monthly_temperature.csv",
            ]
            assert (
                json.loads(archive.read("replay.json").decode("utf-8")) == expected_json
            )


@pytest.mark.parametrize(
    ("exc_cls", "expected_status"),
    [
        (tempest_replay.fetcher.InvalidReplayUrlError, 400),
        (tempest_replay.fetcher.ReplayNotFoundError, 404),
        (tempest_replay.fetcher.ReplayDecodeError, 422),
        (tempest_replay.fetcher.ReplayFetchError, 502),
    ],
)
def test_api_error_status_mapping(
    exc_cls: type[tempest_replay.fetcher.ReplayError],
    expected_status: int,
) -> None:
    """Domain exceptions map to expected HTTP status codes with JSON error bodies."""
    app = tempest_replay.app.create_app()
    client: flask.testing.FlaskClient = app.test_client()

    with unittest.mock.patch(
        "tempest_replay.fetcher.fetch_replay_data",
        autospec=True,
        side_effect=exc_cls("domain error"),
    ):
        resp = client.post(
            "/api/preview",
            json={"url": "https://replay.tempestwx.com/2026/r/2731ec41589e4101"},
        )
        assert resp.status_code == expected_status
        assert resp.get_json() == {"error": "domain error"}


def test_api_rejects_malformed_and_oversized_requests() -> None:
    """Non-JSON bodies and >16 KB payloads return 400 and 413 JSON errors."""
    app = tempest_replay.app.create_app()
    client: flask.testing.FlaskClient = app.test_client()

    bad_json_resp = client.post("/api/preview", data="not json")
    assert bad_json_resp.status_code == 400

    missing_url_resp = client.post("/api/download", json={"url": 123})
    assert missing_url_resp.status_code == 400

    oversized_body: bytes = json.dumps({"url": "a" * 20000}).encode("utf-8")
    too_large_resp = client.post(
        "/api/preview",
        data=oversized_body,
        content_type="application/json",
    )
    assert too_large_resp.status_code == 413
    assert too_large_resp.get_json() == {"error": "Request payload is too large."}


def test_unknown_routes_and_wrong_methods_return_404_and_405() -> None:
    """Standard Flask HTTP exceptions preserve 404 and 405 status codes."""
    app = tempest_replay.app.create_app()
    client: flask.testing.FlaskClient = app.test_client()

    not_found_resp = client.get("/favicon.ico")
    assert not_found_resp.status_code == 404

    method_resp = client.get("/api/preview")
    assert method_resp.status_code == 405
