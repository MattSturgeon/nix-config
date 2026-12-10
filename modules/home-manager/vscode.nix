{
  pkgs,
  lib,
  config,
  inputs,
  ...
}:
let
  inherit (lib) mkEnableOption mkIf;
  cfg = config.custom.editors;

  inherit (inputs.nix-vscode-extensions.extensions.${pkgs.stdenv.hostPlatform.system})
    vscode-marketplace
    ;
in
{
  options.custom.editors = {
    vscode = mkEnableOption "Use VSCode";
  };

  config = mkIf cfg.vscode {
    programs.vscode = {
      enable = true;
      mutableExtensionsDir = false;

      profiles.default = {
        enableUpdateCheck = false;
        enableExtensionUpdateCheck = false;

        userSettings = {
          # UI
          "window.titleBarStyle" = "custom"; # native or custom
          "window.menuBarVisibility" = "toggle"; # Hidden until hitting <Alt>
          "workbench.sideBar.location" = "right";
          "workbench.editor.closeOnFileDelete" = true;
          "workbench.editor.enablePreview" = false;
          "workbench.editor.empty.hint" = "hidden";
          "workbench.iconTheme" = "vs-minimal";
          "workbench.startupEditor" = "none";
          "workbench.statusBar.visible" = true;
          "workbench.tips.enabled" = false;
          "workbench.welcomePage.walkthroughs.openOnInstall" = false;
          "window.zoomLevel" = -1; # Make everything more compact

          "telemetry.telemetryLevel" = "off";

          # Theme & font
          # TODO define somewhere central/common
          "workbench.colorTheme" = "Catppuccin Mocha";
          "editor.fontFamily" = "'JetBrains Mono', 'Symbols Nerd Font', 'Noto Color Emoji'";
          "editor.fontSize" = 14;
          "editor.fontLigatures" = true;

          # Git
          "git.confirmSync" = false;

          # Terminal
          # TODO use common config
          "terminal.external.linuxExec" = "kitty";
          "terminal.integrated.defaultProfile.linux" = "fish";
          "terminal.integrated.gpuAcceleration" = "on";

          # AI Agents
          "extensions.supportAgentsWindow" = {
            "ltmoerdani.opencode-copilot-chat" = true;
          };

          # Vim
          "vim.leader" = " ";
          "editor.cursorSurroundingLines" = 8; # scrolloff
          "vim.smartRelativeLine" = true;
          "vim.hlsearch" = true;
          "vim.highlightedyank.enable" = true;

          "vim.insertModeKeyBindings" = [
            {
              # jj to quickly exit insert mode
              before = [
                "j"
                "j"
              ];
              after = [ "<Esc>" ];
            }
          ];

          "vim.normalModeKeyBindings" = [
            {
              before = [
                "<leader>"
                "<leader>"
              ];
              commands = [ "workbench.action.showCommands" ];
            }
            {
              # Shift-K to show "hover" documentation
              before = [ "K" ];
              after = [
                "g"
                "h"
              ];
            }
            {
              before = [
                "g"
                "i"
              ];
              commands = [ "editor.action.goToImplementation" ];
            }
            {
              before = [
                "<leader>"
                "r"
                "n"
              ];
              commands = [ "editor.action.rename" ];
            }
            # 'QuickFix' code actions
            {
              before = [
                "g"
                "a"
              ];
              commands = [ "editor.action.quickFix" ];
            }
          ];
        };

        keybindings = [
          # Move up/down/left/right between views
          {
            command = "workbench.action.navigateUp";
            key = "ctrl+k";
          }
          {
            command = "workbench.action.navigateDown";
            key = "ctrl+j";
          }
          {
            command = "workbench.action.navigateLeft";
            key = "ctrl+h";
          }
          {
            command = "workbench.action.navigateRight";
            key = "ctrl+l";
          }

          # Move left/right through bottom-panel tabs when panel is focused
          {
            command = "workbench.action.previousPanelView";
            key = "ctrl+h";
            when = "panelFocus";
          }
          {
            command = "workbench.action.nextPanelView";
            key = "ctrl+l";
            when = "panelFocus";
          }
        ];

        extensions = with pkgs.vscode-extensions; [
          # General
          catppuccin.catppuccin-vsc
          vscodevim.vim
          github.codespaces # Using codespaces for CS50
          usernamehw.errorlens # Inline error messages

          # Languages
          bbenoist.nix # Nix language support
          ms-vscode.cpptools # C & C++ Support
          # ms-python.python # Python support # FIXME https://github.com/NixOS/nixpkgs/issues/298110
          bmalehorn.vscode-fish # Fish support
          waderyan.gitblame # Show blame info
          ms-vscode.live-server # Convenient HTTP live server
          davidanson.vscode-markdownlint # Markdown language support (preview is already builtin to vscode)
          bierner.emojisense # 😄 emoji completion
          bierner.markdown-emoji # Support :emoji: syntax in markdown

          # AI
          vscode-marketplace.ltmoerdani.opencode-copilot-chat # OpenCode Zen models in 'chat'
        ];
      };
    };
  };
}
