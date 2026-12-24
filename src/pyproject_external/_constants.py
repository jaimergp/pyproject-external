# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs

"""
Constants used throughout the codebase. All variables need to be typed as `Final`.
"""

from enum import StrEnum
from typing import Final

APP_NAME: Final[str] = "pyproject-external"
APP_AUTHOR: Final[str] = "pyproject-external"
APP_CONFIG_FILENAME: Final[str] = "config.toml"
#: Schema version of the mapping documents this release understands.
#: external-metadata-mappings keeps each version under `schemas/vN/` and `data/vN/`.
MAPPINGS_SCHEMA_VERSION: Final[int] = 2
_MAPPINGS_BASE_URL: Final[str] = (
    "https://raw.githubusercontent.com/jaimergp/external-metadata-mappings/registry-v2/"
)
_MAPPINGS_SCHEMAS_URL: Final[str] = f"{_MAPPINGS_BASE_URL}schemas/v{MAPPINGS_SCHEMA_VERSION}/"
_MAPPINGS_DATA_URL: Final[str] = f"{_MAPPINGS_BASE_URL}data/v{MAPPINGS_SCHEMA_VERSION}/"
#: Schema version of the registry this release understands, as MAJOR.MINOR
REGISTRY_SCHEMA_VERSION: Final[str] = "2.0"
_REGISTRY_BASE_URL: Final[str] = (
    "https://raw.githubusercontent.com/jaimergp/external-metadata-registry/main/"
)
# external-metadata-registry keeps each version under `data/vMAJOR/`.
_REGISTRY_DATA_URL: Final[str] = (
    f"{_REGISTRY_BASE_URL}data/v{REGISTRY_SCHEMA_VERSION.split('.')[0]}/"
)
DEFAULT_ECOSYSTEMS_SCHEMA_URL: Final[str] = f"{_MAPPINGS_SCHEMAS_URL}known-ecosystems.schema.json"
DEFAULT_ECOSYSTEMS_URL: Final[str] = f"{_MAPPINGS_DATA_URL}known-ecosystems.json"
DEFAULT_MAPPING_SCHEMA_URL: Final[str] = f"{_MAPPINGS_SCHEMAS_URL}external-mapping.schema.json"
DEFAULT_REGISTRY_SCHEMA_URL: Final[str] = f"{_REGISTRY_DATA_URL}registry.schema.json"
DEFAULT_REGISTRY_URL: Final[str] = f"{_REGISTRY_DATA_URL}registry.json"


class PythonInstallers(StrEnum):
    PIP = "pip"
    UV = "uv"


class UnsupportedConstraintsBehaviour(StrEnum):
    ERROR = "error"
    WARN = "warn"
    IGNORE = "ignore"
