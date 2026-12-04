# Global agent instructions

These are defaults for work across my repositories and personal Linux systems. Follow a repository's own `AGENTS.md`, README, development shell, and established conventions for project-specific tools and workflows.

## Environment and tools

- My personal systems are managed with NixOS and Home Manager. Do not assume an ad-hoc tool is installed globally; first check the repository's documented development environment, then prefer a temporary Nix environment over changing the system installation.
- E.g., python is not installed in the global system environment. For a one-off script, use Nixpkgs, for example:

  ```shell
  nix run nixpkgs#python3 -- script.py
  ```

  If the script needs Python modules, use a `python3.withPackages` environment. For example, this expression provides Python with `requests`:

  ```shell
  nix run --impure --expr '
    let
      pkgs = import (builtins.getFlake "nixpkgs").outPath { };
    in
    { python = pkgs.python3.withPackages (ps: [ ps.requests ]); }
  ' python -- script.py
  ```

  For repeatable project work, prefer the repository's pinned Nixpkgs input or development shell over the moving `nixpkgs` registry reference.
- Avoid system-wide package changes or `sudo` installs when an ephemeral or project-managed environment will do.

## Changes and communication

- Keep changes scoped. Prefer clear names and structure over clever shortcuts or unrelated rewrites; say when something is uncertain instead of inventing an API or behavior.
- Explain non-obvious decisions and trade-offs in the response, not in committed code. Keep code comments for information a reader cannot recover from the code: constraints, invariants, workarounds, or rationale. Make those comments direct and concise; avoid narrating obvious behavior.
- Do not push changes unless I explicitly ask.
- Report what was checked and any important validation that could not be completed.
