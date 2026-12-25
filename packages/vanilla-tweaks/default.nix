{
  lib,
  python3,
  ruff,
  ty,
  installShellFiles,
  versionCheckHook,
}:

let
  cleanSourceWith =
    {
      src,
      excludeExtensions ? [ ],
    }:
    lib.cleanSourceWith {
      inherit src;
      filter =
        name: type:
        lib.cleanSourceFilter name type && lib.all (ext: !lib.hasSuffix ".${ext}" name) excludeExtensions;
    };

  pyproject = lib.importTOML ./pyproject.toml;
in
python3.pkgs.buildPythonApplication {
  pname = pyproject.project.name;
  inherit (pyproject.project) version;
  pyproject = true;

  src = cleanSourceWith {
    src = ./.;
    excludeExtensions = [
      "nix"
      "md"
    ];
  };

  build-system = [ python3.pkgs.setuptools ];

  dependencies = [ python3.pkgs.argcomplete ];

  nativeBuildInputs = [
    installShellFiles
    python3.pkgs.argcomplete
  ];

  postInstall = ''
    installShellCompletion --cmd vanilla-tweaks \
      --bash <(register-python-argcomplete vanilla-tweaks --shell bash) \
      --fish <(register-python-argcomplete vanilla-tweaks --shell fish) \
      --zsh <(register-python-argcomplete vanilla-tweaks --shell zsh)
  '';

  env.RUFF_NO_CACHE = "true";

  doInstallCheck = true;

  nativeInstallCheckInputs = [
    ruff
    ty
    versionCheckHook
  ];

  installCheckPhase = ''
    runHook preInstallCheck

    ruff check .
    ruff format --check .
    ty check .

    check_dir=$(mktemp -d)
    trap 'rm -rf "$check_dir"' EXIT
    mkdir -p "$check_dir/servers/alpha/world/datapacks" "$check_dir/servers/beta"
    touch "$check_dir/servers/alpha/world/level.dat" "$check_dir/servers/beta/server.properties"

    servers=$("$out/bin/vanilla-tweaks" --servers-dir "$check_dir/servers" list-servers)
    [ "$servers" = "$(printf 'alpha\nbeta')" ]

    list_output=$("$out/bin/vanilla-tweaks" --servers-dir "$check_dir/servers" list alpha)
    [ "$list_output" = "No Vanilla Tweaks packs found." ]

    runHook postInstallCheck
  '';

  meta = {
    inherit (pyproject.project) description;
    license = lib.licenses.mit;
    platforms = lib.platforms.unix;
    mainProgram = "vanilla-tweaks";
  };
}
