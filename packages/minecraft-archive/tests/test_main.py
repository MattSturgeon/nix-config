from __future__ import annotations

import tarfile
from pathlib import Path

import pytest

import main as mc_archive


def make_servers(root: Path) -> Path:
    servers = root / "servers"
    (servers / "running" / "world").mkdir(parents=True)
    (servers / "running" / "server.properties").write_text("level-name=world\n")
    (servers / "running" / "world" / "level.dat").write_bytes(b"level")
    (servers / "stopped" / "custom").mkdir(parents=True)
    (servers / "stopped" / "custom" / "level.dat").write_bytes(b"level")
    (servers / "custom" / "survival").mkdir(parents=True)
    (servers / "custom" / "survival" / "level.dat").write_bytes(b"level")
    (servers / "not-a-server").mkdir()
    (servers / "file").write_text("not a directory")
    return servers


class TestDiscovery:
    def test_list_servers_includes_running_and_stopped_layouts(
        self, tmp_path: Path
    ) -> None:
        servers = make_servers(tmp_path)
        assert mc_archive.list_servers(servers) == ["custom", "running", "stopped"]

    def test_get_world_name_reads_properties_and_infers_stopped_world(
        self, tmp_path: Path
    ) -> None:
        servers = tmp_path / "servers"
        running = servers / "running"
        running.mkdir(parents=True)
        (running / "server.properties").write_text("# comment\nlevel-name = survival\n")
        assert mc_archive.get_world_name(running) == "survival"

        stopped = servers / "stopped"
        (stopped / "custom").mkdir(parents=True)
        (stopped / "custom" / "level.dat").write_bytes(b"level")
        assert mc_archive.get_world_name(stopped) == "custom"

    def test_get_world_name_handles_empty_property_and_multiple_worlds(
        self, tmp_path: Path
    ) -> None:
        server = tmp_path / "server"
        (server / "first").mkdir(parents=True)
        (server / "first" / "level.dat").write_bytes(b"level")
        (server / "server.properties").write_text("level-name=\n")
        assert mc_archive.get_world_name(server) == "first"

        (server / "second").mkdir()
        (server / "second" / "level.dat").write_bytes(b"level")
        with pytest.raises(ValueError, match="multiple world directories"):
            mc_archive.get_world_name(server)

    def test_get_world_name_defaults_to_world(self, tmp_path: Path) -> None:
        assert mc_archive.get_world_name(tmp_path) == "world"


class TestCli:
    def test_help_exits_successfully(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            mc_archive.main(["--help"])
        assert exc_info.value.code == 0
        assert "usage:" in capsys.readouterr().out

    def test_list_servers_cli(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        servers = make_servers(tmp_path)
        mc_archive.main(["--servers", str(servers), "--list-servers"])
        assert capsys.readouterr().out.splitlines() == ["custom", "running", "stopped"]

    def test_archive_cli_writes_world_and_custom_world_archives(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        servers = tmp_path / "servers"
        (servers / "foo" / "world").mkdir(parents=True)
        (servers / "foo" / "world" / "level.dat").write_bytes(b"level")
        (servers / "foo" / "world" / "data.txt").write_text("foo")
        (servers / "qux" / "survival").mkdir(parents=True)
        (servers / "qux" / "survival" / "level.dat").write_bytes(b"level")
        output = tmp_path / "out"

        mc_archive.main(
            ["--servers", str(servers), "--output", str(output), "foo", "qux"]
        )

        foo_archives = list(output.glob("foo-*.tar.gz"))
        qux_archives = list(output.glob("qux-*.tar.gz"))
        assert len(foo_archives) == 1
        assert len(qux_archives) == 1
        with tarfile.open(foo_archives[0], "r:gz") as archive:
            names = archive.getnames()
        assert any(name.endswith("data.txt") for name in names)
        assert any(name.endswith("level.dat") for name in names)
        assert "Created archive:" in capsys.readouterr().out
