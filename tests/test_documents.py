# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs

import pytest
import requests

from pyproject_external._constants import DEFAULT_REGISTRY_SCHEMA_URL
from pyproject_external._documents import _Validated
from pyproject_external._exceptions import ValidationErrors


class _ValidationDefault(_Validated):
    default_schema = DEFAULT_REGISTRY_SCHEMA_URL

    def __init__(self, data):
        self.data = data


def test_schema_validation_default_url():
    with pytest.raises(ValidationErrors, match="Validation error"):
        _ValidationDefault({}).validate()
    _ValidationDefault({"definitions": {}}).validate()


def test_schema_validation_default_path(tmp_path):
    r = requests.get(DEFAULT_REGISTRY_SCHEMA_URL)
    r.raise_for_status()
    (tmp_path / "schema.json").write_text(r.text)

    class _ValidationDefaultPath(_Validated):
        default_schema = tmp_path / "schema.json"

        def __init__(self, data):
            self.data = data

    with pytest.raises(ValidationErrors, match="Validation error"):
        _ValidationDefaultPath({}).validate()
    _ValidationDefaultPath({"definitions": {}}).validate()


def test_schema_validation_with_schema_url():
    with pytest.raises(ValidationErrors, match="Validation error"):
        _ValidationDefault(
            {
                "$schema": DEFAULT_REGISTRY_SCHEMA_URL,
            }
        ).validate()
    _ValidationDefault(
        {
            "$schema": DEFAULT_REGISTRY_SCHEMA_URL,
            "definitions": {},
        }
    ).validate()


def test_schema_validation_with_schema_path(tmp_path):
    r = requests.get(DEFAULT_REGISTRY_SCHEMA_URL)
    r.raise_for_status()
    (tmp_path / "schema.json").write_text(r.text)
    with pytest.raises(ValidationErrors, match="Validation error"):
        _ValidationDefault({"$schema": str(tmp_path / "schema.json")}).validate()
    _ValidationDefault({"$schema": str(tmp_path / "schema.json"), "definitions": {}}).validate()
