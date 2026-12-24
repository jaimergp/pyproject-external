# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs

import sys
from functools import cache

import pytest

from pyproject_external import Ecosystems, Mapping, Registry
from pyproject_external._exceptions import UnsupportedSpecError
from pyproject_external._mappings import (
    Command,
    CommandInstructions,
    MappedSpec,
    PackageManager,
)


@cache
def default_registry() -> Registry:
    return Registry.from_default()


@cache
def default_ecosystems() -> Ecosystems:
    return Ecosystems.from_default()


@cache
def small_conda_forge_mapping() -> Mapping:
    return Mapping(
        {
            "name": "conda-forge",
            "mappings": [
                {
                    "id": "pkg:generic/arrow",
                    "description": "C++ libraries for Apache Arrow",
                    "specs": "libarrow-all",
                    "urls": {"feedstock": "https://github.com/conda-forge/arrow-cpp-feedstock"},
                },
                {
                    "id": "pkg:generic/multi-arrow",
                    "description": "C++ libraries for Apache Arrow, with two specs",
                    "specs": ["libarrow-all", "libarrow"],
                    "urls": {"feedstock": "https://github.com/conda-forge/arrow-cpp-feedstock"},
                },
                {
                    "id": "pkg:generic/make",
                    "description": "GNU Make",
                    "specs": "make",
                    "urls": {"feedstock": "https://github.com/conda-forge/make-feedstock"},
                },
            ],
            "package_managers": [
                {
                    "name": "conda",
                    "commands": {
                        "install": {
                            "command": [
                                "conda",
                                "install",
                                "{}",
                            ],
                            "multiple_specifiers": "always",
                        },
                        "query": {"command": ["conda", "list", "-f", "{}"]},
                    },
                    "specifier_syntax": {
                        "exact_version": ["{name}=={version}"],
                        "name_only": ["{name}"],
                        "version_ranges": {
                            "and": ",",
                            "equal": "={version}",
                            "greater_than": ">{version}",
                            "greater_than_equal": ">={version}",
                            "less_than": "<{version}",
                            "less_than_equal": "<={version}",
                            "not_equal": "!={version}",
                            "syntax": ["{name}{ranges}"],
                        },
                    },
                },
                {
                    "name": "name-only-conda",
                    "commands": {
                        "install": {
                            "command": [
                                "conda",
                                "install",
                                "{}",
                            ],
                            "multiple_specifiers": "name-only",
                        },
                        "query": {"command": ["conda", "list", "-f", "{}"]},
                    },
                    "specifier_syntax": {
                        "exact_version": ["{name}", "--version", "{version}"],
                        "name_only": ["{name}"],
                        "version_ranges": {
                            "and": ",",
                            "equal": "={version}",
                            "greater_than": ">{version}",
                            "greater_than_equal": ">={version}",
                            "less_than": "<{version}",
                            "less_than_equal": "<={version}",
                            "not_equal": "!={version}",
                            "syntax": ["{name}{ranges}"],
                        },
                    },
                },
                {
                    "name": "single-spec-conda",
                    "commands": {
                        "install": {
                            "command": [
                                "conda",
                                "install",
                                "{}",
                            ],
                            "multiple_specifiers": "never",
                        },
                        "query": {"command": ["conda", "list", "-f", "{}"]},
                    },
                    "specifier_syntax": {
                        "exact_version": ["{name}", "--version", "{version}"],
                        "name_only": ["{name}"],
                        "version_ranges": {
                            "and": ",",
                            "equal": "={version}",
                            "greater_than": ">{version}",
                            "greater_than_equal": ">={version}",
                            "less_than": "<{version}",
                            "less_than_equal": "<={version}",
                            "not_equal": "!={version}",
                            "syntax": ["{name}{ranges}"],
                        },
                    },
                },
            ],
        }
    )


def test_ecosystems():
    default_ecosystems().validate()


@pytest.mark.parametrize("mapping", sorted(default_ecosystems().iter_names()))
def test_mappings(mapping):
    Mapping.from_name(mapping).validate()


def test_resolve_virtual_gcc():
    mapping = Mapping.from_name("fedora")
    registry = default_registry()
    arrow = next(
        iter(mapping.iter_by_id("pkg:virtual/compiler/c", resolve_with_registry=registry))
    )
    assert arrow["specs"]["build"] == ["gcc"]


def test_resolve_alias_arrow():
    mapping = Mapping.from_name("fedora")
    registry = default_registry()
    arrow = next(
        iter(mapping.iter_by_id("pkg:github/apache/arrow", resolve_with_registry=registry))
    )
    run_deps = arrow["specs"]["run"]
    assert len(run_deps) >= 1
    assert "libarrow" in run_deps


def test_ecosystem_get_mapping():
    assert default_ecosystems().get_mapping("fedora")
    assert default_ecosystems().get_mapping("does-not-exist", None) is None
    with pytest.raises(ValueError, match="cannot be found"):
        default_ecosystems().get_mapping("does-not-exist")


def test_mapping_iter_by_id():
    mapping = small_conda_forge_mapping()
    entry = next(mapping.iter_by_id("pkg:generic/arrow"))
    assert isinstance(entry, dict)
    assert entry["id"] == "pkg:generic/arrow"


def test_mapping_iter_by_id_resolve_with_registry():
    mapping = small_conda_forge_mapping()
    registry = Registry(
        {
            "pkg:generic/arrow": {"description": "Apache Arrow"},
            "pkg:generic/make": {"description": "GNU Make"},
            "pkg:github/apache/arrow": {"alias_of": "pkg:generic/arrow"},
            "pkg:github/gnu/make": {"alias_of": "pkg:generic/make"},
        }
    )
    assert next(mapping.iter_by_id("pkg:github/apache/arrow"), None) is None
    entry = next(mapping.iter_by_id("pkg:github/apache/arrow", resolve_with_registry=registry))
    assert entry["id"] == "pkg:generic/arrow"
    entry = next(mapping.iter_by_id("pkg:github/gnu/make", resolve_with_registry=registry))
    assert entry["id"] == "pkg:generic/make"
    # Unknown identifiers are not resolved, but do not error either
    assert (
        next(mapping.iter_by_id("pkg:generic/unknown", resolve_with_registry=registry), None)
        is None
    )


def test_mapping_iter_specs_by_id():
    mapping = small_conda_forge_mapping()
    specs = next(mapping.iter_specs_by_id("pkg:generic/arrow"))
    assert isinstance(specs, list)
    assert len(specs) == 1
    assert specs[0].name == "libarrow-all"
    assert specs[0].version == ""

    specs = next(mapping.iter_specs_by_id("pkg:generic/arrow", version=">=2"))
    assert isinstance(specs, list)
    assert len(specs) == 1
    assert specs[0].name == "libarrow-all"
    assert specs[0].version == ">=2"


@pytest.mark.parametrize(
    "version,expected",
    (
        ("", "libarrow-all"),
        ("==20", "libarrow-all=20"),
        (">20", "libarrow-all>20"),
        ("<22,>=21", "libarrow-all<22,>=21"),
    ),
)
@pytest.mark.parametrize("command_type", ["install", "query"])
def test_mapping_iter_commands(version, expected, command_type):
    mapping = small_conda_forge_mapping()
    commands = next(
        mapping.iter_commands(command_type, "pkg:generic/arrow", "conda", version=version)
    )
    assert isinstance(commands, list)
    assert len(commands) == 1
    if command_type == "install":
        assert commands[0].template == ["conda", "install", "{}"]
    elif command_type == "query":
        assert commands[0].template == ["conda", "list", "-f", "{}"]
    assert commands[0].arguments == [expected]


@pytest.mark.parametrize("version", ["", "==2"])
def test_mapping_iter_commands_name_only(version):
    mapping = small_conda_forge_mapping()
    commands = next(
        mapping.iter_commands(
            "install", "pkg:generic/multi-arrow", "name-only-conda", version=version
        )
    )
    assert isinstance(commands, list)
    if version:  # versioned, several commands
        assert len(commands) == 2
        assert commands[0].template == commands[1].template == ["conda", "install", "{}"]
        assert commands[0].arguments == ["libarrow-all=2"]
        assert commands[1].arguments == ["libarrow=2"]
    else:
        assert len(commands) == 1
        assert commands[0].template == ["conda", "install", "{}"]
        assert commands[0].arguments == ["libarrow-all", "libarrow"]


@pytest.mark.parametrize("version", ["", "==2"])
def test_mapping_iter_commands_single_spec(version):
    mapping = small_conda_forge_mapping()
    commands = next(
        mapping.iter_commands(
            "install", "pkg:generic/multi-arrow", "single-spec-conda", version=version
        )
    )
    assert isinstance(commands, list)
    assert len(commands) == 2
    assert commands[0].template == commands[1].template == ["conda", "install", "{}"]
    if version:  # versioned, several arguments
        assert commands[0].arguments == ["libarrow-all=2"]
        assert commands[1].arguments == ["libarrow=2"]
    else:
        assert commands[0].arguments == ["libarrow-all"]
        assert commands[1].arguments == ["libarrow"]


def test_mapping_commands():
    mapping = small_conda_forge_mapping()
    assert [
        "conda",
        "install",
        "make",
    ] in [
        command.render()
        for commands in mapping.iter_commands("install", "pkg:generic/make", "conda")
        for command in commands
    ]
    assert [
        "conda",
        "list",
        "-f",
        "make",
    ] in [
        command.render()
        for commands in mapping.iter_commands("query", "pkg:generic/make", "conda")
        for command in commands
    ]


def test_command_validation():
    with pytest.raises(ValueError, match="template"):
        Command(["pkg", "install"], ["name"])
    with pytest.raises(ValueError, match="template"):
        Command(["pkg", "install", "{}", "{}"], ["name"])
    with pytest.raises(ValueError, match="template"):
        Command(["pkg", "install", "{}{}"], ["name"])
    # This one is ok
    Command(["pkg", "install", "{}"], ["name"])


def test_command_merge():
    command1 = Command(["pkg", "install", "{}"], ["name1"])
    command2 = Command(["pkg", "install", "{}"], ["name2"])
    merged = Command.merge(command1, command2)
    assert merged.template == ["pkg", "install", "{}"]
    assert merged.arguments == ["name1", "name2"]


def test_command_merge_wrong():
    command1 = Command(["pkg", "install", "{}"], ["name1"])
    command2 = Command(["pkg", "update", "{}"], ["name2"])
    with pytest.raises(ValueError):
        Command.merge(command1, command2)


def test_command_instructions():
    instr = CommandInstructions(
        command_template=["pkg", "install", "{}"],
        requires_elevation=False,
        multiple_specifiers="always",
    )
    assert instr.render_template() == ["pkg", "install", "{}"]


def test_command_instructions_elevation():
    instr = CommandInstructions(
        command_template=["pkg", "install", "{}"],
        requires_elevation=True,
        multiple_specifiers="always",
    )
    if sys.platform.startswith("win"):
        assert instr.render_template() == ["runas", "pkg", "install", "{}"]
    else:
        assert instr.render_template() == ["sudo", "pkg", "install", "{}"]


def test_command_instructions_wrong():
    with pytest.raises(ValueError, match="command_template"):
        CommandInstructions(
            command_template=["pkg", "install"],
            requires_elevation=False,
            multiple_specifiers="always",
        )
    with pytest.raises(ValueError, match="multiple_specifiers"):
        CommandInstructions(
            command_template=["pkg", "install", "{}"],
            requires_elevation=False,
            multiple_specifiers="sometimes",
        )


_package_manager_pep440 = PackageManager.from_mapping_entry(
    {
        "name": "pkg",
        "commands": {
            "install": {
                "command": [
                    "pkg",
                    "install",
                    "{}",
                ],
                "multiple_specifiers": "always",
            },
            "query": {"command": ["pkg", "list", "{}"]},
        },
        "specifier_syntax": {
            "exact_version": ["{name}==={version}"],
            "name_only": ["{name}"],
            "version_ranges": {
                "and": ",",
                "equal": "={version}",
                "greater_than": ">{version}",
                "greater_than_equal": ">={version}",
                "less_than": "<{version}",
                "less_than_equal": "<={version}",
                "not_equal": "!={version}",
                "syntax": ["{name}{ranges}"],
            },
        },
    },
)


_package_manager_pep440_single_spec = PackageManager.from_mapping_entry(
    {
        "name": "pkg",
        "commands": {
            "install": {
                "command": [
                    "pkg",
                    "install",
                    "{}",
                ],
                "multiple_specifiers": "never",
            },
            "query": {"command": ["pkg", "list", "{}"]},
        },
        "specifier_syntax": {
            "exact_version": ["{name}==={version}"],
            "name_only": ["{name}"],
            "version_ranges": {
                "and": ",",
                "equal": "={version}",
                "greater_than": ">{version}",
                "greater_than_equal": ">={version}",
                "less_than": "<{version}",
                "less_than_equal": "<={version}",
                "not_equal": "!={version}",
                "syntax": ["--spec", "{name}", "--version", "{ranges}"],
            },
        },
    },
)


_package_manager_pep440_name_only = PackageManager.from_mapping_entry(
    {
        "name": "pkg",
        "commands": {
            "install": {
                "command": [
                    "pkg",
                    "install",
                    "{}",
                ],
                "multiple_specifiers": "name-only",
            },
            "query": {"command": ["pkg", "list", "{}"]},
        },
        "specifier_syntax": {
            "exact_version": ["{name}==={version}"],
            "name_only": ["{name}"],
            "version_ranges": {
                "and": ",",
                "equal": "={version}",
                "greater_than": ">{version}",
                "greater_than_equal": ">={version}",
                "less_than": "<{version}",
                "less_than_equal": "<={version}",
                "not_equal": "!={version}",
                "syntax": ["--spec", "{name}", "--version", "{ranges}"],
            },
        },
    },
)


_package_manager_name_only = PackageManager.from_mapping_entry(
    {
        "name": "pkg",
        "commands": {
            "install": {
                "command": [
                    "pkg",
                    "install",
                    "{}",
                ],
                "multiple_specifiers": "name-only",
            },
            "query": {"command": ["pkg", "list", "{}"]},
        },
        "specifier_syntax": {
            "exact_version": None,
            "name_only": ["--spec", "{name}"],
            "version_ranges": None,
        },
    },
)


_package_manager_exact_version_only = PackageManager.from_mapping_entry(
    {
        "name": "pkg",
        "commands": {
            "install": {
                "command": [
                    "pkg",
                    "install",
                    "{}",
                ],
                "multiple_specifiers": "always",
            },
            "query": {"command": ["pkg", "list", "{}"]},
        },
        "specifier_syntax": {
            "exact_version": ["--spec", "{name}", "--version", "{version}"],
            "name_only": ["--spec", "{name}"],
            "version_ranges": None,
        },
    },
)


_package_manager_names_only = PackageManager.from_mapping_entry(
    {
        "name": "pkg",
        "commands": {
            "install": {
                "command": [
                    "pkg",
                    "install",
                    "{}",
                ],
                "multiple_specifiers": "always",
            },
            "query": {"command": ["pkg", "list", "{}"]},
        },
        "specifier_syntax": {
            "exact_version": None,
            "name_only": ["--spec", "{name}"],
            "version_ranges": None,
        },
    },
)


_package_manager_gentoo = PackageManager.from_mapping_entry(
    {
        "name": "portage",
        "commands": {
            "install": {
                "command": ["emerge", "{}"],
                "multiple_specifiers": "always",
                "requires_elevation": True,
            },
            "query": {"command": ["portageq", "has_version", "/", "{}"]},
        },
        "specifier_syntax": {
            "exact_version": ["={name}-{version}"],
            "name_only": ["{name}"],
            "version_ranges": {
                "and": None,
                "equal": "={name}-{version}*",
                "greater_than": ">{name}-{version}",
                "greater_than_equal": ">={name}-{version}",
                "less_than": "<{name}-{version}",
                "less_than_equal": "<={name}-{version}",
                "not_equal": None,
                "syntax": ["{ranges}"],
            },
        },
    }
)


@pytest.mark.parametrize(
    "mgr,name,version,expected",
    (
        (_package_manager_pep440, "libarrow-all", "", ["libarrow-all"]),
        (_package_manager_pep440, "libarrow-all", "==20", ["libarrow-all=20"]),
        (_package_manager_pep440, "libarrow-all", ">20", ["libarrow-all>20"]),
        (_package_manager_pep440, "libarrow-all", "<22,>=21", ["libarrow-all<22,>=21"]),
        (_package_manager_name_only, "libarrow-all", "", ["--spec", "libarrow-all"]),
        (_package_manager_name_only, "libarrow-all", "==20", ValueError),
        (_package_manager_name_only, "libarrow-all", ">20", ValueError),
        (_package_manager_name_only, "libarrow-all", "<22,>=21", ValueError),
        (_package_manager_exact_version_only, "libarrow-all", "", ["--spec", "libarrow-all"]),
        (
            _package_manager_exact_version_only,
            "libarrow-all",
            "==20",
            ["--spec", "libarrow-all", "--version", "20"],
        ),
        (_package_manager_exact_version_only, "libarrow-all", ">20", ValueError),
        (_package_manager_exact_version_only, "libarrow-all", "<22,>=21", ValueError),
        (
            _package_manager_gentoo,
            "libarrow-all",
            "<22,>=21",
            ["<libarrow-all-22", ">=libarrow-all-21"],
        ),
        (_package_manager_gentoo, "libarrow-all", "==21", ["=libarrow-all-21*"]),
        (
            _package_manager_gentoo,
            "libarrow-all",
            "==21,<22",
            ["=libarrow-all-21*", "<libarrow-all-22"],
        ),
        (_package_manager_gentoo, "libarrow-all", "!=21", ValueError),
    ),
)
def test_package_manager_render_spec(mgr, name, version, expected):
    if expected is ValueError:
        with pytest.raises(expected):
            mgr.render_spec(MappedSpec(name, version))
    else:
        assert mgr.render_spec(MappedSpec(name, version)) == expected


def test_package_manager_render_spec_exact_version_fallback():
    # Without `equal` ranges, a single `==` constraint is downgraded to an exact pin
    mgr = PackageManager.from_mapping_entry(
        {
            "name": "pkg",
            "commands": {
                "install": {"command": ["pkg", "install", "{}"]},
                "query": {"command": ["pkg", "list", "{}"]},
            },
            "specifier_syntax": {
                "exact_version": ["{name}@{version}"],
                "name_only": ["{name}"],
                "version_ranges": {
                    "and": ",",
                    "equal": None,
                    "greater_than": ">{version}",
                    "greater_than_equal": ">={version}",
                    "less_than": "<{version}",
                    "less_than_equal": "<={version}",
                    "not_equal": None,
                    "syntax": ["{name}{ranges}"],
                },
            },
        }
    )
    assert mgr.render_spec(MappedSpec("libarrow-all", "==20")) == ["libarrow-all@20"]
    # ... but only when it is the only constraint
    assert mgr.render_spec(MappedSpec("libarrow-all", ">=20")) == ["libarrow-all>=20"]
    with pytest.raises(ValueError, match="'==20' in 'libarrow-all' is not supported"):
        mgr.render_spec(MappedSpec("libarrow-all", "==20,<21"))


@pytest.mark.parametrize("version", ["20", "2.*"])
def test_mapped_spec_rejects_literals(version):
    with pytest.raises(UnsupportedSpecError, match="MUST carry an operator"):
        MappedSpec("libarrow-all", version)


@pytest.mark.parametrize(
    "mgr,specs,expected",
    (
        (
            _package_manager_pep440_single_spec,
            [MappedSpec("libarrow-all", "")],
            [["pkg", "install", "libarrow-all"]],
        ),
        (
            _package_manager_pep440,
            [
                MappedSpec("libarrow-all", ""),
                MappedSpec("libarrow-all", ""),
            ],
            [["pkg", "install", "libarrow-all"]],  # deduplicated
        ),
        (
            _package_manager_pep440_single_spec,
            [
                MappedSpec("libarrow-all", ""),
                MappedSpec("libarrow-all", ""),
            ],
            [["pkg", "install", "libarrow-all"]],  # deduplicated
        ),
        (
            _package_manager_pep440,
            [MappedSpec("libarrow-all", "==20"), MappedSpec("make", "")],
            [["pkg", "install", "libarrow-all=20", "make"]],
        ),
        (
            _package_manager_exact_version_only,
            [MappedSpec("libarrow-all", "==20"), MappedSpec("make", "")],
            [["pkg", "install", "--spec", "libarrow-all", "--version", "20", "--spec", "make"]],
        ),
        (
            _package_manager_exact_version_only,
            [MappedSpec("libarrow-all", ">20"), MappedSpec("make", "")],
            ValueError,
        ),
        (
            _package_manager_pep440_single_spec,
            [
                MappedSpec("libarrow-all", ">20"),
                MappedSpec("make", ""),
                MappedSpec("cat", ""),
            ],
            [
                ["pkg", "install", "--spec", "libarrow-all", "--version", ">20"],
                ["pkg", "install", "make"],
                ["pkg", "install", "cat"],
            ],
        ),
        (
            _package_manager_pep440_name_only,
            [
                MappedSpec("libarrow-all", "<22,>=21"),
                MappedSpec("make", ""),
                MappedSpec("cat", ""),
            ],
            [
                ["pkg", "install", "make", "cat"],
                ["pkg", "install", "--spec", "libarrow-all", "--version", "<22,>=21"],
            ],
        ),
        (
            _package_manager_names_only,
            [
                MappedSpec("libarrow-all", "<22,>=21"),
                MappedSpec("make", ""),
                MappedSpec("cat", ""),
            ],
            ValueError,
        ),
    ),
)
def test_package_manager_render_commands(mgr, specs, expected):
    if expected is ValueError:
        with pytest.raises(expected):
            mgr.render_commands("install", specs)
    else:
        assert [command.render() for command in mgr.render_commands("install", specs)] == expected
