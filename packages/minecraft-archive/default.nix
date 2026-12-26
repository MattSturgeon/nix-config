{
  lib,
  python3,
  installShellFiles,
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

  build-system = [ python3.pkgs.setuptools ];

  src = cleanSourceWith {
    src = ./.;
    excludeExtensions = [
      "nix"
    ];
  };

  serversDir = "/srv/minecraft";

  nativeBuildInputs = [
    installShellFiles
    python3.pkgs.argcomplete
  ];

  dependencies = with python3.pkgs; [
    argcomplete
    nbtlib
    tqdm
  ];

  postPatch = ''
    # Render $serversDir as a double-quoted Python string literal.
    serversDirPy=$(${python3.interpreter} -c 'import json, sys; print(json.dumps(sys.argv[1]))' "$serversDir")
    substituteInPlace main.py --replace-fail 'Path("/srv/minecraft")' "Path($serversDirPy)"
  '';

  postInstall = ''
    installShellCompletion --cmd mc-archive \
      --bash <(register-python-argcomplete mc-archive --shell bash) \
      --fish <(register-python-argcomplete mc-archive --shell fish) \
      --zsh <(register-python-argcomplete mc-archive --shell zsh)
  '';

  nativeCheckInputs = [ python3.pkgs.pytestCheckHook ];

  meta = {
    inherit (pyproject.project) description;
    platforms = lib.platforms.linux;
    license = lib.licenses.mit;
    mainProgram = "mc-archive";
  };
}
