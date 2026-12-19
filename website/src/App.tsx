import Nav from "./components/Nav";
import HudPreview from "./components/HudPreview";
import DownloadButton from "./components/DownloadButton";
import Capabilities from "./components/Capabilities";
import QuickStart from "./components/QuickStart";
import Footer from "./components/Footer";
import HardwareRequirements from "./components/HardwareRequirements";
import CommandExplorer from "./components/CommandExplorer";
import Reveal from "./components/Reveal";
import { generatedReference } from "./data/generatedReference";

const toolCount = generatedReference.categories.reduce(
  (total, category) => total + category.tools.length,
  0,
);

const stack = [
  "Ollama",
  "faster-whisper",
  "Kokoro TTS",
  "PyAutoGUI",
  "Playwright",
  "Tauri v2",
  "React 19",
];

const stats = [
  ["100%", "local inference"],
  ["0", "cloud calls"],
  [String(toolCount), "voice tools"],
  ["3", "operating systems"],
];

export default function App() {
  return (
    <div id="top" className="min-h-screen bg-obsidian text-ink">
      <Nav />

      <main>
        {/* ── HERO ─────────────────────────────────────────────── */}
        <section className="relative overflow-hidden border-b border-border">
          <div aria-hidden="true" className="grid-backdrop absolute inset-0" />
          <div aria-hidden="true" className="glow-orb absolute -top-24 right-[-10%] h-[420px] w-[520px]" />

          <div className="relative mx-auto grid max-w-7xl items-center gap-14 px-5 pb-16 pt-20 sm:px-8 lg:grid-cols-[1.05fr_0.95fr] lg:gap-10 lg:pb-20 lg:pt-28">
            <div className="min-w-0">
              <p className="rise eyebrow mb-8">
                <span className="pulse-dot h-1.5 w-1.5 rounded-full bg-blue text-blue" aria-hidden="true" />
                Local voice agent
                <span aria-hidden="true" className="h-px w-6 bg-border" />
                MIT licensed
              </p>

              <img
                src="/MurmurAI/logo-blue.png"
                alt="Murmur AI logo"
                className="rise mb-8 h-16 w-16 object-contain sm:h-20 sm:w-20"
              />

              <h1 className="rise delay-1 mt-2 max-w-2xl text-balance text-4xl font-semibold leading-[1.02] tracking-[-0.04em] text-ink sm:text-5xl lg:text-[4rem]">
                Control your computer with your voice.{" "}
                <span className="text-gradient mt-1 block">Nothing leaves your machine.</span>
              </h1>

              <p className="rise delay-2 mt-6 max-w-xl text-base leading-relaxed text-muted">
                Murmur AI is an open-source assistant that listens, then does the thing
                you asked: opens apps, clicks around Blender, reads a dialog out loud.
                Every model runs on your computer, so your files and your voice stay
                where they are. No subscription, no account, no cloud.
              </p>

              <p className="rise delay-2 mt-5 label-text">
                MIT licensed · Windows, macOS and Linux · Local models, no API key.
              </p>

              <div className="rise delay-3 mt-9 flex flex-wrap items-start gap-3">
                <div id="download" className="scroll-mt-24">
                  <DownloadButton />
                </div>
                <a href="#commands" className="btn-secondary">
                  Browse commands
                </a>
              </div>

              <dl className="rise delay-3 mt-10 grid max-w-lg grid-cols-2 gap-x-6 gap-y-4 border-t border-border pt-6 sm:grid-cols-4">
                {stats.map(([value, label]) => (
                  <div key={label}>
                    <dt className="sr-only">{label}</dt>
                    <dd className="font-mono text-lg font-semibold text-ink tabular-nums">{value}</dd>
                    <dd aria-hidden="true" className="mono-label mt-0.5 normal-case tracking-normal">{label}</dd>
                  </div>
                ))}
              </dl>
            </div>

            <div className="rise delay-2 flex min-w-0 justify-center lg:justify-end">
              <HudPreview />
            </div>
          </div>

          {/* Stack marquee: decorative repeat, read once by assistive tech. */}
          <div className="relative border-t border-border/70">
            <div className="marquee py-3">
              <div className="marquee-track">
                <ul className="flex items-center gap-8 px-4">
                  {stack.map((name) => (
                    <li key={name} className="mono-label whitespace-nowrap text-muted/80">{name}</li>
                  ))}
                </ul>
                <div aria-hidden="true" className="flex items-center gap-8 px-4">
                  {stack.map((name) => (
                    <span key={name} className="mono-label whitespace-nowrap text-muted/80">{name}</span>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* ── HARDWARE ─────────────────────────────────────────── */}
        <Reveal>
          <HardwareRequirements />
        </Reveal>

        {/* ── CAPABILITIES ─────────────────────────────────────── */}
        <Reveal>
          <Capabilities />
        </Reveal>

        {/* ── COMMAND EXPLORER ─────────────────────────────────── */}
        <Reveal>
          <CommandExplorer />
        </Reveal>

        {/* ── QUICK START / DOCS ───────────────────────────────── */}
        <Reveal>
          <QuickStart />
        </Reveal>
      </main>

      <Footer />
    </div>
  );
}
