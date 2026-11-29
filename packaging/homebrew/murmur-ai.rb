# Homebrew Cask template for Murmur AI (Apple Silicon).
# Placeholders are filled by scripts/sync_packaging.py on every release.
cask "murmur-ai" do
  version "1.2.85"
  sha256 "79AF79F9B904CEF001C34A12435B2C2A4442FA6E5CC6F7B5F563538FFAA8FF7D"

  url "https://github.com/MT25MB/MurmurAI/releases/download/v1.2.85/Murmur.AI_1.2.84_aarch64.dmg"
  name "Murmur AI"
  desc "100% local voice-controlled desktop agent"
  homepage "https://MT25MB.github.io/MurmurAI/"

  app "Murmur AI.app"
  # No zap: user data and local model weights must survive uninstall unless
  # the user explicitly opts in via clear_data_on_uninstall.
end
