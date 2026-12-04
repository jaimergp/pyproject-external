# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs

"""
High-level API to handle `[external]` metadata tables.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, field, fields
from difflib import SequenceMatcher
from hashlib import sha256
from itertools import chain
from pathlib import Path
from typing import TYPE_CHECKING

from dependency_groups import resolve as _resolve_pep735_dependency_groups

try:
    import tomllib
except ImportError:
    import tomli as tomllib

if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import Any, Literal, Self, TypeAlias

    ExternalKeys: TypeAlias = Literal[
        "build_requires",
        "host_requires",
        "dependencies",
        "optional_build_requires",
        "optional_host_requires",
        "optional_dependencies",
        "dependency_groups",
    ]

from packageurl import PackageURL
from packaging.markers import Marker

from ._exceptions import ExternalTableNotFoundError
from ._registry import Command, MappedSpec, Mapping, Registry
from ._system import conda_env_python_version

log = logging.getLogger(__name__)

def _toml_name(category: str) -> str:
    return f"external.{category.replace('_', '-')}"


def _resolve_dependency_groups(
    groups: dict[str, dict[str, Any] | list[ExternalDependency]],
) -> dict[str, list[ExternalDependency]]:
    """
    Parse the `[external.dependency-groups]` tables, expanding `include-group` keys.

    Each group is a table of `pkg:` PURLs, like any other `[external]` table, plus an optional
    `include-group` key whose value is a group name (or a list of them). The dependencies of the
    included groups are inserted at the position of the `include-group` key.

    Resolution is delegated to `dependency_groups.resolve()` (group name normalization,
    cycle detection, etc). That function expects PEP 735 lists of Python requirements, so each
    dependency is passed as a placeholder (its sha256 hash, which is a valid requirement name)
    and each `include-group` value as `{include-group = "..."}` items. The placeholders are then
    converted back to the original dependencies.

    :returns: A dictionary mapping each group name to its fully resolved dependencies.
    """
    context = _toml_name("dependency_groups")
    if not isinstance(groups, dict):
        raise InvalidExternalEntryError(
            f"[{context}] Expected a table of groups, but found {groups!r}."
        )
    placeholders: dict[str, ExternalDependency] = {}

    def placeholder(dep: ExternalDependency) -> str:
        hashed = sha256(str(dep).encode()).hexdigest()
        placeholders[hashed] = dep
        return hashed

    pep735_groups: dict[str, list[str | dict[str, str]]] = {}
    for name, table in groups.items():
        group_context = f"{context}.{name}"
        if isinstance(table, list) and all(isinstance(d, ExternalDependency) for d in table):
            pep735_groups[name] = [placeholder(dep) for dep in table]
            continue
        if not isinstance(table, dict):
            # Let parse_table() produce the error message (e.g. for the old list syntax)
            parse_table(table, group_context)
        items: list[str | dict[str, str]] = []
        for key, value in table.items():
            if key != INCLUDE_GROUP_KEY:
                items.extend(placeholder(dep) for dep in parse_table({key: value}, group_context))
                continue
            included = [value] if isinstance(value, str) else value
            if not isinstance(included, list) or not all(isinstance(i, str) for i in included):
                raise InvalidExternalEntryError(
                    f"[{group_context}] '{INCLUDE_GROUP_KEY}' must be a group name "
                    f"or a list of group names, but found {value!r}."
                )
            items.extend({"include-group": included_name} for included_name in included)
        pep735_groups[name] = items

    try:
        return {
            name: list(
                dict.fromkeys(
                    placeholders[hashed]
                    for hashed in _resolve_pep735_dependency_groups(pep735_groups, name)
                )
            )
            for name in pep735_groups
        }
    except (ValueError, LookupError) as exc:
        raise InvalidExternalEntryError(f"[{context}] {exc}") from exc


@dataclass
class External:
    """
    High-level dataclass API to handle `[external]` metadata tables as introduced in PEP 725.

    Each `[external]` category is available as:

    - `build_requires` / `host_requires` / `dependencies`: list of `DepURL` objects.
    - `optional_build_requires` / `optional_host_requires` / `optional_dependencies`
      / `dependency_groups`: dict that maps group names to a list of `DepURL` objects.

    Note that DepURL strings will be parsed on load and cause validation errors if not well-formed.

    The public API includes:

    - `from_pyproject_path()` / `from_pyproject_data()`: initialize `External()` from existing
      `pyproject.toml` files or payloads, respectively.
    - `to_dict()`: dump the `[external]` table as a dictionary.
    - `iter()` / `iter_optional()`: iterate over the different DepURL tables.
    - `map_dependencies()` / `map_versioned_dependencies`: Transform the `DepURL` objects into
      ecosystem-specific package identifiers, dropping or keep version constraints, respectively.
    - `install_commands()` / `query_commands()`: Generate package-manager-specific commands to
      install or query the specified external dependencies, respectively.
    - `validate()`: Perform some checks on all `DepURL` objects, including whether they are well
      formed and whether they are canonical as per the default `Registry()`.
    """

    build_requires: PackageURLTable = field(default_factory=dict)
    host_requires: PackageURLTable = field(default_factory=dict)
    dependencies: PackageURLTable = field(default_factory=dict)
    optional_build_requires: dict[str, PackageURLTable] = field(default_factory=dict)
    optional_host_requires: dict[str, PackageURLTable] = field(default_factory=dict)
    optional_dependencies: dict[str, PackageURLTable] = field(default_factory=dict)
    dependency_groups: dict[str, PackageURLTable] = field(default_factory=dict)

    def __post_init__(self):
        self._registry = None
        self._group_keys = (
            "optional_build_requires",
            "optional_host_requires",
            "optional_dependencies",
            "dependency_groups",
        )
        for name, urls_or_group in asdict(self).items():
            if name in self._group_keys:
                if name == "dependency_groups":
                    flattened = _resolve_dependency_groups_with_hashed_deps(urls_or_group)
                else:
                    flattened = urls_or_group
                coerced = {
                    group_name: [DepURL.from_string(url) for url in urls]
                    for group_name, urls in flattened.items()
                }
                setattr(self, name, coerced)
            else:
                # coerce to DepURL and validate
                setattr(self, name, [DepURL.from_string(url) for url in urls_or_group])

    @classmethod
    def from_pyproject_path(cls, path: os.PathLike | Path) -> Self:
        """
        Instantiate `External()` from a `pyproject.toml` file by path.

        :param path: The path to the `pyproject.toml` file.
        :returns: Instance of `External`.
        """
        with open(path, "rb") as f:
            data = tomllib.load(f)
        return cls.from_pyproject_data(data)

    @classmethod
    def from_pyproject_data(cls, data: dict[str, Any]) -> Self:
        """
        Instantiate `External()` from a pyproject metadata contents. Only the `external`
        table is processed.

        :param data: The pyproject contents, as a dictionary.
        :returns: Instance of `External`.
        """
        try:
            return cls(**{k.replace("-", "_"): v for k, v in data["external"].items()})
        except KeyError:
            raise ExternalTableNotFoundError("Pyproject data does not have an 'external' table.")

    @property
    def registry(self) -> Registry:
        """
        An instance of the default `Registry` class. Mostly used for canonical checks.
        """
        if self._registry is None:
            self._registry = Registry.from_default()
        return self._registry

    def to_dict(
        self,
        mapped_for: str | None = None,
        package_manager: str | None = None,
        with_version: bool = True,
    ) -> dict[str, list[str] | dict[str, list[str]]]:
        """
        Dumps the `[external]` table as a dictionary, with or without mapping.

        :param mapped_for: Target ecosystem name, if any. When provided, the dictionary
            will contain the corresponding package names for each DepURL entry. If not,
            it will contain the normalized DepURL entries, as strings.
        :param package_manager: The package manager name that will further inform the
            mapping syntax for the target ecosystem. If not provided, the first one
            available in the ecosystem mapping will be used.
        :param with_version: Whether to keep or drop the version constraints when mapping
            dependencies, if supported and applicable.
        :returns: A dictionary that resembles the `[external]` table, optionally with
            mapped dependencies instead of DepURLs.
        """
        result = {}
        mapping_method = self.map_versioned_dependencies if with_version else self.map_dependencies
        for name, value in asdict(self).items():
            if not value:
                continue
            if name in self._group_keys:
                new_value = {}
                for group_name, urls in value.items():
                    if mapped_for is not None:
                        urls = mapping_method(
                            mapped_for,
                            categories=(name,),
                            group_name=group_name,
                            package_manager=package_manager,
                        )
                    else:
                        urls = [url.to_string(drop_environment_marker=False) for url in urls]
                    new_value[group_name] = urls
                value = new_value
            else:
                if mapped_for is not None:
                    value = mapping_method(
                        mapped_for,
                        categories=(name,),
                        package_manager=package_manager,
                    )
                else:
                    value = [url.to_string(drop_environment_marker=False) for url in value]
            result[name] = value
        return {"external": result}

    def iter(
        self,
        *categories: Literal[
            "build_requires",
            "host_requires",
            "dependencies",
        ],
    ) -> Iterable[ExternalDependency]:
        """
        Iterate over all the required dependencies, optionally filtering by category.

        :param categories: Which categories to iterate over. If not provided,
            all categories will be included.
        :yields: `ExternalDependency` objects.
        """
        if not categories:
            categories = (
                "build_requires",
                "host_requires",
                "dependencies",
            )
        for category in categories:
            yield from getattr(self, category)

    def iter_optional(
        self,
        *categories: Literal[
            "optional_build_requires",
            "optional_host_requires",
            "optional_dependencies",
            "dependency_groups",
        ],
        group_name: str | None = None,
    ) -> Iterable[ExternalDependency]:
        """
        Iterate over all the non-required dependencies, optionally filtering by category and group.

        :param categories: Which categories to iterate over. If not provided,
            all categories will be included.
        :param group_name: Which group name to include from each category. If not provided,
            all groups will be included.
        :yields: `ExternalDependency` objects.
        """
        for _, dep in self.iter_optional_with_group_names(*categories, group_name=group_name):
            yield dep

    def iter_optional_with_group_names(
        self,
        *categories: Literal[
            "optional_build_requires",
            "optional_host_requires",
            "optional_dependencies",
            "dependency_groups",
        ],
        group_name: str | None = None,
    ) -> Iterable[tuple[str, ExternalDependency]]:
        """
        Iterate over all the non-required dependencies, optionally filtering by category and group.
        This version returns the group name the dependency belongs to, along with the dependency.

        :param categories: Which categories to iterate over. If not provided,
            all categories will be included.
        :param group_name: Which group name to include from each category. If not provided,
            all groups will be included.
        :yields: Tuples of group name and its `ExternalDependency` objects.
        """
        if not categories:
            categories = (
                "optional_build_requires",
                "optional_host_requires",
                "optional_dependencies",
                "dependency_groups",
            )

        for category in categories:
            if group_name is not None:
                for dependency in getattr(self, category).get(group_name, ()):
                    yield group_name, dependency
            else:
                for name, dependencies in getattr(self, category).items():
                    for dependency in dependencies:
                        yield name, dependency

    def validate(self, canonical: bool = True, raises: bool = True) -> None:
        """
        Check whether the included DepURLs are recognized in the central registry.

        :param canonical: Check whether the included DepURLs are recognized as canonical (not
            aliases).
        :warns: Whether one or more DepURLs are not part of the central registry or canonical.
        """
        exceptions = []
        seen = set()
        for url in chain(self.iter(), self.iter_optional()):
            if url in seen:
                continue
            try:
                self._validate_url(url, canonical=canonical, raises=raises)
            except ValueError as exc:
                exceptions.append(exc)
            seen.add(url)
        if exceptions:
            raise ExceptionGroup("Validation errors", exceptions)

    def _validate_url(self, url: DepURL, canonical: bool = True, raises: bool = True) -> None:
        unique_urls = set()
        unique_strs = []
        for id_ in self.registry.iter_unique_ids():
            unique_strs.append(id_)
            unique_urls.add(DepURL.from_string(id_))
        # Clean a bit
        components = url.to_dict()
        components.pop("version", None)
        components.pop("qualifiers", None)
        components.pop("subpath", None)
        url = DepURL(**components)

        if url not in unique_urls:
            most_similar = sorted(
                unique_strs,
                key=lambda i: SequenceMatcher(None, str(url), i).ratio(),
                reverse=True,
            )[:5]
            msg = (
                f"Dep URL '{url}' is not recognized in the central registry. "
                f"Did you mean any of {most_similar}'?"
            )
            if raises:
                raise ValueError(msg)
            log.warning(msg)
            return
        if canonical:
            canonical_entries = {item["id"] for item in self.registry.iter_canonical()}
            if str(url) not in canonical_entries:
                for d in self.registry.iter_by_id(url):
                    if provides := d.get("provides"):
                        references = ", ".join(provides)
                        break
                else:
                    references = None
                msg = f"'{dep_id}' is not using a canonical reference."
                if references:
                    msg += f" Try with one of: {references}."
                if raises:
                    raise ValueError(msg)
                log.warning(msg)

    def _map_deps_or_command_impl(
        self,
        ecosystem: str,
        categories: Iterable[ExternalKeys] | None = None,
        group_name: str | None = None,
        package_manager: str | None = None,
        with_version: bool = True,
        return_type: Literal["specs", "install_commands", "query_commands"] = "specs",
    ) -> list[str] | list[list[str]]:
        mapping = Mapping.from_name(ecosystem)
        package_manager_names = [mgr["name"] for mgr in mapping.package_managers]
        if package_manager is None:
            if package_manager_names == 1:
                package_manager = package_manager_names[0]
            else:
                raise ValueError(f"Choose a package manager: {package_manager_names}")
        elif package_manager not in package_manager_names:
            raise ValueError(
                f"package_manager '{package_manager}' not recognized. "
                f"Choose one of {package_manager_names}."
            )

        categories = categories or tuple(f.name for f in fields(self))
        include_python_dev = False
        category_to_specs_type = {
            "build_requires": "build",
            "host_requires": "host",
            "dependencies": "run",
            "optional_build_requires": "build",
            "optional_host_requires": "host",
            "optional_dependencies": "run",
            "dependency_groups": "run",
        }
        mapped_specs = []
        for category in categories:
            required = category not in self._group_keys
            try:
                specs_type = category_to_specs_type[category]
            except KeyError:
                raise ValueError(f"Unrecognized category '{category}'.")

            if required:
                category_iterator = ((None, dep) for dep in self.iter(category))
            else:
                category_iterator = self.iter_optional_with_group_names(
                    category, group_name=group_name
                )
            for _, dep in category_iterator:
                dep: DepURL
                dep_str = dep.to_string()
                if not dep.evaluate_environment_marker():
                    log.info(
                        "Skipping %s because its environment marker e",
                        dep.to_string(drop_environment_marker=False),
                    )
                    continue
                if specs_type == "build" and dep_str in (
                    "dep:virtual/compiler/c",
                    "dep:virtual/compiler/c++",
                    "dep:virtual/compiler/cxx",
                    "dep:virtual/compiler/cpp",
                ):
                    include_python_dev = True
                if specs := self._process_one_dependency(
                    mapping,
                    category,
                    ecosystem,
                    dep,
                    specs_type,
                    with_version,
                    required,
                ):
                    mapped_specs.extend(specs)

        if include_python_dev and (
            python_specs := self._process_one_dependency(
                mapping,
                "build_requires",
                ecosystem,
                "dep:generic/python",
                "build",
                with_version=with_version,
                required=True,
            )
        ):
            mapped_specs.extend(python_specs)
        mgr = mapping.get_package_manager(package_manager)
        if return_type in ("install_commands", "query_commands"):
            return mgr.render_commands(return_type.split("_")[0], mapped_specs)
        # return_type == "specs"
        if with_version:
            return list(chain(*(mgr.render_spec(spec) for spec in mapped_specs)))
        # no version:
        return list(dict.fromkeys([spec.name for spec in mapped_specs]))

    def _override_one_dependency(
        self,
        dep_id: str,
        version: str,
        specs_type: str,
    ) -> list[MappedSpec] | None:
        """
        Users can pass an environment variable '_PYPROJECT_EXTERNAL_MAPPING_OVERRIDES'
        whose value is a JSON dictionary with one of the following schemas:

            {
                "pkg:...": "package-name" | ["package-name1", "package-name2"],
                # Or if you need to be more specific per type...
                "build" | "host" | "run": {
                    "pkg:...": "package-name" | ["package-name1", "package-name2"]
                }
            }
        """
        if overrides_str := os.environ.get("_PYPROJECT_EXTERNAL_MAPPING_OVERRIDES"):
            overrides = json.loads(overrides_str)
            if "@" in dep_str and not dep_str.startswith("dep:virtual/"):
                # TODO: Virtual versions are not implemented
                # (e.g. how to map a language standard to a concrete version)
                dep_str, version = dep_str.split("@", 1)
            else:
                version = ""
            if specs := (overrides.get(specs_type, {}).get(dep_str) or overrides.get(dep_str)):
                if isinstance(specs, str):
                    specs = [specs]
                if not with_version:
                    version = ""
                return [MappedSpec(name=spec, version=version, source=dep_str) for spec in specs]
        return None

    @staticmethod
    def _pin_to_conda_env_python(dep_str: str) -> str:
        """
        An unversioned `python` request lets conda and micromamba move the environment to a new
        Python minor version (they skip their own automatic Python pin when `python` is one of
        the requested specs). That breaks every compiled package already in the environment
        and forces a relink of all the `noarch: python` packages. Constrain it to the minor
        version already installed, if any.
        """
        if version := conda_env_python_version():
            major, minor = version
            log.info("Pinning Python to %s.%s, as in the target conda environment.", major, minor)
            return f"{dep_str}@>={major}.{minor},<{major}.{minor + 1}"
        return dep_str

    def _process_one_dependency(
        self,
        mapping: Mapping,
        category: str,
        ecosystem: str,
        dep_str: str,
        specs_type: str,
        with_version: bool,
        required: bool,
    ) -> list[MappedSpec]:
        # Let overrides take precedence
        if overridden := self._override_one_dep_url(dep_str, specs_type, with_version):
            return overridden

        if ecosystem == "conda-forge" and dep_str == "dep:generic/python":
            dep_str = self._pin_to_conda_env_python(dep_str)

        for specs in mapping.iter_specs_by_id(
            dep_str,
            specs_type=specs_type,
            resolve_with_registry=self.registry,
        ):
            if specs:
                if with_version:
                    return specs
                # drop version
                return [
                    MappedSpec(name=spec.name, version="", source=spec.source) for spec in specs
                ]
        msg = (
            f"[{category}] '{dep_str}' does not have any '{specs_type}' mappings in '{ecosystem}'!"
        )
        if next(
            mapping.iter_specs_by_id(dep_str, resolve_with_registry=self.registry),
            None,
        ):
            msg += (
                " There are mappings available in other categories, though."
                " Is this dependency in the right category?"
            )
        if required:
            raise ValueError(msg)
        log.warning(msg)
        return []

    def map_dependencies(
        self,
        ecosystem: str,
        categories: Iterable[ExternalKeys] | None = None,
        group_name: str | None = None,
        package_manager: str | None = None,
    ) -> list[str]:
        """
        Map dependencies to their corresponding specifiers in target `ecosystem`, without version
        information (only names are returned).

        :param ecosystem: Name of the target ecosystem.
        :param categories: Which categories to map. If not provided, all categories will be mapped.
        :param group_name: Which group to map (for non-required categories). If not provided, all
            groups will be mapped.
        :param package_manager: Name of package manager that will refine the mapping syntax. If not
            provided, the first one in the mapping will be used.
        :returns: List of package names that correspond to the given dependencies.
        """
        return self._map_deps_or_command_impl(
            ecosystem=ecosystem,
            categories=categories,
            group_name=group_name,
            package_manager=package_manager,
            with_version=False,
            return_type="specs",
        )

    def map_versioned_dependencies(
        self,
        ecosystem: str,
        categories: Iterable[ExternalKeys] | None = None,
        group_name: str | None = None,
        package_manager: str | None = None,
    ) -> list[list[str]]:
        """
        Map dependencies to their corresponding specifiers in target `ecosystem`, with version
        information.

        :param ecosystem: Name of the target ecosystem.
        :param categories: Which categories to map. If not provided, all categories will be mapped.
        :param group_name: Which group to map (for non-required categories). If not provided, all
            groups will be mapped.
        :param package_manager: Name of package manager that will refine the mapping syntax. If not
            provided, the first one in the mapping will be used.
        :returns: List of package specifiers (each a list of strings) that correspond to the given
            dependencies.
        """
        return self._map_deps_or_command_impl(
            ecosystem=ecosystem,
            categories=categories,
            group_name=group_name,
            package_manager=package_manager,
            with_version=True,
            return_type="specs",
        )

    def install_commands(
        self,
        ecosystem: str,
        categories: Iterable[ExternalKeys] | None = None,
        group_name: str | None = None,
        package_manager: str | None = None,
        with_version: bool = True,
    ) -> list[Command]:
        """
        Map dependencies to their corresponding installation commands for the chosen
        `package_manager` in the target `ecosystem`.

        :param ecosystem: Name of the target ecosystem.
        :param categories: Which categories to process. If not provided, all categories will be mapped.
        :param group_name: Which group to process (for non-required categories). If not provided,
            all groups will be mapped.
        :param package_manager: Name of package manager that will refine the mapping syntax. If not
            provided, the first one in the mapping will be used.
        :param with_version: Whether to keep or drop the version constraints, if present.
        :returns: List of install commands that correspond to the given dependencies.
        """
        return self._map_deps_or_command_impl(
            ecosystem=ecosystem,
            categories=categories,
            group_name=group_name,
            package_manager=package_manager,
            with_version=with_version,
            return_type="install_commands",
        )

    def query_commands(
        self,
        ecosystem: str,
        categories: Iterable[ExternalKeys] | None = None,
        group_name: str | None = None,
        package_manager: str | None = None,
        with_version: bool = True,
    ) -> list[Command]:
        """
        Map dependencies to their corresponding query commands for the chosen `package_manager`
        in the target `ecosystem`.

        :param ecosystem: Name of the target ecosystem.
        :param categories: Which categories to process. If not provided, all categories will be mapped.
        :param group_name: Which group to process (for non-required categories). If not provided,
        all groups will be mapped.
        :param package_manager: Name of package manager that will refine the mapping syntax. If not
            provided, the first one in the mapping will be used.
        :param with_version: Whether to keep or drop the version constraints, if present.
        :returns: List of query commands that correspond to the given dependencies.
        """
        return self._map_deps_or_command_impl(
            ecosystem=ecosystem,
            categories=categories,
            group_name=group_name,
            package_manager=package_manager,
            with_version=with_version,
            return_type="query_commands",
        )
