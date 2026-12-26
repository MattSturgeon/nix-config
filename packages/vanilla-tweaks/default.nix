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

  serversDir = "/srv/minecraft";

  nativeBuildInputs = [
    installShellFiles
    python3.pkgs.argcomplete
  ];

  postPatch = ''
    # Render $serversDir as a double-quoted Python string literal.
    serversDirPy=$(${python3.interpreter} -c 'import json, sys; print(json.dumps(sys.argv[1]))' "$serversDir")
    substituteInPlace vanilla_tweaks.py --replace-fail \
      'DEFAULT_SERVERS_DIR = Path("/srv/minecraft")' "DEFAULT_SERVERS_DIR = Path($serversDirPy)"
  '';

  postInstall = ''
    installShellCompletion --cmd vanilla-tweaks \
      --bash <(register-python-argcomplete vanilla-tweaks --shell bash) \
      --fish <(register-python-argcomplete vanilla-tweaks --shell fish) \
      --zsh <(register-python-argcomplete vanilla-tweaks --shell zsh)
  '';

  env.RUFF_NO_CACHE = "true";

  nativeCheckInputs = [
    python3.pkgs.pytest
    python3.pkgs.pytestCheckHook
    ruff
    ty
  ];

  nativeInstallCheckInputs = [ versionCheckHook ];

  preCheck = ''
    ruff check .
    ruff format --check .
    ty check .
  '';

  meta = {
    inherit (pyproject.project) description;
    license = lib.licenses.mit;
    platforms = lib.platforms.unix;
    mainProgram = "vanilla-tweaks";
  };
}
