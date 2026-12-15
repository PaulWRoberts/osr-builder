"""FastAPI native telemetry stays off across FastAPI versions.

FastAPI 0.137+ instruments every request with OpenTelemetry; some
fastapi/opentelemetry-api pairings crash there (a deploy failed its
healthcheck on it). The app opts out where the option exists.
"""

import inspect

from fastapi import FastAPI
from fastapi.testclient import TestClient

from aose.web.app import _fastapi_kwargs, create_app


def test_telemetry_disabled_when_supported():
    supported = "telemetry" in inspect.signature(FastAPI.__init__).parameters
    kwargs = _fastapi_kwargs()
    if supported:
        assert kwargs == {"telemetry": {"tracing": False, "metrics": False, "logs": False}}
    else:
        assert kwargs == {}


def test_healthz_ok(tmp_path):
    app = create_app(characters_dir=tmp_path / "c", drafts_dir=tmp_path / "d",
                     settings_path=tmp_path / "s.json", seed_from_examples=False)
    assert TestClient(app).get("/healthz").status_code == 200
