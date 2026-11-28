# Homebrew Cask template for Murmur AI (Apple Silicon).
# Placeholders are filled by scripts/sync_packaging.py on every release.
cask "murmur-ai" do
  version "1.2.82"
  sha256 "33EE40C584E52F3F5B08568DF90511A0D68B6D248CB241603AA84B6FE21FEFDC"

  url "https://github.com/MT25MB/MurmurAI/releases/download/v1.2.82/Murmur.AI_1.2.82_aarch64.dmg"
  name "Murmur AI"
  desc "100% local voice-controlled desktop agent"
  homepage "https://MT25MB.github.io/MurmurAI/"

  app "Murmur AI.app"
  # No zap: user data and local model weights must survive uninstall unless
  # the user explicitly opts in via clear_data_on_uninstall.
end
