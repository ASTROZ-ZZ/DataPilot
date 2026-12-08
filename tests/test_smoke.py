from importlib.metadata import version
from pathlib import Path
from tomllib import loads

import datapilot


def test_installed_package_version_matches_project_metadata() -> None:
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    project = loads(pyproject.read_text(encoding="utf-8"))["project"]

    assert version(datapilot.__name__) == project["version"]
