# My nix configuration

This is a Nix flake defining my system and user configurations. It is a constant work-in-progress and is not intended as a template, although you may find some bits interesting.

## Repository layout

- `hosts/` — host-specific NixOS and Home Manager configuration for `desktop` and `matebook`.
- `modules/common/`, `modules/nixos/`, `modules/home-manager/` — shared NixOS and Home Manager modules.
- `packages/` — locally defined packages, exposed as flake packages.
- `isos/` — the custom installer ISO (`.#installer`).
- `nvim/` — Neovim configuration and related flake outputs.
- `devshell/` — the development shell.
- `lib/` — Nix helper functions.
- `treefmt/` — formatting and linting configuration.

## Development

If `nix-command` and `flakes` are not enabled for your normal Nix environment, run `nix-shell` from this directory to enter the legacy development shell. It enables those features for the shell and provides the repository's development tools. Otherwise, use `nix develop`.

Format and run the configured Nix formatters/diagnostics with:

```shell
nix fmt
```

Evaluate and build the flake's configured checks with:

```shell
nix flake check
```

CI also runs a flake checker and builds the configured checks for their supported systems.

## Installing

Install a NixOS configuration with `nixos-rebuild`, using one of the host names declared in `hosts/`:

```shell
sudo nixos-rebuild switch --flake .#desktop
# or
sudo nixos-rebuild switch --flake .#matebook
```

The `.#<host>` part can be omitted if the current system's hostname matches the configuration name.

Home Manager is currently included in these NixOS host configurations. The flake does not currently expose standalone Home Manager configurations, so a command such as `home-manager switch --flake .#matt@desktop` will not work.

## Fresh install

For a fresh Matebook install, boot the custom installer ISO built above (or another NixOS live environment with `disko` available), then create the disk layout and install the system:

```shell
sudo disko --flake github:MattSturgeon/nix-config#matebook --mode disko
sudo nixos-install --flake github:MattSturgeon/nix-config#matebook --no-root-password
```

**Warning:** `disko` will erase the disk configured in `hosts/matebook/disks.nix`, create its partitions, and mount them at `/mnt`. Verify that this is the intended disk before running it. `nixos-install` installs the `matebook` configuration into `/mnt`.

### TPM2 unlock

If the disk partitions are encrypted, you may wish to enroll TPM2 to automatically unlock them during boot. Do this while booted into the installed system:

```shell
# Example values; confirm the correct encrypted partition and PCR policy for this system.
disk=/dev/nvme0n1p2
pcrs="1+5+7+12+14"
sudo systemd-cryptenroll --wipe-slot tpm2 --tpm2-device auto --tpm2-pcrs "$pcrs" "$disk"
```

See [TPM2 PCRs and policies](https://www.freedesktop.org/software/systemd/man/latest/systemd-cryptenroll.html#TPM2%20PCRs%20and%20policies) in the `systemd-cryptenroll` man page.

## Live USB

Build the custom bootable installer ISO with:

```shell
nix build .#installer
```

The ISO can then be flashed using `dd`, GNOME Disks, or a similar tool. It includes much of my normal configuration for convenience; useful tools and scripts may be added over time.

## Updating

Update the flake inputs recorded in `flake.lock` with:

```shell
nix flake update
```

Optionally, add `--commit-lock-file` to commit the lock-file update. After updating, rebuild/install the chosen host with `nixos-rebuild` as described above.

On a non-NixOS system, the Nix package manager is managed separately and can be updated with `nix upgrade-nix`.
