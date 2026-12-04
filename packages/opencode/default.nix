{
  opencode,
}:
opencode.overrideAttrs (
  finalAttrs: prevAttrs: {
    patches = prevAttrs.patches or [ ] ++ [
      # GitHub Copilot free tier changed how it tags 'auto' models, breaking OpenCode's discovery.
      # For now, vendor a fix from https://github.com/anomalyco/opencode/pull/65965
      ./copilot-free-auto.patch
    ];
  }
)
