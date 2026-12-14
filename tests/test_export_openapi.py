"""Tests for the OpenAPI schema's version and the export script."""

import json
from pathlib import Path

import pytest
from constants import BUILD_LABEL
from fastapi.testclient import TestClient

from app import __version__
from app.main import create_app
from export_openapi import OPENAPI_PATH, export, openapi_json

# ============================
# |   Helpers and fixtures   |
# ============================


# Nothing here may reach a database or report a build label it didn't set.
pytestmark = pytest.mark.usefixtures("unreachable_database", "no_build_label")


def served_version() -> str:
    with TestClient(create_app()) as client:
        version: str = client.get("/openapi.json").json()["info"]["version"]
    return version


# ==============
# |   Export   |
# ==============


def test_the_committed_openapi_json_matches_the_app() -> None:
    assert OPENAPI_PATH.read_text(encoding="utf-8") == openapi_json(), (
        "openapi.json is out of date; run `uv run poe export-openapi`"
    )


def test_writes_the_apps_schema(tmp_path: Path) -> None:
    path = tmp_path / "openapi.json"
    export(path)
    text = path.read_text(encoding="utf-8")
    assert json.loads(text) == create_app().openapi()
    assert text.endswith("}\n")


def test_exports_the_same_text_every_time() -> None:
    assert openapi_json() == openapi_json()


@pytest.mark.usefixtures("build_label")
def test_exports_the_plain_version_even_with_a_build_label() -> None:
    assert json.loads(openapi_json())["info"]["version"] == __version__


# =====================
# |   Served schema   |
# =====================


@pytest.mark.usefixtures("build_label")
def test_the_served_schema_reports_the_build_label() -> None:
    assert served_version() == BUILD_LABEL


def test_the_served_schema_reports_the_plain_version_without_a_build_label() -> None:
    assert served_version() == __version__
