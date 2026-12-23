# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs

"""
Parse the entries of `[external]` tables.

Each table maps `pkg:` PURLs (without version) to a version constraint, given as:

- A string: `"pkg:generic/libffi" = ">=3"`. Use `"*"` for no constraint.
- An inline table: `"pkg:generic/libffi" = { version = ">=3", marker = "os_name == 'posix'" }`.
- A list of inline tables, for different constraints depending on the environment marker:
  `"pkg:generic/libffi" = [{ version = ">=3", marker = "..." }, { version = ">=2", ... }]`.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from logging import getLogger
from typing import TYPE_CHECKING
from urllib.parse import unquote

from packageurl import PackageURL
from packaging.markers import InvalidMarker, Marker
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from ._exceptions import (
    InvalidExternalEntryError,
    UnsupportedSpecError,
    VersionConstraintNotSupportedError,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from typing import Any, Self, TypeAlias

    ExternalTableValue: TypeAlias = str | dict[str, str] | list[dict[str, str]]
    ExternalTable: TypeAlias = dict[str, ExternalTableValue]
    RenderedTableValue: TypeAlias = str | dict[str, str] | list[str | dict[str, str]]

log = getLogger(__name__)

#: Version value meaning "no version constraint".
ANY_VERSION = "*"
# TODO: Remove once implemented upstream
#: Namespaces accepted for the `virtual` PURL type.
VIRTUAL_NAMESPACES = ("compiler", "interface")


def purl_to_string(purl: PackageURL) -> str:
    """
    Render a `PackageURL` as a string, with no %-encoding.
    """
    return unquote(purl.to_string())


def normalize_purl(value: str | PackageURL) -> PackageURL:
    """
    Parse and normalize a `pkg:` PURL used as a key in an `[external]` table.

    Versions are not allowed in the key: they go in the value.
    `pkg:virtual/*` PURLs only accept `compiler` and `interface` as namespace,
    and their names are lowercased.

    :param value: The PURL, as a string or `PackageURL` object.
    :returns: The normalized `PackageURL`.
    """
    if isinstance(value, PackageURL):
        purl = value
    else:
        if not isinstance(value, str) or not value.startswith("pkg:"):
            raise InvalidExternalEntryError(
                f"'{value}' is not valid: it must be a PURL or str starting with 'pkg:'."
            )
        try:
            purl = PackageURL.from_string(value)
        except ValueError as exc:
            raise InvalidExternalEntryError(f"'{value}' is not a valid PURL: {exc}") from exc
    if purl.version:
        raise InvalidExternalEntryError(
            f"'{purl_to_string(purl)}' must not include a version. Pass the version constraints "
            f'as the value instead (e.g. "pkg:generic/name" = ">=1.0").'
        )
    if purl.type == "virtual":
        # TODO: Remove once https://github.com/package-url/packageurl-python/pull/255 has landed
        namespace = (purl.namespace or "").lower()
        if namespace not in VIRTUAL_NAMESPACES:
            raise InvalidExternalEntryError(
                f"'{purl_to_string(purl)}': 'pkg:virtual/*' only accepts "
                f"{' or '.join(repr(ns) for ns in VIRTUAL_NAMESPACES)} as namespace."
            )
        purl = PackageURL(
            type=purl.type,
            namespace=namespace,
            name=purl.name.lower(),
            qualifiers=purl.qualifiers,
            subpath=purl.subpath,
        )
    return purl


def normalize_id(value: str) -> str:
    """
    Normalize a PURL identifier string (e.g. from the registry or mappings) so it can be
    compared with `ExternalDependency.id`. Unlike `normalize_purl()`, it does not perform
    any `[external]`-specific validation.
    """
    return purl_to_string(PackageURL.from_string(value))


def validate_version_str(name: str, version: str) -> None:
    """
    Check that `version` is a supported version constraint: either a literal `"*"`
    or a PEP 440 specifier set without `~=`, `===`, `!=` or wildcards.

    :raises UnsupportedSpecError: If the version is not PEP 440 compatible.
    :raises VersionConstraintNotSupportedError: If an unsupported operator is used.
    """
    if version[0].isdigit():
        raise UnsupportedSpecError(
            f"Version '{version}' in '{name}' MUST carry an operator; literals "
            "are not allowed"
        )
    try:
        specifier_set = SpecifierSet(version)
    except (InvalidVersion, InvalidSpecifier) as exc:
        raise UnsupportedSpecError(
            f"Version '{version}' in '{name}' is not PEP440 compatible."
        ) from exc

    not_supported = ("~=", "===", "!=")
    for specifier in specifier_set:
        if specifier.operator in not_supported:
            raise VersionConstraintNotSupportedError(
                f"Package '{name}' has invalid operator '{specifier.operator}' "
                f"in constraint '{specifier_set}'."
            )
        if "*" in specifier.version:
            raise VersionConstraintNotSupportedError(
                f"Package '{name}' has invalid operator '*' in constraint '{specifier_set}'."
            )


@dataclass(frozen=True)
class ExternalDependency:
    """
    One entry of an `[external]` table: a `pkg:` PURL, plus an optional version
    constraint and an optional environment marker.

    A table key whose value is a list of inline tables produces one `ExternalDependency`
    per list item.

    :param id: The `pkg:` PURL, without version. It is normalized on creation.
    :param version: Version constraint. Empty (or `"*"`) means no constraint.
    :param marker: Environment marker, as a string or `Marker`. Empty means no marker.
    """

    id: str
    version: str = ""
    marker: Marker | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", purl_to_string(normalize_purl(self.id)))

        version = self.version
        if not isinstance(version, str):
            raise InvalidExternalEntryError(
                f"'{self.id}': version must be a string, but found {version!r}."
            )
        version = version.strip()
        if version == ANY_VERSION:
            version = ""
        if version:
            validate_version_str(self.id, version)
        object.__setattr__(self, "version", version)  # bypass frozen

        marker = self.marker
        if isinstance(marker, str):
            marker = marker.strip()
            try:
                marker = Marker(marker) if marker else None
            except InvalidMarker as exc:
                raise InvalidExternalEntryError(
                    f"'{self.id}' has an invalid environment marker '{marker}': {exc}"
                ) from exc
        elif marker is not None and not isinstance(marker, Marker):
            raise InvalidExternalEntryError(
                f"'{self.id}': marker must be a string, but found {marker!r}."
            )
        object.__setattr__(self, "marker", marker)  # bypass frozen

    @classmethod
    def from_table_item(cls, key: str, value: ExternalTableValue) -> list[Self]:
        """
        Parse one `key = value` item of an `[external]` table.

        :param key: The `pkg:` PURL.
        :param value: A version string, an inline table with `version` and/or `marker`
            keys, or a list of such inline tables.
        :returns: A list of `ExternalDependency` objects, one per inline table if a list
            was given.
        """
        if isinstance(value, str):
            return [cls(key, value)]
        if isinstance(value, dict):
            return [cls._from_inline_table(key, value)]
        if isinstance(value, list):
            if not value:
                raise InvalidExternalEntryError(f"'{key}' must not be an empty list.")
            deps = []
            for item in value:
                if not isinstance(item, dict):
                    raise InvalidExternalEntryError(
                        f"'{key}': list items must be inline tables with 'version' "
                        f"and/or 'marker' keys, but found {item!r}."
                    )
                deps.append(cls._from_inline_table(key, item))
            return deps
        raise InvalidExternalEntryError(
            f"'{key}' must be a version string, an inline table or a list of inline tables, "
            f"but found {value!r}."
        )

    @classmethod
    def _from_inline_table(cls, key: str, value: dict[str, Any]) -> Self:
        if unknown := sorted(set(value).difference(_INLINE_TABLE_KEYS)):
            raise InvalidExternalEntryError(
                f"'{key}' has unknown keys {unknown}. Only {list(_INLINE_TABLE_KEYS)} are allowed."
            )
        return cls(key, value.get("version", ANY_VERSION), value.get("marker", ""))

    @property
    def purl(self) -> PackageURL:
        """The identifier as a `PackageURL` object."""
        return PackageURL.from_string(self.id)

    @property
    def base_id(self) -> str:
        """The identifier without qualifiers or subpath."""
        purl = self.purl
        return purl_to_string(PackageURL(type=purl.type, namespace=purl.namespace, name=purl.name))

    @property
    def is_virtual(self) -> bool:
        """Whether this is a `pkg:virtual/*` dependency."""
        return self.id.startswith("pkg:virtual/")

    def evaluate_marker(self, environment: dict[str, str] | None = None) -> bool:
        """
        Evaluate the environment marker, if any.

        :returns: `True` if there is no marker or it evaluates to true.
        """
        if self.marker is None:
            return True
        return self.marker.evaluate(environment)

    def to_table_value(self, long_form: bool = False) -> str | dict[str, str]:
        """
        Render the value of this entry for an `[external]` table.

        :param long_form: Always use the inline table form, even if there is no marker.
        :returns: A version string, or an inline table with `version` and `marker` keys.
        """
        version = self.version or ANY_VERSION
        if not long_form and self.marker is None:
            return version
        return {"version": version, "marker": str(self.marker) if self.marker else ""}

    def __str__(self) -> str:
        result = self.id
        if self.version:
            result += f" ({self.version})"
        if self.marker is not None:
            result += f"; {self.marker}"
        return result


def parse_table(table: ExternalTable | object, context: str = "") -> list[ExternalDependency]:
    """
    Parse an `[external]` table (e.g. `[external.build-requires]`) into
    `ExternalDependency` objects.

    :param table: Dictionary mapping `pkg:` PURLs to their values.
    :param context: Name of the table, used in error messages.
    :returns: List of `ExternalDependency` objects, in table order.
    """
    prefix = f"[{context}] " if context else ""
    if isinstance(table, list):
        raise InvalidExternalEntryError(
            f"{prefix}Expected a table of 'pkg:' PURLs mapped to version constraints, but found "
            "a list. Lists of PURL strings are no longer supported. Use a table instead, "
            'e.g. "pkg:generic/name" = "*".'
        )
    if not isinstance(table, dict):
        raise InvalidExternalEntryError(
            f"{prefix}Expected a table of 'pkg:' PURLs mapped to version constraints, "
            f"but found {table!r}."
        )
    deps = []
    for key, value in table.items():
        try:
            deps.extend(ExternalDependency.from_table_item(key, value))
        except InvalidExternalEntryError as exc:
            raise InvalidExternalEntryError(f"{prefix}{exc}") from exc
    return deps


def to_table(deps: Iterable[ExternalDependency]) -> dict[str, RenderedTableValue]:
    """
    The inverse of `parse_table()`: render `ExternalDependency` objects as an `[external]` table.
    Entries sharing the same `id` are rendered as a list of inline tables.
    """
    grouped: dict[str, list[ExternalDependency]] = {}
    for dep in deps:
        grouped.setdefault(dep.id, []).append(dep)
    table: dict[str, RenderedTableValue] = {}
    for id_, items in grouped.items():
        if len(items) == 1:
            table[id_] = items[0].to_table_value()
        else:
            table[id_] = [item.to_table_value(long_form=True) for item in items]
    return table


#: Keys accepted in the inline table form.
_INLINE_TABLE_KEYS = tuple(f.name for f in fields(ExternalDependency) if f.name != "id")
