# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs

"""
Base classes to fetch, load and validate JSON documents (registry, mappings, ecosystems).
"""

from __future__ import annotations

import json
import re
from logging import getLogger
from pathlib import Path
from typing import TYPE_CHECKING

import requests
from jsonschema import Draft202012Validator, validators

from ._exceptions import ValidationErrors

if TYPE_CHECKING:
    from typing import Any, Self

    from jsonschema import Validator

log = getLogger(__name__)

_SCHEMA_VERSION_RE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")


def parse_schema_version(value: object) -> tuple[int, int]:
    if isinstance(value, str) and (match := _SCHEMA_VERSION_RE.fullmatch(value)):
        return int(match[1]), int(match[2])
    raise ValueError(f"Schema version {value!r} is not a 'MAJOR.MINOR' string.")


def check_schema_version(value: object, supported: str, kind: str) -> None:
    """
    Check that a document's schema version can be read by this release.

    :param value: The `schema_version` found in the document.
    :param supported: The `"MAJOR.MINOR"` version this release knows.
    :param kind: The type of document, for messages.
    :raises ValueError: If `value` is not a `"MAJOR.MINOR"` string, or its major version
        differs from the supported one. A newer minor version only logs a warning.
    """
    supported_major, supported_minor = parse_schema_version(supported)
    try:
        major, minor = parse_schema_version(value)
    except ValueError:
        major = minor = None
    if major != supported_major:
        raise ValueError(
            f"{kind} schema version {value!r} is not supported. "
            f"Only '{supported_major}.x' versions are."
        )
    if minor > supported_minor:
        log.warning(
            "%s schema version '%s' is newer than '%s', the latest this release knows. "
            "Fields added since then will be ignored.",
            kind,
            value,
            supported,
        )


class _Validated:
    default_schema: Path | str | None
    _validator_cls = validators.create(
        meta_schema=Draft202012Validator.META_SCHEMA,
        validators=dict(Draft202012Validator.VALIDATORS),
    )

    def _validator_inst(self, path_or_url: str | None = None) -> Validator:
        if path_or_url is None and self.default_schema:
            if str(self.default_schema).startswith(("http://", "https://")):
                r = requests.get(self.default_schema)
                r.raise_for_status()
                schema = r.json()
            else:
                schema = json.loads(Path(self.default_schema).read_text())
        elif path_or_url.startswith(("http://", "https://")):
            r = requests.get(path_or_url)
            r.raise_for_status()
            schema = r.json()
        else:
            path = Path(path_or_url)
            if not path.is_absolute() and (data_path := getattr(self, "_path", None)):
                # TODO: Stop supporting relative paths and remove '._path' from _FromPathOrUrl
                data_path = Path(data_path).parent
                schema = json.loads((data_path / path).read_text())
            else:
                schema = json.loads(Path(path_or_url).read_text())
        return self._validator_cls(schema)

    @property
    def _document(self) -> dict[str, Any]:
        "The full document to validate."
        return self.data

    def validate(self) -> None:
        document = self._document
        schema_definition = document.get("$schema") or None
        errors = list(self._validator_inst(schema_definition).iter_errors(document))
        if errors:
            raise ValidationErrors("Validation error", errors)


class _FromPathOrUrlOrDefault:
    default_source: str

    @classmethod
    def from_default(cls) -> Self:
        default_source = cls.default_source
        if default_source.startswith(("http://", "https://")):
            return cls.from_url(default_source)
        return cls.from_path(default_source)

    @classmethod
    def _from_document(cls, document: dict[str, Any]) -> Self:
        return cls(document)

    @classmethod
    def from_path(cls, path: str | Path) -> Self:
        with open(path) as f:
            inst = cls._from_document(json.load(f))
        inst._path = path
        return inst

    @classmethod
    def from_url(cls, url: str) -> Self:
        r = requests.get(url)
        r.raise_for_status()
        return cls._from_document(r.json())
