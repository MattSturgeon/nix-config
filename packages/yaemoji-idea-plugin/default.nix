{
  lib,
  fetchzip,
}:

fetchzip {
  pname = "yet-another-emoji-support";
  version = "1.1.4";

  # Unofficial fork build of upstream release-1.1.4 (commit c18afa0).
  url = "https://github.com/MattSturgeon/yet-another-emoji-support/releases/download/fork-release-1.1.4/yet-another-emoji-support-1.1.4.zip";
  hash = "sha256-Xum0FwMCWkQP/86PezQ62aGwUmRQlVV/olAS40BBu6A=";

  meta = {
    description = "Yet Another Emoji Support (JetBrains plugin)";
    homepage = "https://github.com/shiraji/yet-another-emoji-support";
    license = lib.licenses.asl20;
    platforms = lib.platforms.all;
    sourceProvenance = [ lib.sourceTypes.binaryBytecode ];
  };
}
