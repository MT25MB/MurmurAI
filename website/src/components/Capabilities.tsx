import { useRef, useState } from "react";
import SectionHeading from "./SectionHeading";
import Spotlight from "./Spotlight";

type Workflow = {
  id: string;
  title: string;
  blurb: string;
  lines: { tone: "muted" | "blue" | "red" | "ink"; text: string }[];
};

const workflows: Workflow[] = [
  {
    id: "gui",
    title: "Hard-to-navigate apps",
    blurb:
      "Buttons get numbered boxes drawn on a screenshot. The model reads the number and clicks the spot. Works in Blender, DaVinci Resolve, and anywhere else the accessibility tree is thin.",
    lines: [
      { tone: "muted", text: "# goal: smooth the selected mesh in Blender" },
      { tone: "blue", text: "screen.capture() → 17 marked elements" },
      { tone: "ink", text: "VLM → { action: CLICK, element_id: 6 }" },
      { tone: "ink", text: "resolve 6 → (0.712, 0.384) → pyautogui.click" },
      { tone: "muted", text: "# hotkeys preferred over menu hunting" },
      { tone: "red", text: "hotkey('shift','a') → modifier applied ✓" },
    ],
  },
  {
    id: "install",
    title: "Installing software",
    blurb:
      "It looks for the app in winget, brew, flatpak, or apt. You see the exact command and approve it before anything runs. Then you watch the download climb.",
    lines: [
      { tone: "muted", text: "# user: install blender" },
      { tone: "blue", text: "detect → winget | brew | flatpak | snap | apt" },
      { tone: "ink", text: "winget search --name Blender" },
      { tone: "ink", text: "→ BlenderFoundation.Blender" },
      { tone: "red", text: "CONFIRMATION_REQUIRED → user approved" },
      { tone: "ink", text: "winget install --id … --silent  45% → 100%" },
    ],
  },
  {
    id: "privacy",
    title: "Nothing leaves your machine",
    blurb:
      "Models, transcripts, screenshots: all local. There's no cloud service to trust, nothing to sign up for, and no API key to paste in.",
    lines: [
      { tone: "muted", text: "# network egress audit" },
      { tone: "ink", text: "Ollama        127.0.0.1:11434  ✓ local" },
      { tone: "ink", text: "WebSocket     127.0.0.1:8765   ✓ local" },
      { tone: "ink", text: "faster-whisper  on-device CPU   ✓ local" },
      { tone: "ink", text: "Kokoro-82M      on-device TTS   ✓ local" },
      { tone: "red", text: "cloud APIs      0                ✓ none" },
    ],
  },
];

const toneClass: Record<Workflow["lines"][number]["tone"], string> = {
  muted: "text-muted",
  blue: "text-blue",
  red: "text-red",
  ink: "text-ink/85",
};

export default function Capabilities() {
  const [active, setActive] = useState(0);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const current = workflows[active];

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const next =
      e.key === "ArrowRight"
        ? (active + 1) % workflows.length
        : (active - 1 + workflows.length) % workflows.length;
    setActive(next);
    tabRefs.current[next]?.focus();
  };

  return (
    <section id="capabilities" className="mx-auto max-w-7xl px-5 py-24 sm:px-8">
      <SectionHeading
        index="02"
        eyebrow="Capabilities"
        title="Ask a question and get an answer. Or tell it to do the work."
        description="Three traces from a local run: finding your way around a canvas-heavy app, installing something after you approve it, and an audit showing nothing leaves your machine."
      />

      <div className="mt-12 grid gap-6 lg:grid-cols-[380px_1fr]">
        {/* Tab list */}
        <div role="tablist" aria-label="Capabilities" aria-orientation="vertical" className="flex min-w-0 flex-col gap-2">
          {workflows.map((w, i) => (
            <button
              key={w.id}
              ref={(el) => { tabRefs.current[i] = el; }}
              role="tab"
              id={`tab-${w.id}`}
              aria-selected={active === i}
              aria-controls={`panel-${w.id}`}
              tabIndex={active === i ? 0 : -1}
              onClick={() => setActive(i)}
              onKeyDown={onKeyDown}
              className="tab-button min-w-0"
            >
              <div className="flex w-full items-start gap-3">
                <span aria-hidden="true" className="mono-label mt-0.5 shrink-0 text-blue">
                  {String(i + 1).padStart(2, "0")}
                </span>
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-ink">{w.title}</p>
                  <p className="mt-1 text-xs leading-relaxed text-muted">{w.blurb}</p>
                </div>
              </div>
            </button>
          ))}
          <p aria-hidden="true" className="mono-label mt-1 px-1">
            ← → to switch
          </p>
        </div>

        {/* Panel */}
        <Spotlight className="min-w-0">
          <div
            role="tabpanel"
            id={`panel-${current.id}`}
            aria-labelledby={`tab-${current.id}`}
            className="panel min-w-0 overflow-hidden"
          >
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <div className="flex items-center gap-2">
                <span className="h-2 w-2 rounded-full bg-red" />
                <span className="mono-label text-ink">agent trace · {current.id}</span>
              </div>
              <span className="mono-label">stdout</span>
            </div>
            <div className="scanlines min-h-[300px] bg-obsidian/60 p-5 sm:p-7">
              <pre className="space-y-1.5 overflow-x-auto font-mono text-xs leading-relaxed sm:text-[13px]">
                {current.lines.map((l, i) => (
                  <div key={i} className={toneClass[l.tone]}>
                    <span className="mr-3 select-none text-border">{String(i + 1).padStart(2, "0")}</span>
                    {l.text}
                  </div>
                ))}
              </pre>
            </div>
            <div className="flex items-center justify-between border-t border-border px-4 py-2.5">
              <span className="mono-label">localhost only · no egress</span>
              <span className="mono-label text-blue">exit 0</span>
            </div>
          </div>
        </Spotlight>
      </div>
    </section>
  );
}
