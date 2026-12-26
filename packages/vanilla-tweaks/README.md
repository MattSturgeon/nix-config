# Vanilla Tweaks CLI

A CLI package to update Vanilla Tweaks datapacks and resource packs installed in a Minecraft server.

By default, it targets my Quad server installed at `/srv/minecraft/quad` on `desktop`.

## Motivation

While [Packwiz](https://github.com/packwiz/packwiz) and other modpack management tools are useful for managing mods and datapacks,
Vanilla Tweaks is a poor fit: its download endpoints are ephemeral and cannot be pinned to content-addressed versions,
and its [terms](https://vanillatweaks.net/terms/) place conditions on redistribution (requiring modification or additions, credit, and free community access) rather than allowing verbatim vendoring.

## Usage

If installed or available in a dev shell, run `vanilla-tweaks`.
From this repo, use `nix run .#vanilla-tweaks -- --help` or `nix shell .#vanilla-tweaks -c vanilla-tweaks --help`.

The script discovers installed packs from the server directories:

- Datapacks are recognized by the `name v<version> (MC <version>).zip` filename convention.
- Resource packs are recognized by the `Selected Packs.txt` metadata inside the zip, which records the selected packs and Vanilla Tweaks Minecraft version.

Unrecognized pack entries are reported as unmanaged and left untouched.

List installed packs without contacting Vanilla Tweaks:

```console
vanilla-tweaks list
```

Refresh the installed packs for their current Minecraft version:

```console
vanilla-tweaks update
```

Retarget the installed packs to another Minecraft version:

```console
vanilla-tweaks upgrade 26.4
```

`update` derives the Minecraft version from the installed packs.
`upgrade` targets the requested version explicitly; full versions such as `26.4.1` or `1.21.11` are normalized to the major.minor version used by Vanilla Tweaks (`26.4` or `1.21`).
Datapack filenames that record a supported range (for example `(MC 1.21-1.21.11)`) are normalized to the picker version (`1.21`) as well.
Pass `--dry-run` to either command to query the catalog for latest versions and report planned changes without downloading pack archives or writing files.

All requested archives are downloaded and validated before any installed files are changed.
Datapack updates install the replacement before removing older versions of the same pack, preserve unrelated files, and skip rewriting identical downloads.
Resource pack updates write a single combined zip, remove the previous Vanilla Tweaks resourcepack zip only after the new zip is installed, and print its SHA-1/SHA-256 for server configuration.

To stage updates without modifying live server files:

```console
vanilla-tweaks --output-dir /tmp/vt-stage update
```

Staged output is written under `/tmp/vt-stage/datapacks` and `/tmp/vt-stage/resourcepacks`.

Use `--server-dir` to select another server directory (default `/srv/minecraft/quad`); the world directory is read from `level-name` in `server.properties`.
`--datapacks-dir`, `--resourcepacks-dir`, and `--resourcepack-filename` override the derived pack paths and resourcepack filename.
The resourcepack filename override is a plain filename/template and must not contain path separators.

The script uses Vanilla Tweaks' internal picker endpoints (`dpcategories.json`/`rpcategories.json` and the `zipdatapacks.php`/`zipresourcepacks.php` POST endpoints), which are not a documented public API.
If they change or fail, update the packs manually from the [data pack picker](https://vanillatweaks.net/picker/datapacks/) or [resource pack picker](https://vanillatweaks.net/picker/resource-packs/).
