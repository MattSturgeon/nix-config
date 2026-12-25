# PYTHON_ARGCOMPLETE_OK
"""Update Vanilla Tweaks data packs and resource packs installed in a server."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import io
import json
import os
import re
import sys
import tempfile
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, cast

import argcomplete


def project_metadata() -> tuple[str, str]:
    """Read the project name and version from installed or source metadata."""
    module_name = __name__.split(".")[0]
    for distribution_name in importlib.metadata.packages_distributions().get(module_name, ()):
        metadata = importlib.metadata.metadata(distribution_name)
        if metadata["Name"] and metadata["Version"]:
            return metadata["Name"], metadata["Version"]

    pyproject = tomllib.loads(
        Path(__file__).resolve().parent.joinpath("pyproject.toml").read_text()
    )
    project = pyproject["project"]
    return project["name"], project["version"]


PROJECT_NAME, __version__ = project_metadata()

BASE_URL = "https://vanillatweaks.net"
USER_AGENT = f"{PROJECT_NAME}/{__version__} (CLI Vanilla Tweaks pack installer)"

KINDS = {
    "datapacks": {
        "metadata_prefix": "dp",
        "zip_endpoint": "/assets/server/zipdatapacks.php",
    },
    "resourcepacks": {
        "metadata_prefix": "rp",
        "zip_endpoint": "/assets/server/zipresourcepacks.php",
    },
}

DEFAULT_SERVERS_DIR = Path("/srv/minecraft")
DATAPACK_FILENAME_RE = re.compile(
    r"^(?P<name>.+) v(?P<version>\S+) \(MC (?P<minecraft>[^)]+)\)\.zip$"
)


@dataclass(frozen=True)
class DatapackRef:
    name: str
    version: str
    minecraft: str
    path: Path


@dataclass(frozen=True)
class ResourcepackRef:
    minecraft: str
    packs: tuple[str, ...]
    path: Path


class Error(Exception):
    pass


def warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def normalize_minecraft_version(version: str) -> str:
    """Map a Minecraft release version to the major.minor version used by VT."""
    parts = version.split(".")
    return ".".join(parts[:2]) if len(parts) >= 3 else version


def find_world_directories(server_dir: Path) -> list[Path]:
    """Return immediate subdirectories that look like Minecraft worlds."""
    try:
        children = list(server_dir.iterdir())
    except OSError:
        return []
    return sorted(path for path in children if path.is_dir() and (path / "level.dat").is_file())


def list_servers(servers_dir: Path) -> list[str]:
    """Return a sorted list of server directories."""
    if not servers_dir.is_dir():
        return []
    servers = []
    for path in servers_dir.iterdir():
        if not path.is_dir():
            continue
        if (path / "server.properties").is_file() or find_world_directories(path):
            servers.append(path.name)
    return sorted(servers)


def servers_completer(prefix: str, parsed_args: argparse.Namespace, **_: Any) -> list[str]:
    return [server for server in list_servers(parsed_args.servers_dir) if server.startswith(prefix)]


def http_request(url: str, form: dict[str, str] | None = None) -> bytes:
    headers = {"User-Agent": USER_AGENT}
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        raise Error(f"HTTP {exc.code} while fetching {url}") from exc
    except urllib.error.URLError as exc:
        raise Error(f"Failed to fetch {url}: {exc.reason}") from exc


def fetch_json(url: str) -> Any:
    try:
        return json.loads(http_request(url).decode())
    except json.JSONDecodeError as exc:
        raise Error(f"Invalid JSON response from {url}") from exc


def iter_category_packs(categories: list[dict[str, Any]]):
    for category in categories:
        yield from category.get("packs") or []
        yield from iter_category_packs(category.get("categories") or [])


def load_catalog(base_url: str, kind: str, minecraft_version: str) -> dict[str, dict[str, Any]]:
    prefix = KINDS[kind]["metadata_prefix"]
    encoded_version = urllib.parse.quote(minecraft_version, safe="")
    url = f"{base_url}/assets/resources/json/{encoded_version}/{prefix}categories.json"
    data = fetch_json(url)

    packs: dict[str, dict[str, Any]] = {}
    for pack in iter_category_packs(data.get("categories") or []):
        name = pack.get("name")
        if isinstance(name, str):
            packs[name] = {
                "version": pack.get("version"),
                "display": pack.get("display"),
            }

    if not packs:
        raise Error(f"No Vanilla Tweaks {kind} found for Minecraft {minecraft_version}")
    return packs


def download_packs(
    base_url: str,
    kind: str,
    minecraft_version: str,
    pack_names: list[str],
) -> bytes:
    response = http_request(
        f"{base_url}{KINDS[kind]['zip_endpoint']}",
        {
            "packs": json.dumps({"selected": pack_names}),
            "version": minecraft_version,
        },
    )
    try:
        payload = json.loads(response)
    except json.JSONDecodeError as exc:
        raise Error(f"Vanilla Tweaks returned an invalid zip response for {kind}") from exc

    if payload.get("status") != "success" or not isinstance(payload.get("link"), str):
        message = payload.get("message") or "unknown error"
        raise Error(f"Vanilla Tweaks rejected the {kind} selection: {message}")

    download_url = urllib.parse.urljoin(base_url, payload["link"])
    return http_request(download_url)


def validate_zip(data: bytes, description: str) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            bad_entry = archive.testzip()
    except zipfile.BadZipFile as exc:
        raise Error(f"{description} is not a valid zip archive") from exc
    if bad_entry is not None:
        raise Error(f"{description} contains a corrupt entry: {bad_entry}")


def extract_datapack_zips(
    outer_zip: bytes,
    minecraft_version: str,
    pack_names: list[str],
) -> dict[str, tuple[str, bytes]]:
    validate_zip(outer_zip, f"Vanilla Tweaks datapack archive for MC {minecraft_version}")

    result: dict[str, tuple[str, bytes]] = {}
    with zipfile.ZipFile(io.BytesIO(outer_zip)) as archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        for name in pack_names:
            matches = [
                entry
                for entry in entries
                if PurePosixPath(entry.filename).name.startswith(f"{name} v")
                and entry.filename.endswith(".zip")
            ]
            if len(matches) != 1:
                raise Error(
                    f"Expected one datapack zip for {name!r} in the download, found {len(matches)}"
                )

            entry = matches[0]
            filename = PurePosixPath(entry.filename).name
            data = archive.read(entry)
            validate_zip(data, filename)
            result[name] = (filename, data)

    return result


def find_installed_datapacks(directory: Path, pack_name: str) -> list[Path]:
    if not directory.is_dir():
        return []
    prefix = f"{pack_name} v"
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.name.startswith(prefix) and path.name.endswith(".zip")
    )


def installed_datapack_version(directory: Path, pack_name: str) -> str | None:
    files = find_installed_datapacks(directory, pack_name)
    if not files:
        return None
    match = re.match(rf"^{re.escape(pack_name)} v(\S+) ", files[0].name)
    return match.group(1) if match else files[0].name


def discover_datapacks(directory: Path) -> list[DatapackRef]:
    refs: list[DatapackRef] = []
    if not directory.is_dir():
        return refs

    for path in sorted(directory.iterdir()):
        if path.name.startswith("."):
            continue
        match = DATAPACK_FILENAME_RE.match(path.name) if path.is_file() else None
        if match is None:
            if path.is_dir() or path.suffix.lower() == ".zip":
                warn(f"ignoring unmanaged datapack entry: {path.name}")
            continue
        refs.append(
            DatapackRef(
                name=match["name"],
                version=match["version"],
                minecraft=normalize_minecraft_version(match["minecraft"]),
                path=path,
            )
        )
    return refs


def read_resourcepack_ref(path: Path) -> ResourcepackRef | None:
    if not path.is_file() or path.suffix.lower() != ".zip":
        return None
    try:
        with zipfile.ZipFile(path) as archive:
            metadata = archive.read("Selected Packs.txt").decode("utf-8-sig")
    except (KeyError, OSError, UnicodeDecodeError, zipfile.BadZipFile):
        return None

    version = ""
    packs: list[str] = []
    in_packs = False
    for line in metadata.splitlines():
        stripped = line.strip()
        if stripped.startswith("Version:"):
            version = stripped.partition(":")[2].strip()
        elif stripped == "Packs:":
            in_packs = True
        elif in_packs and stripped:
            packs.append(stripped)

    if not version or not packs:
        return None
    return ResourcepackRef(
        minecraft=normalize_minecraft_version(version),
        packs=tuple(packs),
        path=path,
    )


def discover_resourcepacks(
    directory: Path,
    *,
    warn_unmanaged: bool = True,
) -> list[ResourcepackRef]:
    refs: list[ResourcepackRef] = []
    if not directory.is_dir():
        return refs

    for path in sorted(directory.iterdir()):
        if path.name.startswith("."):
            continue
        ref = read_resourcepack_ref(path)
        if ref is None:
            if warn_unmanaged and (path.is_dir() or path.suffix.lower() == ".zip"):
                warn(f"ignoring unmanaged resourcepack entry: {path.name}")
            continue
        refs.append(ref)
    return refs


def derive_minecraft_version(
    datapacks: list[DatapackRef],
    resourcepack: ResourcepackRef | None,
) -> str:
    versions = {ref.minecraft for ref in datapacks}
    if resourcepack is not None:
        versions.add(resourcepack.minecraft)
    sorted_versions = sorted(versions)
    if not versions:
        raise Error("No Vanilla Tweaks packs found; cannot derive a Minecraft version")
    if len(versions) != 1:
        raise Error(
            "Installed Vanilla Tweaks packs span multiple Minecraft versions "
            f"({', '.join(sorted_versions)}); use `upgrade <version>` to target one explicitly"
        )
    return sorted_versions[0]


def read_level_name(server_dir: Path) -> str:
    properties = server_dir / "server.properties"
    if properties.is_file():
        try:
            lines = properties.read_text().splitlines()
        except OSError as exc:
            raise Error(f"Could not read {properties}: {exc}") from exc

        for raw in lines:
            line = raw.strip()
            if not line or line.startswith(("#", "!")):
                continue
            key, sep, value = line.partition("=")
            if sep and key.strip() == "level-name":
                return value.strip() or "world"

    worlds = find_world_directories(server_dir)
    if len(worlds) == 1:
        return worlds[0].name
    return "world"


def resolve_server_dir(args: argparse.Namespace) -> Path:
    servers = list_servers(args.servers_dir)
    if args.server is not None:
        if args.server not in servers:
            available = f" (available: {', '.join(servers)})" if servers else ""
            raise Error(f"Unknown server {args.server!r} under {args.servers_dir}{available}")
        return args.servers_dir / args.server
    if not servers:
        raise Error(f"No Minecraft servers found under {args.servers_dir}")
    if len(servers) > 1:
        raise Error(
            f"Multiple Minecraft servers found under {args.servers_dir}: "
            f"{', '.join(servers)}; specify one"
        )
    return args.servers_dir / servers[0]


def resolve_directories(args: argparse.Namespace) -> tuple[Path, Path]:
    datapacks_dir = args.datapacks_dir
    resourcepacks_dir = args.resourcepacks_dir
    if datapacks_dir is not None and resourcepacks_dir is not None:
        return datapacks_dir, resourcepacks_dir

    server_dir = resolve_server_dir(args)
    if datapacks_dir is None:
        datapacks_dir = server_dir / read_level_name(server_dir) / "datapacks"
    if resourcepacks_dir is None:
        resourcepacks_dir = server_dir / "resourcepacks"
    return datapacks_dir, resourcepacks_dir


def choose_resourcepack_filename(
    source: ResourcepackRef,
    target_version: str,
    override: str | None,
) -> str:
    if override is not None:
        return override.replace("{minecraft}", target_version)
    filename = source.path.name
    if source.minecraft != target_version:
        filename = filename.replace(source.minecraft, target_version)
    return filename


def remove_obsolete_resourcepacks(directory: Path, target: Path, dry_run: bool) -> None:
    for ref in discover_resourcepacks(directory, warn_unmanaged=False):
        if ref.path == target:
            continue
        print(f"  remove {ref.path.name}")
        if not dry_run:
            ref.path.unlink(missing_ok=True)


def atomic_write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(temp_path, 0o644)
        os.replace(temp_path, target)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise


def install_datapacks(
    directory: Path,
    resolved: dict[str, tuple[str, bytes]],
    dry_run: bool,
) -> None:
    if not directory.is_dir():
        raise Error(f"Datapack directory does not exist: {directory}")

    for name, (filename, data) in resolved.items():
        target = directory / filename
        old_files = find_installed_datapacks(directory, name)
        obsolete = [path for path in old_files if path != target]

        if target.is_file() and target.read_bytes() == data:
            action = "unchanged"
        else:
            action = "updated"

        for path in obsolete:
            print(f"  remove {path.name}")
            if not dry_run:
                path.unlink()

        if action == "updated":
            print(f"  install {filename}")
            if not dry_run:
                atomic_write(target, data)
        else:
            print(f"  {filename} unchanged")


def zip_content_signature(data: bytes) -> tuple[tuple[str, str], ...]:
    """Hash zip entries independently of archive/timestamps metadata."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return tuple(
            sorted(
                (
                    entry.filename,
                    hashlib.sha256(archive.read(entry)).hexdigest(),
                )
                for entry in archive.infolist()
                if not entry.is_dir()
            )
        )


def install_resourcepack(
    directory: Path,
    filename: str,
    data: bytes,
    dry_run: bool,
) -> Path:
    validate_zip(data, filename)
    target = directory / filename

    unchanged = False
    if target.is_file():
        try:
            unchanged = zip_content_signature(target.read_bytes()) == zip_content_signature(data)
        except (OSError, zipfile.BadZipFile):
            unchanged = False

    if unchanged:
        print(f"  {target} unchanged")
    else:
        print(f"  install {target}")
        if not dry_run:
            atomic_write(target, data)

    return target


def discover_server_packs(
    args: argparse.Namespace,
) -> tuple[Path, Path, list[DatapackRef], ResourcepackRef | None]:
    datapacks_dir, resourcepacks_dir = resolve_directories(args)
    if not datapacks_dir.is_dir():
        raise Error(f"Datapack directory does not exist: {datapacks_dir}")

    datapack_refs = discover_datapacks(datapacks_dir)
    resourcepack_refs = discover_resourcepacks(resourcepacks_dir)
    if len(resourcepack_refs) > 1:
        paths = ", ".join(str(ref.path) for ref in resourcepack_refs)
        raise Error(f"Found multiple Vanilla Tweaks resourcepacks in {resourcepacks_dir}: {paths}")
    resourcepack_ref = resourcepack_refs[0] if resourcepack_refs else None
    return datapacks_dir, resourcepacks_dir, datapack_refs, resourcepack_ref


def cmd_list_servers(args: argparse.Namespace) -> int:
    for server in list_servers(args.servers_dir):
        print(server)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    datapacks_dir, resourcepacks_dir, datapack_refs, resourcepack_ref = discover_server_packs(args)
    if not datapack_refs and resourcepack_ref is None:
        print("No Vanilla Tweaks packs found.")
        return 0

    if datapack_refs:
        print(f"Datapacks in {datapacks_dir}:")
        for ref in datapack_refs:
            print(f"  {ref.name} v{ref.version} (MC {ref.minecraft})")
    if resourcepack_ref is not None:
        print(f"Resourcepacks in {resourcepacks_dir}:")
        print(f"  {resourcepack_ref.path.name} (MC {resourcepack_ref.minecraft}):")
        for name in sorted(resourcepack_ref.packs):
            print(f"    {name}")
    return 0


def cmd_update_or_upgrade(args: argparse.Namespace) -> int:
    datapacks_dir, resourcepacks_dir, datapack_refs, resourcepack_ref = discover_server_packs(args)
    if not datapack_refs and resourcepack_ref is None:
        raise Error(f"No Vanilla Tweaks packs found in {datapacks_dir} or {resourcepacks_dir}")

    if args.command == "upgrade":
        target_version = normalize_minecraft_version(args.minecraft_version)
        if not target_version:
            raise Error("Minecraft version must not be empty")
    else:
        target_version = derive_minecraft_version(datapack_refs, resourcepack_ref)

    plans: dict[str, list[str]] = {
        "datapacks": sorted({ref.name for ref in datapack_refs}),
        "resourcepacks": sorted(resourcepack_ref.packs) if resourcepack_ref else [],
    }
    source_directories = {
        "datapacks": datapacks_dir,
        "resourcepacks": resourcepacks_dir,
    }
    if args.output_dir is not None:
        output_directories = {
            "datapacks": args.output_dir / "datapacks",
            "resourcepacks": args.output_dir / "resourcepacks",
        }
    else:
        output_directories = source_directories

    for kind in KINDS:
        packs = plans[kind]
        if not packs:
            continue

        catalog = load_catalog(BASE_URL, kind, target_version)
        missing = [pack for pack in packs if pack not in catalog]
        if missing:
            available = ", ".join(sorted(catalog))
            raise Error(
                f"Vanilla Tweaks has no {kind} for MC {target_version} named: "
                f"{', '.join(missing)}\nAvailable: {available}"
            )

        print(f"Vanilla Tweaks {kind} (MC {target_version}):")
        directory = source_directories[kind]
        for name in packs:
            info = catalog[name]
            if kind == "datapacks":
                current = installed_datapack_version(directory, name)
                latest = info.get("version") or "?"
                print(f"  {name}: {current or 'not installed'} -> {latest}")
            else:
                latest = info.get("version")
                suffix = f" (v{latest})" if latest else ""
                print(f"  {name}{suffix}")

    if args.dry_run:
        return 0

    for kind in KINDS:
        packs = plans[kind]
        if not packs:
            continue

        destination = output_directories[kind]
        destination.mkdir(parents=True, exist_ok=True)

        print(f"Downloading Vanilla Tweaks {kind} for MC {target_version}...")
        archive = download_packs(BASE_URL, kind, target_version, packs)

        if kind == "datapacks":
            resolved = extract_datapack_zips(archive, target_version, packs)
            print(f"Installing datapacks into {destination}:")
            install_datapacks(destination, resolved, dry_run=False)
        else:
            assert resourcepack_ref is not None
            filename = choose_resourcepack_filename(
                resourcepack_ref,
                target_version,
                args.resourcepack_filename,
            )
            target = install_resourcepack(destination, filename, archive, dry_run=False)
            remove_obsolete_resourcepacks(destination, target, dry_run=False)
            installed_bytes = target.read_bytes() if target.is_file() else archive
            print(f"  sha1: {hashlib.sha1(installed_bytes).hexdigest()}")
            print(f"  sha256: {hashlib.sha256(installed_bytes).hexdigest()}")
            print(f"  path: {target}")

    return 0


def add_directory_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--datapacks-dir",
        type=Path,
        help="override the datapacks directory derived from --servers-dir/server",
    )
    parser.add_argument(
        "--resourcepacks-dir",
        type=Path,
        help="override the resourcepacks directory derived from --servers-dir/server",
    )


def add_server_argument(parser: argparse.ArgumentParser) -> None:
    argument = parser.add_argument(
        "server",
        nargs="?",
        help="server under --servers-dir (auto-selected if only one)",
    )
    cast(Any, argument).completer = servers_completer


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vanilla-tweaks",
        description="Update Vanilla Tweaks data packs and resource packs installed in a server.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--servers-dir",
        type=Path,
        default=DEFAULT_SERVERS_DIR,
        help=f"Minecraft servers directory (default: {DEFAULT_SERVERS_DIR})",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="write updated packs under DIR/datapacks and DIR/resourcepacks instead of updating in place",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("list-servers", help="list available Minecraft servers")

    list_parser = subparsers.add_parser("list", help="list installed Vanilla Tweaks packs")
    add_server_argument(list_parser)
    add_directory_options(list_parser)

    for command, help_text in (
        ("update", "refresh installed packs for their current Minecraft version"),
        ("upgrade", "retarget installed packs to another Minecraft version"),
    ):
        subparser = subparsers.add_parser(command, help=help_text)
        if command == "upgrade":
            subparser.add_argument(
                "minecraft_version",
                help="Minecraft version (e.g. 26.4; 26.4.1 is normalized to 26.4)",
            )
        add_server_argument(subparser)
        subparser.add_argument(
            "--dry-run",
            "-n",
            action="store_true",
            help="resolve and report changes without downloading or modifying files",
        )
        add_directory_options(subparser)
        subparser.add_argument(
            "--resourcepack-filename",
            help="override the resourcepack filename template ({minecraft} is replaced)",
        )

    if os.environ.get("_ARGCOMPLETE"):
        argcomplete.autocomplete(parser)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "list-servers":
            return cmd_list_servers(args)
        if args.command == "list":
            return cmd_list(args)
        return cmd_update_or_upgrade(args)
    except Error as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
