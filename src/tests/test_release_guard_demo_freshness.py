from __future__ import annotations

import pytest

from scripts import release_guard_demo


@pytest.mark.parametrize(
    ("labelled", "all_volumes"),
    [("isolated_postgres\n", "isolated_postgres\n"), ("", "isolated_postgres\n")],
)
def test_leftover_volume_without_containers_blocks_bootstrap(monkeypatch, labelled: str, all_volumes: str) -> None:
    commands: list[list[str]] = []

    def fake_run(command: list[str], _env: dict, _report: dict, _name: str) -> str:
        commands.append(command)
        if command[:3] == ["docker", "ps", "-aq"]:
            return ""
        if "--filter" in command:
            return labelled
        return all_volumes

    monkeypatch.setattr(release_guard_demo, "run", fake_run)
    with pytest.raises(RuntimeError, match="1 volumes remain"):
        release_guard_demo.ensure_fresh_project("isolated", {}, {})
    assert [command[:3] for command in commands] == [
        ["docker", "ps", "-aq"], ["docker", "volume", "ls"], ["docker", "volume", "ls"]
    ]


def test_fresh_project_accepts_no_containers_or_volumes(monkeypatch) -> None:
    monkeypatch.setattr(release_guard_demo, "run", lambda *_args: "")
    release_guard_demo.ensure_fresh_project("isolated", {}, {})


def test_invalid_project_name_fails_before_docker(monkeypatch) -> None:
    monkeypatch.setattr(release_guard_demo, "run", lambda *_args: pytest.fail("Docker should not run"))
    with pytest.raises(ValueError, match="project name"):
        release_guard_demo.ensure_fresh_project("other/project", {}, {})
