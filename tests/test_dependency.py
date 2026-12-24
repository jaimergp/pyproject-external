# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs
import sys

import pytest
from packaging.markers import Marker

from pyproject_external import ExternalDependency
from pyproject_external._dependency import parse_table, to_table
from pyproject_external._exceptions import (
    InvalidExternalEntryError,
    UnsupportedSpecError,
    VersionConstraintNotSupportedError,
)

THIS_PYTHON = f"{sys.version_info.major}.{sys.version_info.minor}"
OTHER_PYTHON = f"{sys.version_info.major + 1}.{sys.version_info.minor}"


@pytest.mark.parametrize("version", [">=2.0", "==2.0", "<3,>=2"])
def test_parse(version):
    (dep,) = ExternalDependency.from_table_item("pkg:pypi/requests", version)
    assert isinstance(dep, ExternalDependency)
    assert dep.id == "pkg:pypi/requests"
    assert dep.purl.type == "pypi"
    assert dep.purl.name == "requests"
    assert dep.version == version
    assert dep.marker is None


@pytest.mark.parametrize("version", ["*", "", " * "])
def test_parse_any_version(version):
    (dep,) = ExternalDependency.from_table_item("pkg:generic/make", version)
    assert dep.version == ""
    assert dep.to_table_value() == "*"


def test_parse_inline_table():
    (dep,) = ExternalDependency.from_table_item(
        "pkg:generic/libffi", {"version": ">=3", "marker": f"python_version == '{THIS_PYTHON}'"}
    )
    assert dep.version == ">=3"
    assert dep.marker == Marker(f"python_version == '{THIS_PYTHON}'")
    assert dep.evaluate_marker()
    assert dep.to_table_value() == {
        "version": ">=3",
        "marker": f'python_version == "{THIS_PYTHON}"',
    }


def test_parse_inline_table_defaults():
    (dep,) = ExternalDependency.from_table_item("pkg:generic/libffi", {"marker": ""})
    assert dep.version == ""
    assert dep.marker is None
    (dep,) = ExternalDependency.from_table_item("pkg:generic/libffi", {})
    assert dep.version == ""
    assert dep.marker is None


def test_parse_list_of_inline_tables():
    deps = ExternalDependency.from_table_item(
        "pkg:generic/libffi",
        [
            {"version": ">=3", "marker": f"python_version == '{THIS_PYTHON}'"},
            {"version": ">=2", "marker": f"python_version == '{OTHER_PYTHON}'"},
        ],
    )
    assert [dep.id for dep in deps] == ["pkg:generic/libffi"] * 2
    assert [dep.version for dep in deps] == [">=3", ">=2"]
    assert [dep.evaluate_marker() for dep in deps] == [True, False]


@pytest.mark.parametrize(
    "value,error",
    [
        ([], "must not be an empty list"),
        ([">=3"], "list items must be inline tables"),
        ({"version": ">=3", "extra": "x"}, "unknown keys"),
        ({"version": 3}, "version must be a string"),
        ({"marker": 3}, "marker must be a string"),
        ({"marker": "not a marker"}, "invalid environment marker"),
        (3, "must be a version string, an inline table or a list of inline tables"),
    ],
)
def test_parse_invalid_values(value, error):
    with pytest.raises(InvalidExternalEntryError, match=error):
        ExternalDependency.from_table_item("pkg:generic/libffi", value)


@pytest.mark.parametrize(
    "key,error",
    [
        ("dep:generic/libffi", "must be a PURL or str starting with 'pkg:'"),
        ("libffi", "must be a PURL or str starting with 'pkg:'"),
        ("pkg:libffi", "is not a valid PURL"),
        ("pkg:generic/libffi@3", "must not include a version"),
        ("pkg:virtual/libffi", "only accepts 'compiler' or 'interface'"),
        ("pkg:virtual/language/c", "only accepts 'compiler' or 'interface'"),
    ],
)
def test_parse_invalid_keys(key, error):
    with pytest.raises(InvalidExternalEntryError, match=error):
        ExternalDependency.from_table_item(key, "*")


def test_normalization():
    assert ExternalDependency("pkg:virtual/Compiler/C").id == "pkg:virtual/compiler/c"
    assert ExternalDependency("pkg:virtual/compiler/c++").id == "pkg:virtual/compiler/c++"
    assert ExternalDependency("pkg:github/Kitware/CMake").id == "pkg:github/kitware/cmake"
    dep = ExternalDependency("pkg:generic/cmake?repository_url=https://gitlab.kitware.com/cmake")
    assert dep.id == "pkg:generic/cmake?repository_url=https://gitlab.kitware.com/cmake"
    assert dep.base_id == "pkg:generic/cmake"


@pytest.mark.parametrize("version", ["2", "2.0", "2.*"])
def test_parse_version_literals(version):
    with pytest.raises(UnsupportedSpecError, match="MUST carry an operator"):
        ExternalDependency("pkg:pypi/requests", version)


def test_parse_invalid_versions():
    with pytest.raises(UnsupportedSpecError, match="not PEP440 compatible"):
        ExternalDependency("pkg:pypi/requests", ">=2.*")
    with pytest.raises(UnsupportedSpecError, match="not PEP440 compatible"):
        ExternalDependency("pkg:pypi/requests", "X.Y")
    with pytest.raises(UnsupportedSpecError, match="not PEP440 compatible"):
        ExternalDependency("pkg:pypi/requests", ">=X.Y")
    with pytest.raises(UnsupportedSpecError, match="not PEP440 compatible"):
        ExternalDependency("pkg:pypi/requests", "~!%%")
    with pytest.raises(VersionConstraintNotSupportedError, match="invalid operator '!='"):
        ExternalDependency("pkg:pypi/requests", "!=2.0")


def test_equality_and_hash():
    a = ExternalDependency("pkg:generic/make", "*", "os_name == 'posix'")
    b = ExternalDependency("pkg:generic/make", "", 'os_name=="posix"')
    assert a == b
    assert len({a, b}) == 1
    assert a != ExternalDependency("pkg:generic/make")


def test_str():
    assert str(ExternalDependency("pkg:generic/make")) == "pkg:generic/make"
    assert str(ExternalDependency("pkg:generic/make", ">=4")) == "pkg:generic/make (>=4)"
    assert (
        str(ExternalDependency("pkg:generic/make", ">=4", "os_name == 'posix'"))
        == 'pkg:generic/make (>=4); os_name == "posix"'
    )


def test_parse_table_roundtrip():
    table = {
        "pkg:virtual/compiler/c": "*",
        "pkg:generic/libffi": ">=3",
        "pkg:generic/openssl": {"version": ">=3", "marker": 'os_name == "posix"'},
        "pkg:generic/zlib": [
            {"version": ">=1.3", "marker": 'os_name == "posix"'},
            {"version": "*", "marker": 'os_name == "nt"'},
        ],
    }
    deps = parse_table(table)
    assert len(deps) == 5
    assert to_table(deps) == table


def test_parse_table_rejects_old_list_syntax():
    with pytest.raises(InvalidExternalEntryError, match="no longer supported"):
        parse_table(["dep:virtual/compiler/c"], "external.build-requires")


def test_parse_table_error_context():
    with pytest.raises(InvalidExternalEntryError, match=r"^\[external.host-requires\] 'pkg:"):
        parse_table({"pkg:generic/libffi@3": "*"}, "external.host-requires")
