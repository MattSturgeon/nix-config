let
  instructions = ../../AGENTS_GLOBAL.md;
in
{
  xdg.configFile."opencode/AGENTS.md".source = instructions;

  home.file = {
    ".claude/CLAUDE.md".source = instructions;
    ".codex/AGENTS.md".source = instructions;
    ".copilot/copilot-instructions.md".source = instructions;
  };
}
