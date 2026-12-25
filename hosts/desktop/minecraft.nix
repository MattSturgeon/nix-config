{
  lib,
  self,
  inputs,
  config,
  pkgs,
  ...
}:
let
  inherit (pkgs.stdenv.hostPlatform) system;
  inherit (inputs.nix-minecraft.legacyPackages.${system}) minecraftServers;
  inherit (self.packages.${system}) quad-modpack;

  minecraft-archive = self.packages.${system}.minecraft-archive.overrideAttrs {
    serversDir = config.services.minecraft-servers.dataDir;
  };

  vanilla-tweaks = self.packages.${system}.vanilla-tweaks.overrideAttrs {
    serversDir = config.services.minecraft-servers.dataDir;
  };
in
{
  imports = [
    inputs.nix-minecraft.nixosModules.minecraft-servers
  ];

  services.minecraft-servers = {
    enable = true;
    eula = true;
    openFirewall = true;
    servers = {
      "quad" = {
        enable = true;
        package =
          let
            # Derive nix-minecraft package from quad-modpack's metadata
            attrName = "fabric-${lib.replaceString "." "_" quad-modpack.pack.versions.minecraft}";
          in
          minecraftServers.${attrName}.override (old: {
            loaderVersion = quad-modpack.pack.versions.fabric;
            jre_headless =
              lib.warnIf (lib.versionAtLeast old.jre_headless.version "25")
                "nix-minecraft is using Java ${old.jre_headless.version}, override is now redundant"
                pkgs.openjdk25_headless;
          });
        jvmOpts = "-Xmx4G -Xms1G";
        serverProperties = {
          motd = "Matt's Quad world";
          level-seed = "-3431479793612438569";
          difficulty = "hard";
          gamemode = "survival";
          view-distance = 20;
          simulation-distance = 10;
          max-players = 5;
          white-list = false;
          server-port = 43000;
        };
        symlinks.mods = "${quad-modpack}/mods";
      };
    };
  };

  environment.systemPackages = [
    minecraft-archive
    vanilla-tweaks
  ];

  # Give matt read access to minecraft data
  users.users.matt.extraGroups = [ "minecraft" ];
}
