{
  lib,
  python3,
  ruff,
  ty,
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

    runHook postInstallCheck
  '';

  meta = {
    inherit (pyproject.project) description;
    license = lib.licenses.mit;
    platforms = lib.platforms.unix;
    mainProgram = "vanilla-tweaks";
  };
}
