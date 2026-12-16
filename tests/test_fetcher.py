"""Unit tests for tempest_replay.fetcher."""

import base64
import json
import pathlib
from typing import Any

import httpx
import pytest

import tempest_replay.fetcher

_SAMPLES_DIR: pathlib.Path = pathlib.Path(__file__).resolve().parent.parent / "samples"


def _make_html(encoded_or_raw: str, data_enc: str | None = "b64-1") -> str:
    """Build a minimal Replay HTML page containing a replay-data script tag."""
    enc_attr: str = f' data-enc="{data_enc}"' if data_enc is not None else ""
    return (
        "<!doctype html><html><head><title>Replay</title></head><body>"
        f'<script id="replay-data" type="application/octet-stream"{enc_attr}>'
        f"{encoded_or_raw}</script></body></html>"
    )


def test_validate_replay_url_canonicalizes_query_and_fragment() -> None:
    """Valid URLs strip queries/fragments/trailing slashes and lowercase hex."""
    url: str = (
        "  https://replay.tempestwx.com/2026/r/"
        "2731EC41589E4101B17CFEE9E63AECF2/?utm_source=email#temperature  "
    )
    assert (
        tempest_replay.fetcher.validate_replay_url(url)
        == "https://replay.tempestwx.com/2026/r/2731ec41589e4101b17cfee9e63aecf2"
    )


@pytest.mark.parametrize(
    ("bad_url", "expected_snippet"),
    [
        ("", "enter"),
        ("http://replay.tempestwx.com/2026/r/2731ec41589e4101", "https://"),
        ("https://example.com/2026/r/2731ec41589e4101", "replay.tempestwx.com"),
        (
            "https://tempestwx.com/station/68285/",
            "station page URL",
        ),
        (
            "https://www.tempestwx.com/station/68285/",
            "station page URL",
        ),
        (
            "https://user:pass@replay.tempestwx.com/2026/r/2731ec41589e4101",
            "credentials",
        ),
        (
            "https://replay.tempestwx.com:8443/2026/r/2731ec41589e4101",
            "port",
        ),
        (
            "https://replay.tempestwx.com/2026/r/not-hex-token",
            "path",
        ),
        (
            "https://replay.tempestwx.com/2026/r/abcd",
            "path",
        ),
        (
            "https://replay.tempestwx.com/2026/r/2731ec41589e4101/extra",
            "path",
        ),
    ],
)
def test_validate_replay_url_rejects_invalid_inputs(
    bad_url: str,
    expected_snippet: str,
) -> None:
    """Invalid, non-allowlisted, or station-page URLs raise InvalidReplayUrlError."""
    with pytest.raises(tempest_replay.fetcher.InvalidReplayUrlError) as exc_info:
        tempest_replay.fetcher.validate_replay_url(bad_url)
    assert expected_snippet.lower() in str(exc_info.value).lower()


def test_extract_replay_payload_decodes_b64_and_raw_json() -> None:
    """Both data-enc='b64-1' and unencoded JSON script tags decode cleanly."""
    payload: dict[str, Any] = {"year": 2026, "cards": {"cover": {"enabled": True}}}
    raw_json: str = json.dumps(payload)
    encoded: str = base64.b64encode(raw_json.encode("utf-8")).decode("ascii")

    assert (
        tempest_replay.fetcher.extract_replay_payload(_make_html(encoded, "b64-1"))
        == payload
    )
    assert (
        tempest_replay.fetcher.extract_replay_payload(_make_html(raw_json, None))
        == payload
    )


def test_extract_replay_payload_handles_chunked_script_data() -> None:
    """Multiple HTMLParser data chunks inside replay-data are joined intact."""
    payload: dict[str, Any] = {
        "year": 2026,
        "station": {"name": "North < South"},
        "cards": {},
    }
    raw_json: str = json.dumps(payload)
    decoded: dict[str, Any] = tempest_replay.fetcher.extract_replay_payload(
        _make_html(raw_json, None)
    )
    assert decoded == payload


def test_extract_replay_payload_rejects_invalid_tags_and_encodings() -> None:
    """Missing tags, unknown encodings, bad base64, and non-dicts raise errors."""
    with pytest.raises(tempest_replay.fetcher.ReplayDecodeError):
        tempest_replay.fetcher.extract_replay_payload("<html><body></body></html>")

    with pytest.raises(tempest_replay.fetcher.ReplayDecodeError):
        tempest_replay.fetcher.extract_replay_payload(_make_html("abc", "gzip-1"))

    with pytest.raises(tempest_replay.fetcher.ReplayDecodeError):
        tempest_replay.fetcher.extract_replay_payload(_make_html("not!base64", "b64-1"))

    not_dict_b64: str = base64.b64encode(b"[1, 2, 3]").decode("ascii")
    with pytest.raises(tempest_replay.fetcher.ReplayDecodeError):
        tempest_replay.fetcher.extract_replay_payload(_make_html(not_dict_b64, "b64-1"))

    bool_year_b64: str = base64.b64encode(b'{"year": true}').decode("ascii")
    with pytest.raises(tempest_replay.fetcher.ReplayDecodeError):
        tempest_replay.fetcher.extract_replay_payload(
            _make_html(bool_year_b64, "b64-1")
        )


def test_extract_replay_payload_matches_sample_files() -> None:
    """Decoding samples/data.b64 matches samples/data.json exactly."""
    b64_html: str = (_SAMPLES_DIR / "data.b64").read_text(encoding="utf-8")
    expected_json: dict[str, Any] = json.loads(
        (_SAMPLES_DIR / "data.json").read_text(encoding="utf-8")
    )
    decoded: dict[str, Any] = tempest_replay.fetcher.extract_replay_payload(b64_html)
    assert decoded == expected_json


def test_fetch_replay_html_handles_http_statuses_and_size_caps() -> None:
    """404 maps to NotFound; redirects, 5xx, oversized bodies map to FetchError."""
    canonical: str = "https://replay.tempestwx.com/2026/r/2731ec41589e4101"

    def make_client(handler: Any) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(handler))

    with make_client(lambda _req: httpx.Response(404)) as client_404:
        with pytest.raises(tempest_replay.fetcher.ReplayNotFoundError):
            tempest_replay.fetcher.fetch_replay_html(canonical, client=client_404)

    with make_client(
        lambda _req: httpx.Response(302, headers={"Location": "https://evil.example"})
    ) as client_302:
        with pytest.raises(tempest_replay.fetcher.ReplayFetchError):
            tempest_replay.fetcher.fetch_replay_html(canonical, client=client_302)

    with make_client(
        lambda _req: httpx.Response(
            200,
            headers={
                "Content-Length": str(tempest_replay.fetcher.MAX_RESPONSE_BYTES + 1)
            },
            content=b"ok",
        )
    ) as client_header_big:
        with pytest.raises(tempest_replay.fetcher.ReplayFetchError):
            tempest_replay.fetcher.fetch_replay_html(
                canonical, client=client_header_big
            )

    with make_client(
        lambda _req: httpx.Response(
            200,
            headers={"Content-Length": "-1"},
            content=b"ok",
        )
    ) as client_header_neg:
        with pytest.raises(tempest_replay.fetcher.ReplayFetchError):
            tempest_replay.fetcher.fetch_replay_html(
                canonical, client=client_header_neg
            )

    oversized: bytes = b"x" * (tempest_replay.fetcher.MAX_RESPONSE_BYTES + 10)
    with make_client(lambda _req: httpx.Response(200, content=oversized)) as client_big:
        with pytest.raises(tempest_replay.fetcher.ReplayFetchError):
            tempest_replay.fetcher.fetch_replay_html(canonical, client=client_big)

    def raise_timeout(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    with make_client(raise_timeout) as client_timeout:
        with pytest.raises(tempest_replay.fetcher.ReplayFetchError):
            tempest_replay.fetcher.fetch_replay_html(canonical, client=client_timeout)
