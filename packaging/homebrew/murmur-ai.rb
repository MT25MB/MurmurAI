# Homebrew Cask template for Murmur AI (Apple Silicon).
# Placeholders are filled by scripts/sync_packaging.py on every release.
cask "murmur-ai" do
  version "1.2.88"
  sha256 "B3CA58B99AE8D4F10E74A947A5257D3D8F15FAEC6E794BF45F461CEF1F60C96B"

  url "https://github.com/MT25MB/MurmurAI/releases/download/v1.2.88/Murmur.AI_1.2.88_aarch64.dmg"
  name "Murmur AI"
  desc "100% local voice-controlled desktop agent"
  homepage "https://MT25MB.github.io/MurmurAI/"

  app "Murmur AI.app"
  # No zap: user data and local model weights must survive uninstall unless
  # the user explicitly opts in via clear_data_on_uninstall.
end
