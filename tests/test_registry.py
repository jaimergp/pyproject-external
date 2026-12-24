# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs

import json
from functools import cache

import pytest

from pyproject_external import ExternalDependency, Registry
from pyproject_external._constants import DEFAULT_REGISTRY_SCHEMA_URL, REGISTRY_SCHEMA_VERSION
from pyproject_external._exceptions import ValidationErrors

_SMALL_REGISTRY = {
    "$schema": DEFAULT_REGISTRY_SCHEMA_URL,
    "schema_version": REGISTRY_SCHEMA_VERSION,
    "definitions": {
        "pkg:generic/arrow": {"description": "Apache Arrow"},
        "pkg:generic/make": {"description": "GNU Make"},
        "pkg:generic/openblas": {
            "description": "OpenBLAS",
            "provides": ["pkg:virtual/interface/blas"],
        },
        "pkg:github/apache/arrow": {
            "description": "Apache Arrow, on GitHub",
            "alias_of": "pkg:generic/arrow",
        },
        "pkg:github/gnu/make": {
            "description": "GNU Make, on GitHub",
            "alias_of": "pkg:generic/make",
        },
        "pkg:github/openmathlib/openblas": {
            "description": "OpenBLAS, on GitHub",
            "alias_of": "pkg:generic/openblas",
        },
        "pkg:virtual/interface/blas": {"description": "BLAS interface"},
        "pkg:virtual/interface/basic-linear-algebra-subprograms": {
            "description": "BLAS interface, spelled out",
            "alias_of": "pkg:virtual/interface/blas",
        },
    },
}


@cache
def default_registry() -> Registry:
    return Registry.from_default()


def test_registry():
    default_registry().validate()


@pytest.mark.parametrize(
    "id_",
    sorted(default_registry()),
)
def test_registry_ids_are_parsable(id_):
    assert ExternalDependency(id_).id == id_


@pytest.mark.parametrize(
    "id_,error",
    [
        ("dep:generic/bad-scheme", "it must be a PURL or str starting with 'pkg:'"),
        ("absolutely-not-a-purl", "it must be a PURL or str starting with 'pkg:'"),
        ("pkg:virtual/not-valid", "'pkg:virtual/\\*' only accepts 'compiler' or 'interface'"),
        ("pkg:virtual/not-valid/name", "'pkg:virtual/\\*' only accepts 'compiler' or 'interface'"),
        ("pkg:generic/versioned@2", "must not include a version"),
    ],
)
def test_registry_ids_fail_validation(id_, error):
    with pytest.raises(ValueError, match=error):
        ExternalDependency(id_)


def test_registry_dict_interface():
    reg = default_registry()
    assert reg.schema_version == REGISTRY_SCHEMA_VERSION
    assert "pkg:generic/arrow" in reg
    assert reg["pkg:generic/arrow"]["description"]
    assert reg.get("pkg:generic/does-not-exist") is None
    assert len(reg) == len(list(reg))
    assert all(key.startswith("pkg:") for key in reg)
    assert all(isinstance(value, dict) for value in reg.values())


def test_registry_from_path(tmp_path):
    path = tmp_path / "registry.json"
    path.write_text(json.dumps(_SMALL_REGISTRY))
    reg = Registry.from_path(path)
    assert reg.schema_version == REGISTRY_SCHEMA_VERSION
    assert dict(reg) == _SMALL_REGISTRY["definitions"]
    reg.validate()


def test_registry_unsupported_schema_version(tmp_path):
    path = tmp_path / "registry.json"
    # A v1 document
    path.write_text(
        json.dumps({"schema_version": 1, "definitions": [{"id": "pkg:generic/arrow"}]})
    )
    with pytest.raises(ValueError, match="not supported"):
        Registry.from_path(path)


@pytest.mark.parametrize("version", [2, "2", "1.0", "3.0", "2.0.1", "2.01", "v2.0", None])
def test_registry_invalid_schema_version(version):
    with pytest.raises(ValueError, match="not supported"):
        Registry._from_document({"schema_version": version, "definitions": {}})


def test_registry_newer_minor_schema_version(caplog):
    major, _, minor = REGISTRY_SCHEMA_VERSION.partition(".")
    newer = f"{major}.{int(minor) + 1}"
    reg = Registry._from_document({"schema_version": newer, "definitions": {}})
    assert reg.schema_version == newer
    assert f"Registry schema version '{newer}' is newer" in caplog.text


def test_registry_default_schema_version(caplog):
    reg = Registry._from_document({"definitions": {}})
    assert reg.schema_version == REGISTRY_SCHEMA_VERSION
    assert not caplog.text


def test_registry_is_a_plain_dict():
    reg = Registry(_SMALL_REGISTRY["definitions"])
    assert reg.schema_version == REGISTRY_SCHEMA_VERSION
    assert reg == _SMALL_REGISTRY["definitions"]
    reg.validate()
    for derived in (
        reg.copy(),
        reg | {"pkg:generic/zlib": {}},
        Registry(reg),
        Registry.fromkeys(reg, {}),
    ):
        assert isinstance(derived, Registry)
        assert set(reg) <= set(derived)
        derived.validate()


@pytest.mark.parametrize(
    "definitions",
    [
        pytest.param({"not-a-purl": {"description": "Not a PURL"}}, id="key-not-a-purl"),
        pytest.param({"pkg:generic/foo": {"provides": "not-a-purl"}}, id="provides-not-a-purl"),
        pytest.param({"pkg:generic/foo": {"unknown_key": "value"}}, id="unknown-key"),
    ],
)
def test_registry_validate_invalid_definitions(definitions):
    with pytest.raises(ValidationErrors):
        Registry(definitions).validate()


@pytest.mark.parametrize(
    "key,alias_of,provides",
    [
        ("pkg:generic/arrow", None, []),
        ("pkg:github/apache/arrow", "pkg:generic/arrow", []),
        ("pkg:generic/openblas", None, ["pkg:virtual/interface/blas"]),
        # aliases inherit `provides` from their canonical entry
        (
            "pkg:github/openmathlib/openblas",
            "pkg:generic/openblas",
            ["pkg:virtual/interface/blas"],
        ),
        ("pkg:virtual/interface/blas", None, []),
        # virtual entries can be aliases too
        (
            "pkg:virtual/interface/basic-linear-algebra-subprograms",
            "pkg:virtual/interface/blas",
            [],
        ),
    ],
)
def test_registry_alias_of_provides_and_canonical(key, alias_of, provides):
    reg = Registry(_SMALL_REGISTRY["definitions"])
    assert reg.alias_of(key) == alias_of
    assert reg.provides(key) == provides
    assert reg.is_canonical(key) is (alias_of is None)


def test_registry_provides_unknown():
    reg = Registry(_SMALL_REGISTRY["definitions"])
    for method in (reg.alias_of, reg.provides, reg.is_canonical):
        with pytest.raises(KeyError):
            method("pkg:generic/does-not-exist")


def test_default_registry_references_are_known():
    reg = default_registry()
    for key in reg:
        if alias_of := reg.alias_of(key):
            assert alias_of in reg, f"'{key}' is an alias of unknown '{alias_of}'"
            assert reg.is_canonical(alias_of), f"'{key}' is an alias of alias '{alias_of}'"
        for prov in reg.provides(key):
            assert prov in reg, f"'{key}' provides unknown '{prov}'"
            assert prov.startswith("pkg:virtual/"), f"'{key}' provides non-virtual '{prov}'"
