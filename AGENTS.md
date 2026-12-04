# Agent instructions

This is a personal Nix flake for NixOS and Home Manager, not a general-purpose reusable project. Keep changes scoped to the request and follow the existing module and flake patterns.

## Repository map and conventions

- `hosts/desktop/` and `hosts/matebook/` contain host-specific NixOS and Home Manager configuration. Host outputs are declared explicitly in `hosts/flake-module.nix`.
- `modules/common/`, `modules/nixos/`, and `modules/home-manager/` contain shared modules. Their contents are collected by `modules/flake-module.nix`; inspect that module before changing how modules are discovered or exposed.
- `packages/` contains local package definitions. Register new flake packages in `packages/flake-module.nix`.
- `isos/` defines the installer ISO; `nvim/`, `devshell/`, `lib/`, and `treefmt/` define other flake components.
- `AGENTS_GLOBAL.md` is the shared personal instruction source installed by Home Manager for OpenCode, Codex, Claude Code, and VS Code Copilot.
- Home Manager is integrated into the NixOS hosts. There are currently no standalone `homeConfigurations` entries.
- Flake inputs are pinned in `flake.lock`. Do not update inputs or rewrite the lock file unless requested.

## Validation

Use the repository formatter and checks as appropriate:

```shell
nix fmt
nix flake check
```

`nix flake check` builds the configured checks for both NixOS hosts and can be resource-intensive. Git-backed flake references such as `.#...` do not include new untracked files. Before evaluating or building a change that adds files, run `git add -N <new-file>` for each one; this marks the path as intent-to-add so Nix can see it without staging its contents.

For a targeted evaluation or build, substitute `matebook` for `desktop` as needed:

```shell
nix eval --raw .#nixosConfigurations.desktop.config.system.build.toplevel.drvPath
nix build .#nixosConfigurations.desktop.config.system.build.toplevel
```

## Activation scripts and systemd units

Treat building a configuration and activating it as different levels of testing. A build checks evaluation and derivations; it does not prove that an activation script or service behaves correctly at runtime.

For example, build the NixOS generation or the integrated Home Manager activation package without applying it to the running system:

```shell
nix build .#nixosConfigurations.desktop.config.system.build.toplevel
nix build .#nixosConfigurations.desktop.config.home-manager.users.matt.home.activationPackage
```

The Home Manager attribute uses the current default username (`matt`); adjust it if the host definition changes. Inspect generated scripts and units rather than executing them as a build check.

When runtime testing is requested, choose the narrowest test that exercises the change. For a Home Manager activation hook, test only the relevant DAG entry and its dependencies in an isolated temporary home/state where possible; do not run the full activation just to exercise one hook. Check both the intended path and important skip/idempotence paths. For systemd behavior, inspect the generated unit first and prefer a disposable VM or NixOS test for runtime checks.

For NixOS, use the least invasive test that answers the question:

- `nixos-rebuild build --flake .#desktop` builds the system closure without activating it.
- `nixos-rebuild dry-activate --flake .#desktop` builds and previews activation changes without applying them. The reported changes are not guaranteed to be complete.
- `nixos-rebuild build-vm --flake /path/to/repo#desktop` builds a VM launcher for runtime testing. Run it from a disposable working directory, passing the absolute path to this flake: the command creates a `result` symlink, and starting the VM creates a persistent `*.qcow2` disk there.
- `nixos-rebuild test --flake .#desktop` activates the configuration on the current machine but does not make it the default boot entry. It can run Home Manager hooks and start or stop services, so it is useful for trying a configuration live but is not a sandbox.

Do not run `nixos-rebuild test`, `nixos-rebuild switch`, `home-manager switch`, a full generated activation script, or `systemctl start` on the current host unless the user explicitly authorizes that. If an isolated test is not feasible, explain the limitation and ask before testing on the host. Both configured hosts also enable an initrd oneshot that resets the root subvolume on boot; never use a real host boot as a casual test of that behavior.
