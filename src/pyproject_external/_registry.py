# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs

"""
Python API to interact with the central registry of `pkg:` identifiers.
"""

from __future__ import annotations

from collections import UserDict
from typing import TYPE_CHECKING

from ._constants import (
    DEFAULT_REGISTRY_SCHEMA_URL,
    DEFAULT_REGISTRY_URL,
    REGISTRY_SCHEMA_VERSION,
)
from ._documents import _FromPathOrUrlOrDefault, _Validated, check_schema_version

if TYPE_CHECKING:
    from typing import Any, Self


class Registry(UserDict, _Validated, _FromPathOrUrlOrDefault):
    """
    Dict-like interface to query a central registry document.

    Keys are the `pkg:` PURL strings known to the registry, and values are their
    definitions (a dictionary with `description` and, optionally, `provides`). Instantiate
    it like any `dict` with those definitions, or load a full registry document with
    `from_default()`, `from_path()` or `from_url()`. The rest of the document is available
    through properties like `schema_version`.
    """

    default_schema: str = DEFAULT_REGISTRY_SCHEMA_URL
    default_source: str = DEFAULT_REGISTRY_URL

    #: Location of the JSON schema declared by the source document, if any. Used for validation.
    _schema: str | None = None
    #: Schema version declared by the source document.
    _schema_version: str = REGISTRY_SCHEMA_VERSION

    @classmethod
    def _from_document(cls, document: dict[str, Any]) -> Self:
        schema_version = document.get("schema_version", REGISTRY_SCHEMA_VERSION)
        check_schema_version(schema_version, REGISTRY_SCHEMA_VERSION, "Registry")
        inst = cls(document.get("definitions"))
        inst._schema = document.get("$schema")
        inst._schema_version = schema_version
        return inst

    @property
    def schema_version(self) -> str:
        'Schema version of the registry document, as a `"MAJOR.MINOR"` string.'
        return self._schema_version

    @property
    def _document(self) -> dict[str, Any]:
        document = {"schema_version": self.schema_version, "definitions": self.data}
        if self._schema:
            document["$schema"] = self._schema
        return document

    def provides(self, key: str) -> list[str]:
        """
        List the identifiers that the definition for `key` provides, if any.

        :param key: A PURL string present in the registry.
        :returns: List of PURL strings, empty if `key` provides nothing.
        :raises KeyError: If `key` is not in the registry.
        """
        provides = self[key].get("provides") or []
        if isinstance(provides, str):
            return [provides]
        return list(provides)

    def is_canonical(self, key: str) -> bool:
        """
        Whether `key` is a canonical identifier; i.e. not an alias of another
        non-virtual identifier.

        :param key: A PURL string present in the registry.
        :raises KeyError: If `key` is not in the registry.
        """
        value = self[key]
        if key.startswith("pkg:virtual/"):
            # All virtual PURL's are considered canonical
            return True
        return not value.get("alias_of")
