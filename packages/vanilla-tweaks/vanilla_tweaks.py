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
import zlib
from collections.abc import Iterator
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
    """Map a Minecraft release version or datapack range to the VT picker version."""
    # Datapack filenames may record a supported range, e.g. "1.21-1.21.11".
    version = version.strip().split("-", 1)[0].strip()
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
    try:
        entries = list(servers_dir.iterdir())
    except OSError:
        return []
    servers = []
    for path in entries:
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
        detail = ""
        try:
            payload = json.loads(exc.read().decode())
            if isinstance(payload, dict) and isinstance(payload.get("message"), str):
                detail = f": {payload['message']}"
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            pass
        raise Error(f"HTTP {exc.code} while fetching {url}{detail}") from exc
    except urllib.error.URLError as exc:
        raise Error(f"Failed to fetch {url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise Error(f"Timed out while fetching {url}") from exc


def fetch_json(url: str) -> dict[str, Any]:
    try:
        data = json.loads(http_request(url).decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Error(f"Invalid JSON response from {url}") from exc
    if not isinstance(data, dict):
        raise Error(f"Unexpected JSON response from {url}: expected an object")
    return data


def iter_category_packs(
    categories: list[Any],
    root_category: str | None = None,
) -> Iterator[tuple[str | None, dict[str, Any]]]:
    for category in categories:
        if not isinstance(category, dict):
            raise Error("Malformed Vanilla Tweaks catalog: category is not an object")
        category_id = category.get("category")
        if root_category is None:
            current_root = category_id
        else:
            # Nested category: preserve the inherited root category so a
            # pack under e.g. "GUI > Inventories & Containers" is requested
            # under the top-level "gui" category.
            current_root = root_category
        packs = category.get("packs") or []
        if not isinstance(packs, list):
            raise Error("Malformed Vanilla Tweaks catalog: category packs is not a list")
        for pack in packs:
            if not isinstance(pack, dict):
                raise Error("Malformed Vanilla Tweaks catalog: pack is not an object")
            yield current_root, pack
        subcategories = category.get("categories") or []
        if not isinstance(subcategories, list):
            raise Error("Malformed Vanilla Tweaks catalog: subcategories is not a list")
        yield from iter_category_packs(subcategories, current_root)


def load_catalog(base_url: str, kind: str, minecraft_version: str) -> dict[str, dict[str, Any]]:
    prefix = KINDS[kind]["metadata_prefix"]
    encoded_version = urllib.parse.quote(minecraft_version, safe="")
    url = f"{base_url}/assets/resources/json/{encoded_version}/{prefix}categories.json"
    data = fetch_json(url)
    categories = data.get("categories")
    if not isinstance(categories, list):
        raise Error(
            f"Unexpected Vanilla Tweaks {kind} catalog response from {url}: missing categories list"
        )

    packs: dict[str, dict[str, Any]] = {}
    for category_id, pack in iter_category_packs(categories):
        name = pack.get("name")
        if not isinstance(name, str) or not name:
            raise Error(f"Malformed Vanilla Tweaks catalog: pack is missing a name ({url})")
        if name in packs:
            raise Error(f"Malformed Vanilla Tweaks catalog: duplicate pack name {name!r} ({url})")
        packs[name] = {
            "version": pack.get("version"),
            "display": pack.get("display"),
            "category": category_id,
        }

    if not packs:
        raise Error(f"No Vanilla Tweaks {kind} found for Minecraft {minecraft_version}")
    return packs


def download_packs(
    base_url: str,
    kind: str,
    minecraft_version: str,
    catalog: dict[str, dict[str, Any]],
    pack_names: list[str],
) -> bytes:
    # The Vanilla Tweaks zip endpoint expects a mapping of lower-case
    # top-level category identifiers to lists of pack names, not a flat
    # list of packs. Normalise paths such as "Decorative/Cosmetic" to
    # their first segment ("decorative").
    by_category: dict[str, list[str]] = {}
    for name in pack_names:
        info = catalog.get(name)
        if not info:
            raise Error(f"Vanilla Tweaks catalog has no {kind} named {name!r}")
        category = info.get("category")
        if not isinstance(category, str) or not category:
            raise Error(f"Vanilla Tweaks catalog entry for {name!r} is missing a category")
        normalized = category.split("/", 1)[0].strip().lower()
        by_category.setdefault(normalized, []).append(name)

    response = http_request(
        f"{base_url}{KINDS[kind]['zip_endpoint']}",
        {
            "packs": json.dumps(by_category),
            "version": minecraft_version,
        },
    )
    try:
        payload = json.loads(response.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Error(f"Vanilla Tweaks returned an invalid zip response for {kind}") from exc
    if not isinstance(payload, dict):
        raise Error(f"Vanilla Tweaks returned an unexpected zip response for {kind}")

    link = payload.get("link")
    if payload.get("status") != "success" or not isinstance(link, str) or not link.strip():
        message = payload.get("message") or "unknown error"
        raise Error(f"Vanilla Tweaks rejected the {kind} selection: {message}")

    download_url = urllib.parse.urljoin(base_url, link)
    return http_request(download_url)


def validate_zip(data: bytes, description: str) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            bad_entry = archive.testzip()
            if not archive.namelist():
                raise Error(f"{description} is an empty zip archive")
    except (OSError, RuntimeError, zlib.error, zipfile.BadZipFile, zipfile.LargeZipFile) as exc:
        raise Error(f"{description} is not a valid zip archive") from exc
    if bad_entry is not None:
        raise Error(f"{description} contains a corrupt entry: {bad_entry}")


def parse_datapack_filename(filename: str) -> tuple[str, str, str] | None:
    match = DATAPACK_FILENAME_RE.match(filename)
    if match is None:
        return None
    return match["name"], match["version"], match["minecraft"]


def validate_datapack_zip(data: bytes, description: str) -> None:
    validate_zip(data, description)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if "pack.mcmeta" not in archive.namelist():
            raise Error(f"{description} is missing pack.mcmeta")


def extract_datapack_zips(
    outer_zip: bytes,
    minecraft_version: str,
    pack_names: list[str],
) -> dict[str, tuple[str, bytes]]:
    validate_zip(outer_zip, f"Vanilla Tweaks datapack archive for MC {minecraft_version}")

    result: dict[str, tuple[str, bytes]] = {}
    with zipfile.ZipFile(io.BytesIO(outer_zip)) as archive:
        entries = [
            (entry, PurePosixPath(entry.filename).name)
            for entry in archive.infolist()
            if not entry.is_dir()
        ]
        parsed: dict[str, list[tuple[zipfile.ZipInfo, str]]] = {}
        for entry, filename in entries:
            if not filename.endswith(".zip"):
                continue
            datapack = parse_datapack_filename(filename)
            if datapack is not None:
                parsed.setdefault(datapack[0], []).append((entry, filename))

        for name in pack_names:
            matches = parsed.get(name, [])
            if len(matches) != 1:
                raise Error(
                    f"Expected one datapack zip for {name!r} in the download, found {len(matches)}"
                )

            entry, filename = matches[0]
            datapack = parse_datapack_filename(filename)
            assert datapack is not None
            datapack_version = normalize_minecraft_version(datapack[2])
            if datapack_version != minecraft_version:
                raise Error(
                    f"Datapack {filename!r} targets MC {datapack_version}, "
                    f"expected MC {minecraft_version}"
                )
            data = archive.read(entry)
            validate_datapack_zip(data, filename)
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


def parse_resourcepack_metadata(metadata: str) -> tuple[str, tuple[str, ...]] | None:
    version = ""
    packs: list[str] = []
    in_packs = False
    for raw_line in metadata.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        if in_packs:
            if raw_line[0].isspace():
                packs.append(stripped)
                continue
            # A non-indented line starts another section, not a pack entry.
            break
        if stripped.startswith("Version:"):
            version = stripped.partition(":")[2].strip()
        elif stripped == "Packs:":
            in_packs = True

    if not version or not packs:
        return None
    return version, tuple(packs)


def read_resourcepack_ref(path: Path) -> ResourcepackRef | None:
    if not path.is_file() or path.suffix.lower() != ".zip":
        return None
    try:
        with zipfile.ZipFile(path) as archive:
            metadata = archive.read("Selected Packs.txt").decode("utf-8-sig")
    except (KeyError, OSError, UnicodeDecodeError, zipfile.BadZipFile):
        return None

    parsed = parse_resourcepack_metadata(metadata)
    if parsed is None:
        return None
    version, packs = parsed
    return ResourcepackRef(
        minecraft=normalize_minecraft_version(version),
        packs=packs,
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
                name = value.strip()
                if name:
                    return name
                break

    worlds = find_world_directories(server_dir)
    if len(worlds) == 1:
        return worlds[0].name
    if len(worlds) > 1:
        names = ", ".join(path.name for path in worlds)
        raise Error(
            f"Could not infer the world directory for {server_dir}: "
            f"multiple worlds found ({names}); start the server to generate "
            "server.properties or specify --datapacks-dir and --resourcepacks-dir"
        )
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


def validate_resourcepack_filename(filename: str) -> None:
    if (
        not filename
        or filename in {".", ".."}
        or "/" in filename
        or "\\" in filename
        or "\0" in filename
        or Path(filename).name != filename
    ):
        raise Error(
            f"Invalid resourcepack filename {filename!r}: expected a plain filename "
            "without path separators"
        )


def choose_resourcepack_filename(
    source: ResourcepackRef,
    target_version: str,
    override: str | None,
) -> str:
    if override is not None:
        filename = override.replace("{minecraft}", target_version)
    else:
        filename = source.path.name
        if source.minecraft != target_version:
            filename = filename.replace(source.minecraft, target_version)
    validate_resourcepack_filename(filename)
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

        if action == "updated":
            print(f"  install {filename}")
            if not dry_run:
                atomic_write(target, data)
        else:
            print(f"  {filename} unchanged")

        for path in obsolete:
            print(f"  remove {path.name}")
            if not dry_run:
                path.unlink()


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


def validate_resourcepack_archive(
    data: bytes,
    description: str,
    expected_version: str,
    expected_packs: list[str],
) -> None:
    validate_zip(data, description)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if "pack.mcmeta" not in names:
                raise Error(f"{description} is missing pack.mcmeta")
            metadata = archive.read("Selected Packs.txt").decode("utf-8-sig")
    except KeyError as exc:
        raise Error(f"{description} is missing Selected Packs.txt") from exc
    except UnicodeDecodeError as exc:
        raise Error(f"{description} has invalid Selected Packs.txt metadata") from exc

    parsed = parse_resourcepack_metadata(metadata)
    if parsed is None:
        raise Error(f"{description} has invalid Selected Packs.txt metadata")
    version, packs = parsed
    actual_version = normalize_minecraft_version(version)
    if actual_version != expected_version:
        raise Error(f"{description} targets MC {actual_version}, expected MC {expected_version}")
    missing = sorted(set(expected_packs) - set(packs))
    unexpected = sorted(set(packs) - set(expected_packs))
    if missing or unexpected:
        details = []
        if missing:
            details.append(f"missing {', '.join(missing)}")
        if unexpected:
            details.append(f"unexpected {', '.join(unexpected)}")
        raise Error(f"{description} does not match the requested packs ({'; '.join(details)})")


def install_resourcepack(
    directory: Path,
    filename: str,
    data: bytes,
    dry_run: bool,
) -> Path:
    validate_resourcepack_filename(filename)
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
    if not datapacks_dir.is_dir() and not resourcepacks_dir.is_dir():
        raise Error(
            f"Neither datapack directory {datapacks_dir} nor "
            f"resourcepack directory {resourcepacks_dir} exists"
        )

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
    if args.resourcepack_filename is not None:
        validate_resourcepack_filename(
            args.resourcepack_filename.replace("{minecraft}", target_version)
        )

    resourcepack_filename: str | None = None
    if resourcepack_ref is not None and plans["resourcepacks"]:
        resourcepack_filename = choose_resourcepack_filename(
            resourcepack_ref,
            target_version,
            args.resourcepack_filename,
        )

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
        destination = output_directories[kind]
        if destination.exists() and not destination.is_dir():
            raise Error(f"Destination is not a directory: {destination}")

    catalogs: dict[str, dict[str, dict[str, Any]]] = {}
    for kind in KINDS:
        packs = plans[kind]
        if not packs:
            continue

        catalogs[kind] = load_catalog(BASE_URL, kind, target_version)
        catalog = catalogs[kind]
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
        print("Dry run: no pack archives downloaded or files changed.")
        return 0

    # Fetch and validate every requested archive before modifying any destination.
    prepared_datapacks: tuple[Path, dict[str, tuple[str, bytes]]] | None = None
    prepared_resourcepack: tuple[Path, str, bytes] | None = None
    for kind in KINDS:
        packs = plans[kind]
        if not packs:
            continue

        print(f"Downloading Vanilla Tweaks {kind} for MC {target_version}...")
        archive = download_packs(BASE_URL, kind, target_version, catalogs[kind], packs)

        if kind == "datapacks":
            resolved = extract_datapack_zips(archive, target_version, packs)
            prepared_datapacks = (output_directories[kind], resolved)
        else:
            assert resourcepack_ref is not None
            assert resourcepack_filename is not None
            validate_resourcepack_archive(
                archive,
                f"Vanilla Tweaks resourcepack archive for MC {target_version}",
                target_version,
                packs,
            )
            prepared_resourcepack = (output_directories[kind], resourcepack_filename, archive)

    if prepared_datapacks is not None:
        destination, resolved = prepared_datapacks
        destination.mkdir(parents=True, exist_ok=True)
        print(f"Installing datapacks into {destination}:")
        install_datapacks(destination, resolved, dry_run=False)

    if prepared_resourcepack is not None:
        destination, filename, archive = prepared_resourcepack
        destination.mkdir(parents=True, exist_ok=True)
        print(f"Installing resourcepack into {destination}:")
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
            help="resolve and report planned changes without downloading packs or modifying files",
        )
        add_directory_options(subparser)
        subparser.add_argument(
            "--resourcepack-filename",
            help="override the resourcepack filename template ({minecraft} is replaced)",
        )

    if os.environ.get("_ARGCOMPLETE"):
        argcomplete.autocomplete(parser)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "list-servers":
            return cmd_list_servers(args)
        if args.command == "list":
            return cmd_list(args)
        return cmd_update_or_upgrade(args)
    except (Error, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
