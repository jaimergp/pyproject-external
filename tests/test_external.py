import json
import os
from dataclasses import fields
from pathlib import Path
from textwrap import dedent

try:
    import tomllib
except ImportError:
    import tomli as tomllib
import pytest

from pyproject_external import External, ExternalDependency
from pyproject_external._exceptions import InvalidExternalEntryError, ValidationErrors


def test_external(tmp_path, monkeypatch):
    monkeypatch.setenv("CONDA_PREFIX", str(tmp_path))
    toml = dedent(
        """
        [external.build-requires]
        "pkg:virtual/compiler/c" = "*"
        """
    )
    ext: External = External.from_pyproject_data(tomllib.loads(toml))
    ext.validate()
    assert len(ext.build_requires) == 1
    assert ext.build_requires[0] == ExternalDependency("pkg:virtual/compiler/c")
    assert ext.map_dependencies(
        "conda-forge",
        categories=("build_requires",),
        package_manager="conda",
    ) == ["c-compiler", "python"]
    install_commands = ext.install_commands(
        "conda-forge",
        categories=("build_requires",),
        package_manager="conda",
    )
    # We set CONDA_PREFIX=tmp_path, which is empty, so the injected python spec isn't pinned
    assert ["c-compiler", "python"] == install_commands[0].arguments


def test_external_optional():
    toml = dedent(
        """
        [external.optional-build-requires.extra]
        "pkg:generic/make" = "*"
        "pkg:generic/ninja" = "*"
        "pkg:generic/arrow" = "*"
        """
    )
    ext: External = External.from_pyproject_data(tomllib.loads(toml))
    ext.validate()
    assert len(ext.optional_build_requires) == 1
    assert len(ext.optional_build_requires["extra"]) == 3
    assert ext.optional_build_requires["extra"] == [
        ExternalDependency("pkg:generic/make"),
        ExternalDependency("pkg:generic/ninja"),
        ExternalDependency("pkg:generic/arrow"),
    ]
    assert ext.map_dependencies(
        "conda-forge",
        categories=("optional_build_requires",),
        package_manager="conda",
    ) == ["make", "ninja", "libarrow-all"]
    assert ["make", "ninja", "libarrow-all"] == ext.install_commands(
        "conda-forge",
        package_manager="conda",
    )[0].arguments


def test_external_dependency_groups():
    toml = dedent(
        """
        [external.dependency-groups.test]
        "pkg:generic/arrow" = "*"
        include-group = "test-compiled"

        [external.dependency-groups.test-compiled]
        "pkg:generic/make" = "*"
        "pkg:generic/ninja" = "*"
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    assert len(ext.dependency_groups) == 2
    assert len(ext.dependency_groups["test"]) == 3
    assert ext.dependency_groups["test"] == [
        ExternalDependency("pkg:generic/arrow"),
        ExternalDependency("pkg:generic/make"),
        ExternalDependency("pkg:generic/ninja"),
    ]
    assert ext.map_dependencies(
        "conda-forge",
        categories=("dependency_groups",),
        package_manager="conda",
    ) == ["libarrow-all", "make", "ninja"]
    assert [
        "libarrow-all",
        "make",
        "ninja",
    ] == ext.install_commands(
        "conda-forge",
        package_manager="conda",
    )[0].arguments


def test_crude_error_message():
    toml = dedent(
        """
        [external.build-requires]
        "pkg:generic/does-not-exist" = "*"
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    with pytest.raises(ValueError, match="does not have any") as exc:
        ext.map_dependencies("fedora", package_manager="dnf")
    assert "Is this dependency in the right category?" not in str(exc.value)


def test_informative_error_message():
    toml = dedent(
        """
        [external.build-requires]
        "pkg:generic/libyaml" = "*"
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    with pytest.raises(ValueError, match="Is this dependency in the right category?"):
        ext.map_dependencies("fedora", package_manager="dnf")


def test_crude_error_message_optional(caplog):
    toml = dedent(
        """
        [external.optional-build-requires.extra]
        "pkg:generic/does-not-exist" = "*"
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    ext.map_dependencies("fedora", package_manager="dnf")
    assert "does not have any" in caplog.text
    assert "Is this dependency in the right category?" not in caplog.text


def test_informative_error_message_optional(caplog):
    toml = dedent(
        """
        [external.optional-build-requires.extra]
        "pkg:generic/libyaml" = "*"
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    ext.map_dependencies("fedora", package_manager="dnf")
    assert "Is this dependency in the right category?" in caplog.text


def test_external_with_environment_markers_pass():
    toml = dedent(
        f"""
        [external.build-requires]
        "pkg:virtual/compiler/c" = {{ marker = 'os_name == "{os.name}"' }}
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    assert ext.to_dict() == {
        "external": {
            "build-requires": {
                "pkg:virtual/compiler/c": {"version": "*", "marker": f'os_name == "{os.name}"'},
            },
        },
    }
    assert len(ext.build_requires) == 1
    assert ext.build_requires[0] == ExternalDependency(
        "pkg:virtual/compiler/c", marker=f'os_name == "{os.name}"'
    )
    assert ext.map_dependencies(
        "conda-forge",
        categories=("build_requires",),
        package_manager="conda",
    ) == ["c-compiler", "python"]


def test_external_with_environment_markers_fail():
    toml = dedent(
        f"""
        [external.build-requires]
        "pkg:virtual/compiler/c" = {{ marker = 'os_name != "{os.name}"' }}
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    assert (
        ext.map_dependencies(
            "conda-forge",
            categories=("build_requires",),
            package_manager="conda",
        )
        == []
    )


def test_external_map_dependencies():
    toml = dedent(
        """
        [external.optional-build-requires.extra]
        "pkg:generic/arrow" = "*"
        """
    )
    ext: External = External.from_pyproject_data(tomllib.loads(toml))
    assert ext.map_dependencies("conda-forge", package_manager="conda") == ["libarrow-all"]


def test_external_map_versioned_dependencies():
    toml = dedent(
        """
        [external.optional-build-requires.extra]
        "pkg:generic/arrow" = ">=2"
        """
    )
    ext: External = External.from_pyproject_data(tomllib.loads(toml))
    assert ext.map_versioned_dependencies("conda-forge", package_manager="conda") == [
        "libarrow-all>=2"
    ]


def test_external_install_commands():
    toml = dedent(
        """
        [external.optional-build-requires.extra]
        "pkg:generic/arrow" = "*"
        "pkg:generic/make" = "*"
        """
    )
    ext: External = External.from_pyproject_data(tomllib.loads(toml))
    commands = ext.install_commands("conda-forge", package_manager="conda")
    assert len(commands) == 1
    assert commands[0].arguments == ["libarrow-all", "make"]


def test_external_query_commands():
    toml = dedent(
        """
        [external.optional-build-requires.extra]
        "pkg:generic/arrow" = "*"
        "pkg:generic/make" = "*"
        """
    )
    ext: External = External.from_pyproject_data(tomllib.loads(toml))
    commands = ext.query_commands("conda-forge", package_manager="conda")
    assert len(commands) == 2
    assert commands[0].arguments == ["libarrow-all"]
    assert commands[1].arguments == ["make"]


def _fake_conda_env(path: Path, **packages) -> Path:
    (path / "conda-meta").mkdir()
    (path / "conda-meta" / "history").touch()
    for name, version in packages.items():
        name = name.replace("_", "-")
        record = {"name": name, "version": version, "build": "0"}
        (path / "conda-meta" / f"{name}-{version}-0.json").write_text(json.dumps(record))
    return path


@pytest.mark.parametrize("deps", ({"pkg:virtual/compiler/c": "*"}, {"pkg:generic/python": "*"}))
def test_python_pinned_to_conda_env(tmp_path, monkeypatch, deps):
    # python-freethreading must not be mistaken for python
    prefix = _fake_conda_env(tmp_path, python="3.14.10", python_freethreading="3.15.0")
    monkeypatch.setenv("CONDA_PREFIX", str(prefix))
    ext = External.from_pyproject_data({"external": {"build-requires": deps}})
    for mgr in ("conda", "micromamba"):
        commands = ext.install_commands("conda-forge", package_manager=mgr)
        assert "python>=3.14,<3.15" in commands[0].arguments
        # without versions, the spec is plain again
        assert "python" in ext.map_dependencies("conda-forge", package_manager=mgr)


def test_python_not_pinned_without_python_in_conda_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CONDA_PREFIX", str(_fake_conda_env(tmp_path)))
    ext = External.from_pyproject_data(
        {"external": {"build-requires": {"pkg:virtual/compiler/c": "*"}}}
    )
    commands = ext.install_commands("conda-forge", package_manager="micromamba")
    assert ["c-compiler", "python"] == commands[0].arguments


def test_python_explicit_version_not_pinned(tmp_path, monkeypatch):
    monkeypatch.setenv("CONDA_PREFIX", str(_fake_conda_env(tmp_path, python="3.14.10")))
    ext = External.from_pyproject_data(
        {"external": {"build-requires": {"pkg:generic/python": ">=3.12"}}}
    )
    commands = ext.install_commands("conda-forge", package_manager="micromamba")
    assert ["python>=3.12"] == commands[0].arguments


def test_python_not_pinned_outside_conda(tmp_path, monkeypatch):
    # Distro packages track the system Python; no pin there (and apt can't do ranges)
    monkeypatch.setenv("CONDA_PREFIX", str(_fake_conda_env(tmp_path, python="3.14.10")))
    ext = External.from_pyproject_data(
        {"external": {"build-requires": {"pkg:virtual/compiler/c": "*"}}}
    )
    commands = ext.install_commands("ubuntu", package_manager="apt")
    assert "python3-dev" in commands[0].arguments


@pytest.mark.parametrize(
    "overrides",
    (
        {"pkg:generic/patch": "m2-patch"},
        {"pkg:generic/patch": ["m2-patch"]},
        {"build": {"pkg:generic/patch": "m2-patch"}},
    ),
)
def test_mapping_overrides(monkeypatch, overrides):
    monkeypatch.setenv("_PYPROJECT_EXTERNAL_MAPPING_OVERRIDES", json.dumps(overrides))
    ext = External.from_pyproject_data(
        {"external": {"build-requires": {"pkg:generic/patch": ">=2.7", "pkg:generic/make": "*"}}}
    )
    assert ext.map_dependencies("conda-forge", package_manager="micromamba") == [
        "m2-patch",
        "make",
    ]
    commands = ext.install_commands("conda-forge", package_manager="micromamba")
    assert commands[0].arguments == ["m2-patch>=2.7", "make"]


def test_mapping_overrides_other_specs_type(monkeypatch):
    monkeypatch.setenv(
        "_PYPROJECT_EXTERNAL_MAPPING_OVERRIDES", json.dumps({"run": {"pkg:generic/patch": "x"}})
    )
    ext = External.from_pyproject_data(
        {"external": {"build-requires": {"pkg:generic/patch": "*"}}}
    )
    assert ext.map_dependencies("conda-forge", package_manager="micromamba") == ["patch"]


def test_external_dependency_groups_include_list_and_nested():
    toml = dedent(
        """
        [external.dependency-groups.all]
        include-group = ["Test_Compiled", "docs"]
        "pkg:generic/arrow" = "*"

        [external.dependency-groups.test-compiled]
        "pkg:generic/make" = "*"
        include-group = "base"

        [external.dependency-groups.docs]
        "pkg:generic/make" = "*"

        [external.dependency-groups.base]
        "pkg:generic/ninja" = ">=1.10"
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    # Included groups are inserted where the include-group key is; duplicates are dropped
    assert ext.dependency_groups["all"] == [
        ExternalDependency("pkg:generic/make"),
        ExternalDependency("pkg:generic/ninja", ">=1.10"),
        ExternalDependency("pkg:generic/arrow"),
    ]
    assert ext.dependency_groups["test-compiled"] == [
        ExternalDependency("pkg:generic/make"),
        ExternalDependency("pkg:generic/ninja", ">=1.10"),
    ]
    assert ext.map_dependencies(
        "conda-forge",
        categories=("dependency_groups",),
        group_name="all",
        package_manager="conda",
    ) == ["make", "ninja", "libarrow-all"]


@pytest.mark.parametrize(
    "groups,error",
    [
        (
            {"a": {"include-group": "b"}, "b": {"include-group": "a"}},
            "Cyclic dependency group include",
        ),
        ({"a": {"include-group": "a"}}, "a includes itself"),
        ({"a": {"include-group": "missing"}}, "Dependency group 'missing' not found"),
        ({"a": {"include-group": 1}}, "must be a group name or a list of group names"),
        ({"a": {}, "A": {}}, "Duplicate dependency group names"),
        ({"a": ["dep:generic/make"]}, "no longer supported"),
    ],
)
def test_external_dependency_groups_errors(groups, error):
    with pytest.raises(InvalidExternalEntryError, match=error):
        External.from_pyproject_data({"external": {"dependency-groups": groups}})


def test_external_multiple_markers():
    toml = dedent(
        f"""
        [external.host-requires]
        "pkg:generic/arrow" = [
            {{ version = ">=2", marker = 'os_name == "{os.name}"' }},
            {{ version = ">=1", marker = 'os_name != "{os.name}"' }},
        ]
        """
    )
    ext = External.from_pyproject_data(tomllib.loads(toml))
    assert len(ext.host_requires) == 2
    assert ext.map_versioned_dependencies("conda-forge", package_manager="conda") == [
        "libarrow-all>=2"
    ]


def test_external_to_dict_roundtrip():
    external = {
        "build-requires": {"pkg:virtual/compiler/c": "*", "pkg:generic/make": ">=4"},
        "host-requires": {
            "pkg:generic/openssl": [
                {"version": ">=3", "marker": 'os_name == "posix"'},
                {"version": "*", "marker": 'os_name == "nt"'},
            ],
        },
        "optional-dependencies": {"extra": {"pkg:generic/arrow": "*"}},
    }
    ext = External.from_pyproject_data({"external": external})
    assert ext.to_dict() == {"external": external}
    # Parsed objects are accepted too
    assert External(**{f.name: getattr(ext, f.name) for f in fields(ext)}) == ext


def test_external_old_list_syntax_is_rejected():
    with pytest.raises(InvalidExternalEntryError, match=r"\[external.build-requires\].*no longer"):
        External.from_pyproject_data({"external": {"build-requires": ["dep:virtual/compiler/c"]}})
    with pytest.raises(
        InvalidExternalEntryError, match=r"\[external.optional-dependencies.extra\].*no longer"
    ):
        External.from_pyproject_data(
            {"external": {"optional-dependencies": {"extra": ["dep:generic/make"]}}}
        )


def test_external_validate_errors():
    ext = External.from_pyproject_data(
        {"external": {"build-requires": {"pkg:generic/does-not-exist": "*"}}}
    )
    with pytest.raises(ValidationErrors) as exc:
        ext.validate()
    assert "'pkg:generic/does-not-exist' is not recognized" in str(exc.value.exceptions[0])
    ext.validate(raises=False)  # only warns


@pytest.mark.parametrize(
    "dep_id,suggestion",
    [
        ("pkg:github/apache/arrow", "pkg:generic/arrow"),
        ("pkg:github/kitware/cmake", "pkg:generic/cmake"),
        ("pkg:github/openmathlib/openblas", "pkg:generic/openblas"),
    ],
)
def test_external_validate_not_canonical(dep_id, suggestion):
    ext = External.from_pyproject_data({"external": {"build-requires": {dep_id: "*"}}})
    with pytest.raises(ValidationErrors) as exc:
        ext.validate()
    msg = str(exc.value.exceptions[0])
    assert f"'{dep_id}' is not using a canonical reference" in msg
    assert msg.endswith(f"Try with '{suggestion}' instead.")
    ext.validate(canonical=False)


def test_external_validate_with_qualifiers():
    ext = External.from_pyproject_data(
        {
            "external": {
                "build-requires": {
                    "pkg:generic/cmake?repository_url=https://gitlab.kitware.com/cmake/cmake": "*"
                }
            }
        }
    )
    ext.validate()


def test_external_virtual_version_ignored(caplog):
    ext = External.from_pyproject_data(
        {"external": {"build-requires": {"pkg:virtual/compiler/c": ">=11"}}}
    )
    commands = ext.install_commands("ubuntu", package_manager="apt")
    assert "gcc" in commands[0].arguments
    assert "not supported for virtual dependencies" in caplog.text


def test_single_package_manager_is_picked():
    ext = External.from_pyproject_data({"external": {"build-requires": {"pkg:generic/make": "*"}}})
    # fedora only has 'dnf'
    assert ext.map_dependencies("fedora") == ["make"]
    # conda-forge has several, so one must be chosen
    with pytest.raises(ValueError, match="Choose a package manager"):
        ext.map_dependencies("conda-forge")
