import os
import shutil
import subprocess
import sys

import distro
import pytest

from pyproject_external import _system, activated_conda_env, detect_ecosystem_and_package_manager
from pyproject_external._system import _catch_activation_errors
from pyproject_external._utils import find_executable


def _hide_conda_tools(monkeypatch) -> None:
    # Detection falls back to any conda-like tool on PATH (pixi in CI) before the
    # native package managers, so hide them to test the native ones
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setattr(_system, "find_executable", lambda name: name)


@pytest.mark.skipif(
    distro.id() != "ubuntu",
    reason="Only for Ubuntu",
)
def test_ubuntu(monkeypatch):
    monkeypatch.delenv("CONDA_PREFIX")
    assert detect_ecosystem_and_package_manager() == ("ubuntu", "apt")


@pytest.mark.skipif(sys.platform != "darwin", reason="Only for macOS")
def test_macos(monkeypatch):
    _hide_conda_tools(monkeypatch)
    assert detect_ecosystem_and_package_manager() == ("homebrew", "brew")


@pytest.mark.skipif(sys.platform != "win32", reason="Only for Windows")
@pytest.mark.parametrize("available", (["vcpkg"], ["scoop", "vcpkg"], ["winget", "vcpkg"]))
def test_windows(monkeypatch, available):
    _hide_conda_tools(monkeypatch)
    # Which of these exist depends on the runner image, so fake them
    monkeypatch.setattr(
        _system.shutil, "which", lambda name: f"C:\\{name}.exe" if name in available else None
    )
    assert detect_ecosystem_and_package_manager() == (available[0], available[0])


@pytest.mark.skipif(sys.platform != "win32", reason="Only for Windows")
def test_windows_none_found(monkeypatch):
    _hide_conda_tools(monkeypatch)
    monkeypatch.setattr(_system.shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match="Could not find any package managers"):
        detect_ecosystem_and_package_manager()


@pytest.mark.skipif(not shutil.which("pixi"), reason="Needs Pixi")
@pytest.mark.skipif(sys.platform == "linux", reason="Linux detects the distro's package manager")
def test_conda_fallback(monkeypatch):
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    ecosystem, package_manager = detect_ecosystem_and_package_manager()
    assert ecosystem == "conda-forge"
    assert package_manager in ("conda", "pixi", "mamba", "micromamba")


@pytest.mark.skipif(not shutil.which("pixi"), reason="Needs Pixi")
def test_pixi(monkeypatch):
    if not os.environ.get("CONDA_PREFIX"):
        monkeypatch.setenv("CONDA_PREFIX", sys.prefix)
    if not os.environ.get("PIXI_EXE"):
        monkeypatch.setenv("PIXI_EXE", shutil.which("pixi"))
    assert detect_ecosystem_and_package_manager() == ("conda-forge", "pixi")


@pytest.mark.parametrize("tool", ("conda", "mamba", "micromamba", "pixi"))
def test_activated_conda_env(tool):
    if not shutil.which(tool):
        pytest.skip()
    with activated_conda_env(tool, sys.prefix) as env:
        assert any(p.startswith(sys.prefix) for p in env["PATH"].split(os.pathsep))
        assert sorted(env) != sorted(os.environ)


def test_find_executable_in_given_path(tmp_path):
    # e.g. the PATH of an activated environment, not the one running this process
    name = "pyproject-external-fake-tool"
    exe = tmp_path / (f"{name}.exe" if sys.platform == "win32" else name)
    exe.write_text("")
    exe.chmod(0o755)
    assert find_executable(name) == name  # not in os.environ["PATH"]
    assert os.path.samefile(find_executable(name, path=str(tmp_path)), exe)


def test_activation_error_executable_not_found():
    with pytest.raises(RuntimeError, match="Executable not found"):
        with _catch_activation_errors():
            subprocess.run(["pyproject-external-does-not-exist"])
