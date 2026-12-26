from __future__ import annotations

import io
import json
import subprocess
import sys
import urllib.error
import zipfile
from email.message import Message
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

import vanilla_tweaks as vt


def make_zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def make_datapack_zip() -> bytes:
    return make_zip({"pack.mcmeta": b'{"pack":{"pack_format":1}}', "data/test": b"1"})


def make_resourcepack_metadata(version: str, packs: list[str]) -> str:
    lines = ["Vanilla Tweaks Resource Pack", f"Version: {version}", "Packs:"]
    lines.extend(f"\t{pack}" for pack in packs)
    return "\n".join(lines)


def make_resourcepack_zip(
    version: str = "26.4",
    packs: list[str] | None = None,
    *,
    metadata: str | None = None,
    include_mcmeta: bool = True,
    include_metadata: bool = True,
) -> bytes:
    if packs is None:
        packs = ["CleanGlass"]
    entries = {"pack.png": b"png"}
    if include_mcmeta:
        entries["pack.mcmeta"] = b'{"pack":{"pack_format":1}}'
    if include_metadata:
        entries["Selected Packs.txt"] = (
            metadata if metadata is not None else make_resourcepack_metadata(version, packs)
        ).encode()
    return make_zip(entries)


def make_server_fixture(root: Path) -> Path:
    servers = root / "servers"
    (servers / "alpha" / "world").mkdir(parents=True)
    (servers / "alpha" / "world" / "level.dat").write_bytes(b"level")
    (servers / "beta").mkdir(parents=True)
    (servers / "beta" / "server.properties").write_text("level-name=survival\n")
    (servers / "gamma" / "custom").mkdir(parents=True)
    (servers / "gamma" / "custom" / "level.dat").write_bytes(b"level")
    (servers / "not-a-server").mkdir()
    (servers / "file").write_text("not a directory")
    return servers


class TestApi:
    def test_load_catalog_uses_expected_url_and_recurses(self) -> None:
        catalog = {
            "categories": [
                {
                    "category": "Parent",
                    "packs": [{"name": "parent pack", "version": "1.0", "display": "Parent"}],
                    "categories": [
                        {
                            "category": "Child",
                            "packs": [{"name": "child pack", "version": "2.0"}],
                        }
                    ],
                }
            ]
        }
        calls: list[str] = []

        def fake_http(url: str, form: dict[str, str] | None = None) -> bytes:
            calls.append(url)
            assert form is None
            return json.dumps(catalog).encode()

        with mock.patch.object(vt, "http_request", side_effect=fake_http):
            packs = vt.load_catalog("https://example.test", "datapacks", "26.4")

        assert calls == ["https://example.test/assets/resources/json/26.4/dpcategories.json"]
        assert set(packs) == {"parent pack", "child pack"}
        assert packs["parent pack"]["version"] == "1.0"

    def test_load_catalog_resourcepacks_uses_rp_prefix(self) -> None:
        catalog = {"categories": [{"packs": [{"name": "CleanGlass"}]}]}
        calls: list[str] = []

        def fake_http(url: str, form: dict[str, str] | None = None) -> bytes:
            calls.append(url)
            return json.dumps(catalog).encode()

        with mock.patch.object(vt, "http_request", side_effect=fake_http):
            vt.load_catalog("https://example.test", "resourcepacks", "1.21")

        assert calls == ["https://example.test/assets/resources/json/1.21/rpcategories.json"]

    @pytest.mark.parametrize(
        ("body", "expected"),
        [
            (b"not json", "Invalid JSON"),
            (b"[]", "expected an object"),
            (b'{"versionName":"x"}', "missing categories list"),
            (b'{"categories":[1]}', "category is not an object"),
            (b'{"categories":[{"packs":"bad"}]}', "category packs is not a list"),
            (b'{"categories":[{"packs":[1]}]}', "pack is not an object"),
            (b'{"categories":[{"packs":[{}]}]}', "pack is missing a name"),
        ],
    )
    def test_malformed_catalog_responses_raise_clear_errors(
        self, body: bytes, expected: str
    ) -> None:
        with (
            mock.patch.object(vt, "http_request", return_value=body),
            pytest.raises(vt.Error) as exc_info,
        ):
            vt.load_catalog("https://example.test", "datapacks", "26.4")
        assert expected in str(exc_info.value)

    def test_download_packs_posts_selection_and_resolves_relative_link(self) -> None:
        calls: list[tuple[str, dict[str, str] | None]] = []

        def fake_http(url: str, form: dict[str, str] | None = None) -> bytes:
            calls.append((url, form))
            if form is not None:
                return b'{"status":"success","link":"\\/download\\/pack.zip"}'
            return b"archive-bytes"

        catalog = {
            "armor statues": {
                "version": "2.8.25",
                "display": "Armor Statues",
                "category": "Decorative/Cosmetic",
            }
        }

        with mock.patch.object(vt, "http_request", side_effect=fake_http):
            data = vt.download_packs(
                "https://example.test", "datapacks", "26.4", catalog, ["armor statues"]
            )

        assert data == b"archive-bytes"
        assert calls[0][0] == "https://example.test/assets/server/zipdatapacks.php"
        assert calls[0][1] == {
            "packs": json.dumps({"decorative": ["armor statues"]}),
            "version": "26.4",
        }
        assert calls[1] == ("https://example.test/download/pack.zip", None)

    @pytest.mark.parametrize(
        ("body", "expected"),
        [
            (b"{}", "rejected the datapacks selection: unknown error"),
            (b'{"status":"error","message":"bad version"}', "bad version"),
            (b'{"status":"success","link":""}', "unknown error"),
            (b"[]", "unexpected zip response"),
            (b"not json", "invalid zip response"),
        ],
    )
    def test_download_packs_rejects_bad_responses(self, body: bytes, expected: str) -> None:
        catalog = {"x": {"version": None, "display": None, "category": "Decorative/Cosmetic"}}
        with (
            mock.patch.object(vt, "http_request", return_value=body),
            pytest.raises(vt.Error) as exc_info,
        ):
            vt.download_packs("https://example.test", "datapacks", "26.4", catalog, ["x"])
        assert expected in str(exc_info.value)

    def test_http_error_includes_api_message(self) -> None:
        error = urllib.error.HTTPError(
            "https://example.test/api",
            400,
            "Bad Request",
            Message(),
            io.BytesIO(b'{"status":"error","message":"Packs were invalid."}'),
        )
        with (
            mock.patch.object(vt.urllib.request, "urlopen", side_effect=error),
            pytest.raises(vt.Error) as exc_info,
        ):
            vt.http_request("https://example.test/api")
        assert (
            str(exc_info.value)
            == "HTTP 400 while fetching https://example.test/api: Packs were invalid."
        )

    def test_validate_zip_detects_invalid_and_empty_archives(self) -> None:
        with pytest.raises(vt.Error, match="not a valid zip"):
            vt.validate_zip(b"not a zip", "pack")
        with pytest.raises(vt.Error, match="empty zip"):
            vt.validate_zip(make_zip({}), "pack")


class TestDatapack:
    def test_normalize_minecraft_version_handles_ranges_and_patch_releases(
        self,
    ) -> None:
        assert vt.normalize_minecraft_version("26.4") == "26.4"
        assert vt.normalize_minecraft_version("26.4.1") == "26.4"
        assert vt.normalize_minecraft_version("1.21.11") == "1.21"
        assert vt.normalize_minecraft_version("1.21-1.21.11") == "1.21"
        assert vt.normalize_minecraft_version("1.20-1.20.6") == "1.20"

    def test_extract_datapack_zips_matches_exact_pack_name_and_range(self) -> None:
        inner = make_datapack_zip()
        outer = make_zip(
            {
                "armor statues v2.8.21 (MC 1.21-1.21.11).zip": inner,
                "afk display v1.1.18 (MC 1.21-1.21.11).zip": make_datapack_zip(),
                "notes.txt": b"ignored",
            }
        )
        result = vt.extract_datapack_zips(outer, "1.21", ["armor statues"])
        assert result["armor statues"] == (
            "armor statues v2.8.21 (MC 1.21-1.21.11).zip",
            inner,
        )

    @pytest.mark.parametrize(
        ("outer", "expected"),
        [
            (
                make_zip({"other v1.0 (MC 26.4).zip": make_datapack_zip()}),
                "found 0",
            ),
            (
                make_zip(
                    {
                        "armor statues v1 (MC 26.4).zip": make_datapack_zip(),
                        "armor statues v2 (MC 26.4).zip": make_datapack_zip(),
                    }
                ),
                "found 2",
            ),
            (
                make_zip({"armor statues v1 (MC 26.3).zip": make_datapack_zip()}),
                "targets MC 26.3, expected MC 26.4",
            ),
            (
                make_zip({"armor statues v1 (MC 26.4).zip": make_zip({"data/x": b"x"})}),
                "missing pack.mcmeta",
            ),
            (
                make_zip({"armor statues v1 (MC 26.4).zip": b"not a zip"}),
                "not a valid zip",
            ),
        ],
    )
    def test_extract_datapack_zips_rejects_missing_duplicate_or_invalid(
        self, outer: bytes, expected: str
    ) -> None:
        with pytest.raises(vt.Error, match=expected):
            vt.extract_datapack_zips(outer, "26.4", ["armor statues"])


class TestResourcepack:
    def test_parse_resourcepack_metadata_does_not_consume_trailing_sections(
        self,
    ) -> None:
        metadata = (
            "Vanilla Tweaks Resource Pack\n"
            "Version: 26.4\n"
            "Packs:\n"
            "\tBorderlessGlass\n"
            "\tCleanGlass\n"
            "\n"
            "Credits:\n"
            "\tSomeone\n"
        )
        assert vt.parse_resourcepack_metadata(metadata) == (
            "26.4",
            ("BorderlessGlass", "CleanGlass"),
        )

    def test_read_resourcepack_ref_uses_metadata(self, tmp_path: Path) -> None:
        valid = tmp_path / "VanillaTweaks_r1_MC26.4.x.zip"
        valid.write_bytes(make_resourcepack_zip("26.4", ["CleanGlass"]))
        ref = vt.read_resourcepack_ref(valid)
        assert ref is not None
        assert ref.minecraft == "26.4"
        assert ref.packs == ("CleanGlass",)

        no_metadata = tmp_path / "unmanaged.zip"
        no_metadata.write_bytes(make_zip({"pack.mcmeta": b"{}"}))
        assert vt.read_resourcepack_ref(no_metadata) is None

    def test_validate_resourcepack_archive_checks_structure_and_selection(self) -> None:
        valid = make_resourcepack_zip("26.4", ["CleanGlass", "BorderlessGlass"])
        vt.validate_resourcepack_archive(valid, "rp", "26.4", ["BorderlessGlass", "CleanGlass"])

        cases = [
            (make_resourcepack_zip(include_mcmeta=False), "missing pack.mcmeta"),
            (
                make_resourcepack_zip(include_metadata=False),
                "missing Selected Packs.txt",
            ),
            (make_resourcepack_zip("26.3"), "targets MC 26.3, expected MC 26.4"),
            (
                make_resourcepack_zip("26.4", ["OtherPack"]),
                "missing CleanGlass; unexpected OtherPack",
            ),
            (b"not a zip", "not a valid zip"),
        ]
        for data, expected in cases:
            with pytest.raises(vt.Error, match=expected):
                vt.validate_resourcepack_archive(data, "rp", "26.4", ["CleanGlass"])


class TestInstall:
    def test_install_datapacks_keeps_old_version_when_write_fails(self, tmp_path: Path) -> None:
        old = tmp_path / "armor statues v1.0 (MC 26.4).zip"
        old.write_bytes(b"old")
        unmanaged = tmp_path / "custom.zip"
        unmanaged.write_bytes(b"custom")
        new_name = "armor statues v2.0 (MC 26.4).zip"

        with (
            mock.patch.object(vt, "atomic_write", side_effect=OSError("disk full")),
            pytest.raises(OSError),
        ):
            vt.install_datapacks(
                tmp_path,
                {"armor statues": (new_name, b"new")},
                dry_run=False,
            )

        assert old.read_bytes() == b"old"
        assert not (tmp_path / new_name).exists()
        assert unmanaged.read_bytes() == b"custom"

    def test_install_datapacks_replaces_and_preserves_unmanaged(self, tmp_path: Path) -> None:
        old = tmp_path / "armor statues v1.0 (MC 26.4).zip"
        old.write_bytes(b"old")
        unmanaged = tmp_path / "custom.zip"
        unmanaged.write_bytes(b"custom")
        new_name = "armor statues v2.0 (MC 26.4).zip"

        vt.install_datapacks(
            tmp_path,
            {"armor statues": (new_name, b"new")},
            dry_run=False,
        )

        assert not old.exists()
        assert (tmp_path / new_name).read_bytes() == b"new"
        assert unmanaged.read_bytes() == b"custom"

    def test_install_datapacks_dry_run_makes_no_changes(self, tmp_path: Path) -> None:
        old = tmp_path / "armor statues v1.0 (MC 26.4).zip"
        old.write_bytes(b"old")
        new_name = "armor statues v2.0 (MC 26.4).zip"

        with mock.patch.object(vt, "atomic_write") as atomic_write:
            vt.install_datapacks(
                tmp_path,
                {"armor statues": (new_name, b"new")},
                dry_run=True,
            )

        atomic_write.assert_not_called()
        assert old.exists()
        assert not (tmp_path / new_name).exists()

    @pytest.mark.parametrize(
        "name",
        ["../escape.zip", "/tmp/escape.zip", "sub/escape.zip", "..", "", "a\\b.zip"],
    )
    def test_resourcepack_filename_validation_rejects_traversal(self, name: str) -> None:
        ref = vt.ResourcepackRef(minecraft="26.4", packs=("CleanGlass",), path=Path("old.zip"))
        with pytest.raises(vt.Error, match="Invalid resourcepack filename"):
            vt.choose_resourcepack_filename(ref, "26.4", name)

    def test_resourcepack_filename_substitutes_minecraft(self) -> None:
        ref = vt.ResourcepackRef(minecraft="26.4", packs=("CleanGlass",), path=Path("old.zip"))
        assert (
            vt.choose_resourcepack_filename(ref, "26.4", "pack-{minecraft}.zip") == "pack-26.4.zip"
        )

    def test_remove_obsolete_resourcepacks_preserves_unmanaged_files(self, tmp_path: Path) -> None:
        old = tmp_path / "VanillaTweaks_r1_MC26.4.x.zip"
        old.write_bytes(make_resourcepack_zip("26.4", ["CleanGlass"]))
        unmanaged = tmp_path / "custom.zip"
        unmanaged.write_bytes(b"custom")
        target = tmp_path / "VanillaTweaks_r2_MC26.4.x.zip"
        target.write_bytes(make_resourcepack_zip("26.4", ["CleanGlass"]))

        vt.remove_obsolete_resourcepacks(tmp_path, target, dry_run=False)

        assert not old.exists()
        assert target.exists()
        assert unmanaged.read_bytes() == b"custom"


class TestDiscovery:
    def test_list_servers_includes_stopped_layouts(self, tmp_path: Path) -> None:
        servers = make_server_fixture(tmp_path)
        assert vt.list_servers(servers) == ["alpha", "beta", "gamma"]

    def test_read_level_name_uses_properties_or_inferred_world(self, tmp_path: Path) -> None:
        servers = make_server_fixture(tmp_path)
        assert vt.read_level_name(servers / "beta") == "survival"
        assert vt.read_level_name(servers / "alpha") == "world"
        assert vt.read_level_name(servers / "gamma") == "custom"

    def test_read_level_name_handles_empty_property_and_ambiguous_worlds(
        self, tmp_path: Path
    ) -> None:
        server = tmp_path / "server"
        (server / "realworld").mkdir(parents=True)
        (server / "realworld" / "level.dat").write_bytes(b"level")
        (server / "server.properties").write_text("level-name = \n")
        assert vt.read_level_name(server) == "realworld"

        (server / "other").mkdir()
        (server / "other" / "level.dat").write_bytes(b"level")
        with pytest.raises(vt.Error, match="multiple worlds found"):
            vt.read_level_name(server)

    def test_read_level_name_falls_back_to_world_when_none_detected(self, tmp_path: Path) -> None:
        assert vt.read_level_name(tmp_path) == "world"

    def test_discover_server_packs_allows_resourcepack_only_server(self, tmp_path: Path) -> None:
        server = tmp_path / "servers" / "alpha"
        resourcepacks = server / "resourcepacks"
        resourcepacks.mkdir(parents=True)
        (server / "world").mkdir()
        (server / "world" / "level.dat").write_bytes(b"level")
        (resourcepacks / "VanillaTweaks_r1_MC26.4.x.zip").write_bytes(
            make_resourcepack_zip("26.4", ["CleanGlass"])
        )
        args = vt.build_parser().parse_args(["--servers-dir", str(tmp_path / "servers"), "list"])
        datapacks_dir, _, datapacks, resourcepack = vt.discover_server_packs(args)
        assert datapacks_dir == tmp_path / "servers" / "alpha" / "world" / "datapacks"
        assert datapacks == []
        assert resourcepack is not None

    def test_discover_server_packs_reports_ambiguous_resourcepacks(self, tmp_path: Path) -> None:
        datapacks = tmp_path / "datapacks"
        resourcepacks = tmp_path / "resourcepacks"
        datapacks.mkdir()
        resourcepacks.mkdir()
        for name in ["one.zip", "two.zip"]:
            (resourcepacks / name).write_bytes(make_resourcepack_zip("26.4", ["CleanGlass"]))
        args = vt.build_parser().parse_args(
            [
                "list",
                "--datapacks-dir",
                str(datapacks),
                "--resourcepacks-dir",
                str(resourcepacks),
            ]
        )
        with pytest.raises(vt.Error, match="multiple Vanilla Tweaks resourcepacks"):
            vt.discover_server_packs(args)

    def test_resolve_server_auto_selects_or_requires_name(self, tmp_path: Path) -> None:
        servers = make_server_fixture(tmp_path)
        single = tmp_path / "single"
        (single / "one").mkdir(parents=True)
        (single / "one" / "server.properties").write_text("")

        parser = vt.build_parser()
        args = parser.parse_args(["--servers-dir", str(single), "list"])
        assert vt.resolve_server_dir(args) == single / "one"

        args = parser.parse_args(["--servers-dir", str(servers), "list"])
        with pytest.raises(vt.Error, match="Multiple Minecraft servers"):
            vt.resolve_server_dir(args)

        args = parser.parse_args(["--servers-dir", str(servers), "list", "beta"])
        assert vt.resolve_server_dir(args) == servers / "beta"

        args = parser.parse_args(["--servers-dir", str(servers), "list", "missing"])
        with pytest.raises(vt.Error, match="Unknown server 'missing'"):
            vt.resolve_server_dir(args)

    def test_servers_completer_filters_by_prefix(self, tmp_path: Path) -> None:
        servers = make_server_fixture(tmp_path)
        args = vt.build_parser().parse_args(["--servers-dir", str(servers), "list"])
        assert vt.servers_completer("a", args) == ["alpha"]
        assert vt.servers_completer("", args) == ["alpha", "beta", "gamma"]

    def test_directory_overrides_and_unmanaged_listing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        datapacks = tmp_path / "datapacks"
        resourcepacks = tmp_path / "resourcepacks"
        datapacks.mkdir()
        resourcepacks.mkdir()
        (datapacks / "armor statues v2.8.21 (MC 1.21-1.21.11).zip").write_bytes(b"dp")
        (datapacks / "unmanaged.zip").write_bytes(b"x")
        (resourcepacks / "VanillaTweaks_r1_MC1.21.x.zip").write_bytes(
            make_resourcepack_zip("1.21", ["CleanGlass"])
        )

        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "does-not-exist"),
                "list",
                "--datapacks-dir",
                str(datapacks),
                "--resourcepacks-dir",
                str(resourcepacks),
            ]
        )
        assert vt.cmd_list(args) == 0
        captured = capsys.readouterr()
        assert "armor statues v2.8.21 (MC 1.21)" in captured.out
        assert "CleanGlass" in captured.out
        assert "ignoring unmanaged datapack entry: unmanaged.zip" in captured.err


def make_command_fixture(root: Path) -> Path:
    server = root / "servers" / "alpha"
    datapacks = server / "world" / "datapacks"
    resourcepacks = server / "resourcepacks"
    datapacks.mkdir(parents=True)
    resourcepacks.mkdir()
    (server / "world" / "level.dat").write_bytes(b"level")
    (datapacks / "armor statues v2.8.20 (MC 26.3).zip").write_bytes(b"old dp")
    (resourcepacks / "VanillaTweaks_r1_MC26.3.x.zip").write_bytes(
        make_resourcepack_zip("26.3", ["CleanGlass"])
    )
    return server


def fake_catalog(base_url: str, kind: str, version: str) -> dict[str, dict[str, Any]]:
    assert base_url == vt.BASE_URL
    assert version == "26.4"
    if kind == "datapacks":
        return {
            "armor statues": {
                "version": "2.8.25",
                "display": "Armor Statues",
                "category": "Decorative/Cosmetic",
            }
        }
    return {
        "CleanGlass": {
            "version": None,
            "display": "Clean Glass",
            "category": "Aesthetic",
        }
    }


def fake_archives() -> dict[str, bytes]:
    return {
        "datapacks": make_zip(
            {
                "armor statues v2.8.25 (MC 26.4).zip": make_datapack_zip(),
            }
        ),
        "resourcepacks": make_resourcepack_zip("26.4", ["CleanGlass"]),
    }


class TestCommand:
    def test_dry_run_does_not_download_or_modify_files(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        server = make_command_fixture(tmp_path)
        output = tmp_path / "output"
        before = {str(path): path.read_bytes() for path in server.rglob("*") if path.is_file()}
        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "servers"),
                "--output-dir",
                str(output),
                "upgrade",
                "26.4",
                "--dry-run",
            ]
        )
        with (
            mock.patch.object(vt, "load_catalog", side_effect=fake_catalog) as load_catalog,
            mock.patch.object(
                vt,
                "download_packs",
                side_effect=AssertionError("must not download pack archives"),
            ),
        ):
            assert vt.cmd_update_or_upgrade(args) == 0

        captured = capsys.readouterr()
        assert load_catalog.call_count == 2
        assert "armor statues: 2.8.20 -> 2.8.25" in captured.out
        assert "CleanGlass" in captured.out
        assert "Dry run: no pack archives downloaded or files changed." in captured.out
        after = {str(path): path.read_bytes() for path in server.rglob("*") if path.is_file()}
        assert before == after
        assert not output.exists()

    def test_output_dir_leaves_source_untouched(self, tmp_path: Path) -> None:
        server = make_command_fixture(tmp_path)
        output = tmp_path / "output"
        before = {str(path): path.read_bytes() for path in server.rglob("*") if path.is_file()}
        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "servers"),
                "--output-dir",
                str(output),
                "upgrade",
                "26.4",
            ]
        )
        archives = fake_archives()
        with (
            mock.patch.object(vt, "load_catalog", side_effect=fake_catalog),
            mock.patch.object(
                vt, "download_packs", side_effect=lambda _b, k, _v, _c, _p: archives[k]
            ),
        ):
            assert vt.cmd_update_or_upgrade(args) == 0

        after = {str(path): path.read_bytes() for path in server.rglob("*") if path.is_file()}
        assert before == after
        assert (
            output / "datapacks" / "armor statues v2.8.25 (MC 26.4).zip"
        ).read_bytes() == make_datapack_zip()
        assert (
            output / "resourcepacks" / "VanillaTweaks_r1_MC26.4.x.zip"
        ).read_bytes() == archives["resourcepacks"]

    def test_failed_second_download_leaves_server_untouched(self, tmp_path: Path) -> None:
        server = make_command_fixture(tmp_path)
        output = tmp_path / "output"
        before = {str(path): path.read_bytes() for path in server.rglob("*") if path.is_file()}
        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "servers"),
                "--output-dir",
                str(output),
                "upgrade",
                "26.4",
            ]
        )
        archives = fake_archives()

        def fake_download(
            _base: str,
            kind: str,
            _version: str,
            _catalog: dict[str, dict[str, Any]],
            _packs: list[str],
        ) -> bytes:
            if kind == "resourcepacks":
                raise vt.Error("download failed")
            return archives[kind]

        with (
            mock.patch.object(vt, "load_catalog", side_effect=fake_catalog),
            mock.patch.object(vt, "download_packs", side_effect=fake_download),
            pytest.raises(vt.Error, match="download failed"),
        ):
            vt.cmd_update_or_upgrade(args)

        after = {str(path): path.read_bytes() for path in server.rglob("*") if path.is_file()}
        assert before == after
        assert not output.exists()

    def test_invalid_resourcepack_archive_prevents_partial_update(self, tmp_path: Path) -> None:
        make_command_fixture(tmp_path)
        before = {str(path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "servers"),
                "upgrade",
                "26.4",
            ]
        )
        archives = fake_archives()
        archives["resourcepacks"] = make_zip({"pack.mcmeta": b"{}"})
        with (
            mock.patch.object(vt, "load_catalog", side_effect=fake_catalog),
            mock.patch.object(
                vt, "download_packs", side_effect=lambda _b, k, _v, _c, _p: archives[k]
            ),
            pytest.raises(vt.Error, match="missing Selected Packs.txt"),
        ):
            vt.cmd_update_or_upgrade(args)

        after = {str(path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
        assert before == after

    def test_inplace_update_installs_before_removing_old_versions(self, tmp_path: Path) -> None:
        server = make_command_fixture(tmp_path)
        dp_dir = server / "world" / "datapacks"
        rp_dir = server / "resourcepacks"
        unmanaged_dp = dp_dir / "manual.zip"
        unmanaged_dp.write_bytes(b"keep")
        unmanaged_rp = rp_dir / "manual.zip"
        unmanaged_rp.write_bytes(b"keep")

        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "servers"),
                "upgrade",
                "26.4",
            ]
        )
        archives = fake_archives()
        with (
            mock.patch.object(vt, "load_catalog", side_effect=fake_catalog),
            mock.patch.object(
                vt, "download_packs", side_effect=lambda _b, k, _v, _c, _p: archives[k]
            ),
        ):
            assert vt.cmd_update_or_upgrade(args) == 0

        assert not (dp_dir / "armor statues v2.8.20 (MC 26.3).zip").exists()
        assert (dp_dir / "armor statues v2.8.25 (MC 26.4).zip").is_file()
        assert not (rp_dir / "VanillaTweaks_r1_MC26.3.x.zip").exists()
        assert (rp_dir / "VanillaTweaks_r1_MC26.4.x.zip").is_file()
        assert unmanaged_dp.read_bytes() == b"keep"
        assert unmanaged_rp.read_bytes() == b"keep"

    def test_download_uses_correct_catalogue_per_kind(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        make_command_fixture(tmp_path)
        output = tmp_path / "output"
        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "servers"),
                "--output-dir",
                str(output),
                "upgrade",
                "26.4",
            ]
        )
        archives = fake_archives()
        seen: dict[str, str] = {}

        def fake_download(
            _base: str,
            kind: str,
            _version: str,
            catalog: dict[str, dict[str, Any]],
            _packs: list[str],
        ) -> bytes:
            # Each kind must receive its own catalogue, not the last one loaded.
            seen[kind] = next(iter(catalog))
            return archives[kind]

        with (
            mock.patch.object(vt, "load_catalog", side_effect=fake_catalog),
            mock.patch.object(vt, "download_packs", side_effect=fake_download),
        ):
            assert vt.cmd_update_or_upgrade(args) == 0

        assert seen == {"datapacks": "armor statues", "resourcepacks": "CleanGlass"}

    @pytest.mark.parametrize(
        ("category", "expected_key"),
        [
            ("Decorative/Cosmetic", "decorative"),
            ("Gameplay Changes", "gameplay changes"),
            ("GUI", "gui"),
            ("Aesthetic", "aesthetic"),
        ],
    )
    def test_download_normalizes_category_to_top_level(
        self, category: str, expected_key: str
    ) -> None:
        calls: list[tuple[str, dict[str, str] | None]] = []

        def fake_http(url: str, form: dict[str, str] | None = None) -> bytes:
            calls.append((url, form))
            return b'{"status":"success","link":"\\/download\\/pack.zip"}'

        catalog = {
            "some pack": {
                "version": "1.0",
                "display": "Some Pack",
                "category": category,
            }
        }

        with mock.patch.object(vt, "http_request", side_effect=fake_http):
            vt.download_packs("https://example.test", "datapacks", "26.4", catalog, ["some pack"])

        assert calls[0][1] == {
            "packs": json.dumps({expected_key: ["some pack"]}),
            "version": "26.4",
        }

    def test_download_preserves_root_category_for_nested_packs(self) -> None:
        calls: list[tuple[str, dict[str, str] | None]] = []

        def fake_http(url: str, form: dict[str, str] | None = None) -> bytes:
            calls.append((url, form))
            return b'{"status":"success","link":"\\/download\\/pack.zip"}'

        # Simulates a catalog where "crosshairs" is nested under
        # "GUI > Inventories & Containers": load_catalog flattens it but
        # preserves the top-level category id.
        catalog = {
            "crosshairs": {
                "version": "1.0",
                "display": "Crosshairs",
                "category": "GUI",
            }
        }

        with mock.patch.object(vt, "http_request", side_effect=fake_http):
            vt.download_packs("https://example.test", "datapacks", "26.4", catalog, ["crosshairs"])

        assert calls[0][1] == {
            "packs": json.dumps({"gui": ["crosshairs"]}),
            "version": "26.4",
        }

    def test_traversal_filename_rejected_before_network(self, tmp_path: Path) -> None:
        make_command_fixture(tmp_path)
        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "servers"),
                "upgrade",
                "26.4",
                "--resourcepack-filename",
                "../escape.zip",
                "--dry-run",
            ]
        )
        with (
            mock.patch.object(
                vt, "http_request", side_effect=AssertionError("must not contact API")
            ),
            pytest.raises(vt.Error, match="Invalid resourcepack filename"),
        ):
            vt.cmd_update_or_upgrade(args)

    def test_traversal_filename_rejected_without_resourcepack(self, tmp_path: Path) -> None:
        server = make_command_fixture(tmp_path)
        resourcepack_file = server / "resourcepacks" / "VanillaTweaks_r1_MC26.3.x.zip"
        resourcepack_file.unlink()
        (server / "resourcepacks").rmdir()
        args = vt.build_parser().parse_args(
            [
                "--servers-dir",
                str(tmp_path / "servers"),
                "upgrade",
                "26.4",
                "--resourcepack-filename",
                "../escape.zip",
                "--dry-run",
            ]
        )
        with (
            mock.patch.object(vt, "http_request", side_effect=AssertionError("must not call API")),
            pytest.raises(vt.Error, match="Invalid resourcepack filename"),
        ):
            vt.cmd_update_or_upgrade(args)

    def test_only_datapacks_and_only_resourcepacks(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        server = make_command_fixture(tmp_path)
        rp = server / "resourcepacks" / "VanillaTweaks_r1_MC26.3.x.zip"
        rp.unlink()
        (server / "resourcepacks").rmdir()

        args = vt.build_parser().parse_args(["--servers-dir", str(tmp_path / "servers"), "list"])
        assert vt.cmd_list(args) == 0
        captured = capsys.readouterr()
        assert "armor statues" in captured.out
        assert "Resourcepacks in" not in captured.out

        (server / "world" / "datapacks" / "armor statues v2.8.20 (MC 26.3).zip").unlink()
        (server / "world" / "datapacks").rmdir()
        rp_dir = server / "resourcepacks"
        rp_dir.mkdir()
        (rp_dir / "VanillaTweaks_r1_MC26.3.x.zip").write_bytes(
            make_resourcepack_zip("26.3", ["CleanGlass"])
        )
        assert vt.cmd_list(args) == 0
        captured = capsys.readouterr()
        assert "CleanGlass" in captured.out
        assert "Datapacks in" not in captured.out


class TestCli:
    def test_help_lists_commands(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            vt.main(["--help"])
        assert exc_info.value.code == 0
        output = capsys.readouterr().out
        assert "usage: vanilla-tweaks" in output
        for command in ("list-servers", "list", "update", "upgrade"):
            assert command in output

    @pytest.mark.parametrize("command", ["list-servers", "list", "update", "upgrade"])
    def test_subcommand_help(self, command: str, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            vt.main([command, "--help"])
        assert exc_info.value.code == 0
        assert f"usage: vanilla-tweaks {command}" in capsys.readouterr().out

    def test_version(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            vt.main(["--version"])
        assert exc_info.value.code == 0
        assert capsys.readouterr().out.strip() == f"vanilla-tweaks {vt.__version__}"

    def test_list_servers_cli(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        servers = make_server_fixture(tmp_path)
        assert vt.main(["--servers-dir", str(servers), "list-servers"]) == 0
        assert capsys.readouterr().out.splitlines() == ["alpha", "beta", "gamma"]

    def test_main_reports_traversal_error_without_network(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        make_command_fixture(tmp_path)
        with mock.patch.object(
            vt, "http_request", side_effect=AssertionError("must not contact API")
        ):
            exit_code = vt.main(
                [
                    "--servers-dir",
                    str(tmp_path / "servers"),
                    "upgrade",
                    "26.4",
                    "--resourcepack-filename",
                    "../escape.zip",
                    "--dry-run",
                ]
            )
        assert exit_code == 1
        assert "error: Invalid resourcepack filename" in capsys.readouterr().err

    def test_module_entrypoint_reports_version(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "vanilla_tweaks", "--version"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0
        assert result.stdout.strip() == f"vanilla-tweaks {vt.__version__}"
