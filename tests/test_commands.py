# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2025 Quansight Labs
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest

from pyproject_external._cli.build import app as build
from pyproject_external._cli.install import app as install
from pyproject_external._cli.prepare import prepare
from pyproject_external._cli.query import app as query
from pyproject_external._cli.show import _OutputChoices, show
from pyproject_external._constants import UnsupportedConstraintsBehaviour
from pyproject_external._exceptions import UnsupportedSpecError
from pyproject_external._external import External


@pytest.mark.skipif(not shutil.which("micromamba"), reason="micromamba not available")
def test_run_command_show(tmp_path, conda_python_env):
    # conda_python_env sets CONDA_PREFIX, so the command installs there, and not
    # in the environment running the tests
    (tmp_path / "pyproject.toml").write_text(
        '[external.host-requires]\n"pkg:generic/llvm" = "<20"'
    )
    subprocess.run(
        f'set -x; eval "$({sys.executable} -m pyproject_external show --output=command '
        f'{tmp_path} --package-manager=micromamba)"',
        shell=True,
        check=True,
    )


def _prepare_cryptography(tmpdir, version="") -> Path:
    (tmpdir / "cryptography.toml").write_text(
        dedent(
            """
            [external.build-requires]
            "pkg:virtual/compiler/c" = "*"
            "pkg:virtual/compiler/rust" = "*"
            "pkg:generic/pkg-config" = "*"

            [external.host-requires]
            "pkg:generic/openssl" = ">=3"
            "pkg:generic/libffi" = "==3.4.6"
            """
        ).lstrip()
    )
    prepare(
        "cryptography",
        version=version,
        external_metadata_dir=tmpdir,
        out_dir=tmpdir,
    )
    return next(tmpdir.glob("*.tar.gz"))


@pytest.fixture(scope="session")
def prepared_cryptography(tmp_path_factory) -> Path:
    tmp = tmp_path_factory.mktemp("pyproject-external-prepare")
    return _prepare_cryptography(tmp, "45.0.7")


def test_prepare(tmp_path) -> Path:
    assert _prepare_cryptography(tmp_path, "")


def test_show(prepared_cryptography):
    for output in _OutputChoices:
        show(prepared_cryptography, output=output, package_manager="micromamba")


def test_show_unsupported_constraints_error(prepared_cryptography):
    with pytest.raises(UnsupportedSpecError):
        show(
            prepared_cryptography,
            output=_OutputChoices.MAPPED_LIST,
            package_manager="pacman",
            unsupported_constraints_behaviour=UnsupportedConstraintsBehaviour.ERROR,
        )


def test_show_unsupported_constraints_warning(prepared_cryptography, caplog):
    caplog.set_level(logging.WARNING)
    show(
        prepared_cryptography,
        output=_OutputChoices.MAPPED_LIST,
        package_manager="pacman",
        unsupported_constraints_behaviour=UnsupportedConstraintsBehaviour.WARN,
    )
    assert "UnsupportedSpecError" in caplog.text


def test_show_unsupported_constraints_ignore(prepared_cryptography):
    show(
        prepared_cryptography,
        output=_OutputChoices.MAPPED_LIST,
        package_manager="pacman",
        unsupported_constraints_behaviour=UnsupportedConstraintsBehaviour.IGNORE,
    )


@pytest.fixture
def conda_python_env(tmp_path, monkeypatch):
    subprocess.run(
        [
            "micromamba",
            "create",
            "--yes",
            "--prefix",
            str(tmp_path / "env"),
            "--override-channels",
            "--channel=conda-forge",
            "python",
            "pip",
            "python-build",
            # Same as cryptography.toml asks for. Otherwise we get the latest Python,
            # which may need a newer libffi, and the Python pin makes that unsolvable.
            "libffi=3.4.6",
        ],
        check=True,
    )
    monkeypatch.setenv("CONDA_PREFIX", str(tmp_path / "env"))
    yield tmp_path / "env"


@pytest.mark.skipif(not shutil.which("micromamba"), reason="micromamba not available")
@pytest.mark.skipif(
    sys.platform.startswith("win"), reason="SSL errors on Windows, needs debugging"
)
def test_install(prepared_cryptography, conda_python_env, monkeypatch):
    python = (
        conda_python_env / "python.exe"
        if sys.platform.startswith("win")
        else conda_python_env / "bin" / "python"
    )
    monkeypatch.setenv("CI", "1")
    if sys.platform.startswith("win"):
        monkeypatch.setenv("OPENSSL_DIR", str(conda_python_env))
    with pytest.raises(SystemExit, check=lambda exc: exc.code == 0):
        install(
            [
                str(prepared_cryptography),
                "--ecosystem",
                "conda-forge",
                "--package-manager",
                "micromamba",
                "--python",
                str(python),
            ]
        )
    # Now it should find all packages
    with pytest.raises(SystemExit, check=lambda exc: exc.code == 0):
        # Note this will always pass because micromamba doesn't return 1 on not found packages (yet)
        query([str(prepared_cryptography), "--package-manager", "micromamba"])


def test_install_forwards_unknown_args(tmp_path, monkeypatch):
    (tmp_path / "pyproject.toml").write_text("[external]\n")
    extra_args = [
        "--config-settings=setup-args=-Dblas=flexiblas",
        "--config-settings=setup-args=-Dlapack=flexiblas",
        "-v",
    ]
    commands = []
    monkeypatch.setenv("CI", "1")
    # Do not install anything, only record what would have been run
    monkeypatch.setattr(External, "install_commands", lambda *args, **kwargs: [])
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kwargs: commands.append(cmd))
    with pytest.raises(SystemExit, check=lambda exc: exc.code == 0):
        install(
            [
                str(tmp_path),
                "--ecosystem=fedora",
                "--package-manager=dnf",
                f"--python={sys.executable}",
                *extra_args,
            ]
        )
    assert len(commands) == 1
    # First item is the Python executable
    assert commands[0][1:] == ["-m", "pip", "install", *extra_args, tmp_path]


@pytest.mark.skipif(not shutil.which("micromamba"), reason="micromamba not available")
@pytest.mark.skipif(
    sys.platform.startswith("win"), reason="SSL errors on Windows, needs debugging"
)
def test_build(prepared_cryptography, conda_python_env, tmp_path, monkeypatch):
    python = (
        conda_python_env / "python.exe"
        if sys.platform.startswith("win")
        else conda_python_env / "bin" / "python"
    )
    monkeypatch.setenv("CI", "1")
    if sys.platform.startswith("win"):
        monkeypatch.setenv("OPENSSL_DIR", str(conda_python_env))
    with pytest.raises(SystemExit, check=lambda exc: exc.code == 0):
        build(
            [
                str(prepared_cryptography),
                "--ecosystem",
                "conda-forge",
                "--package-manager",
                "micromamba",
                "--python",
                str(python),
                "--outdir",
                str(tmp_path),
            ]
        )
