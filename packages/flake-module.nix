{
  perSystem =
    { pkgs, ... }:
    {
      packages = {
        minecraft-archive = pkgs.callPackage ./minecraft-archive { };
        opencode = pkgs.callPackage ./opencode { };
        quad-modpack = pkgs.callPackage ./quad-modpack { };
        yaemoji-idea-plugin = pkgs.callPackage ./yaemoji-idea-plugin { };
      };
    };
}
