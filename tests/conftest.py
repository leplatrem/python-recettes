from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def no_ci_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in ("GITHUB_ACTIONS", "GITLAB_CI"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.fixture
def write_recipe_files(tmp_path: Path) -> Callable[[dict[str, str | bytes]], Path]:
    source = tmp_path / "recipes"
    source.mkdir()

    def write(files: dict[str, str | bytes]) -> Path:
        for name, content in files.items():
            path = source / name
            if isinstance(content, bytes):
                path.write_bytes(content)
            else:
                path.write_text(content, encoding="utf-8")
        return source

    return write
