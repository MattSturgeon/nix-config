# Quad world modpack

This directory manages mods installed on `desktop`'s 'Quad' Minecraft server, using [Packwiz](https://github.com/packwiz/packwiz).
It also serves as the source-of-truth for the Minecraft version to use, as the nix-minecraft server is derived from [`pack.toml`](./pack.toml)

[`default.nix`](./default.nix) provides a link-farm containing all files in the modpack, fetched from the pinned URLs+hashes. It can be built using `nix build .#quad-modpack`.

To update mods, run:
```console
packwiz update --all
```

To migrate to a new Minecraft version, run:
```console
packwiz migrate minecraft [version]
```

You can also add or remove mods using `packwiz modrinth add [mod-slug]` and `packwiz remove [mod-slug]`, respectively.
See `packwiz --help` or the [online reference](https://packwiz.infra.link/reference/commands/packwiz/) for more detail.

## Vanilla Tweaks data packs

Vanilla Tweaks datapacks are **not** managed by Packwiz or Nix.
Instead, use the [`vanilla-tweaks`](../vanilla-tweaks/README.md) CLI to update and upgrade them imperatively in `/srv/minecraft/quad/world/datapacks`.
See its README for pack discovery, version handling, and staging/override options.

### Update workflow

Stop the server first so both the backup and the pack update see a consistent, fully saved world:

```console
sudo systemctl stop minecraft-server-quad
sudo mc-archive quad
```

To inspect the installed packs:

```console
sudo vanilla-tweaks list
```

To refresh the installed packs for their current Minecraft version:

```console
sudo vanilla-tweaks update
```

To move the installed packs to another Minecraft version:

```console
sudo vanilla-tweaks upgrade 26.4
```

Use `--dry-run` on either command to preview changes.
Then start the server and verify the packs:

```console
sudo systemctl start minecraft-server-quad
journalctl -u minecraft-server-quad -b
```

Run `/datapack list` in the server console to confirm the new data packs are enabled.
