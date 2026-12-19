import { useMemo, useState } from "react";
import {
  generatedReference,
  type VoiceTool,
} from "../data/generatedReference";
import SectionHeading from "./SectionHeading";
import Spotlight from "./Spotlight";

const { categories, skills, pronunciations, settingPhrases } = generatedReference;

/**
 * Interactive, accessible command and skill explorer fed by generated data.
 * Filter with the search field, pick a category, then expand a tool to see
 * example phrases. Everything is plain text so screen readers work normally.
 */
export default function CommandExplorer() {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState(categories[0]?.category ?? "");
  const [open, setOpen] = useState<string | null>(null);

  const visibleTools = useMemo(() => {
    const active = categories.find((group) => group.category === category);
    const source = active ? active.tools : [];
    const needle = query.trim().toLowerCase();
    if (!needle) return source;
    return source.filter((tool: VoiceTool) =>
      [tool.name, tool.description, ...tool.examples]
        .join(" ")
        .toLowerCase()
        .includes(needle),
    );
  }, [category, query]);

  const totalTools = categories.reduce((sum, group) => sum + group.tools.length, 0);

  return (
    <section id="commands" className="border-y border-border bg-surface/40 px-5 py-20 sm:px-8">
      <div className="mx-auto max-w-7xl">
        <SectionHeading
          index="03"
          eyebrow="Commands"
          title="Every command, in plain English"
          description={`${totalTools} tools, ${skills.length} app skills and ${pronunciations.length} pronunciation defaults. Search or browse. The list is generated from the exact release you're installing, so it can't drift from what the app actually does.`}
        />

        <div className="mt-6 flex flex-wrap gap-2">
          {[
            [String(totalTools), "tools"],
            [String(skills.length), "app skills"],
            [String(pronunciations.length), "pronunciations"],
            ["0", "cloud calls"],
          ].map(([value, label]) => (
            <span
              key={label}
              className="inline-flex items-baseline gap-1.5 rounded-full border border-border bg-obsidian px-3 py-1"
            >
              <span className="font-mono text-xs font-semibold text-blue tabular-nums">{value}</span>
              <span className="text-[11px] text-muted">{label}</span>
            </span>
          ))}
        </div>

        <div className="mt-10 grid gap-6 lg:grid-cols-[300px_1fr]">
          <div className="space-y-4 lg:sticky lg:top-24 lg:self-start">
            <div>
              <label htmlFor="command-search" className="block text-xs font-medium text-ink">
                Search commands
              </label>
              <input
                id="command-search"
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Try 'clipboard' or 'diagnostics'"
                className="mt-1 w-full rounded-md border border-border bg-obsidian px-3 py-2 text-sm text-ink placeholder:text-muted/70 focus-visible:border-blue"
              />
            </div>
            <nav aria-label="Command categories" className="flex flex-col gap-1">
              {categories.map((group) => (
                <button
                  key={group.category}
                  type="button"
                  aria-pressed={group.category === category}
                  onClick={() => { setCategory(group.category); setOpen(null); }}
                  className={`flex items-center justify-between gap-2 rounded-md border px-3 py-2 text-left text-sm transition-colors ${
                    group.category === category
                      ? "border-blue bg-blue-deep/20 text-ink"
                      : "border-border bg-surface text-muted hover:border-blue"
                  }`}
                >
                  <span className="min-w-0 truncate">{group.category}</span>
                  <span aria-hidden="true" className="mono-label shrink-0">{group.tools.length}</span>
                </button>
              ))}
            </nav>
          </div>

          <div className="min-w-0">
            <p role="status" aria-live="polite" className="mb-3 text-xs text-muted">
              {visibleTools.length} command{visibleTools.length === 1 ? "" : "s"} in {category}
            </p>
            {visibleTools.length === 0 ? (
              <p className="rounded-lg border border-border bg-obsidian p-5 text-sm text-muted">
                No commands match that search. Try a different word.
              </p>
            ) : (
              <ul className="space-y-2">
                {visibleTools.map((tool) => {
                  const expanded = open === tool.name;
                  const detailsId = `command-details-${tool.name}`;
                  return (
                    <li key={tool.name} className="rounded-lg border border-border bg-obsidian transition-colors hover:border-muted/50">
                      <button
                        type="button"
                        aria-expanded={expanded}
                        aria-controls={detailsId}
                        onClick={() => setOpen(expanded ? null : tool.name)}
                        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left"
                      >
                        <span className="min-w-0 truncate font-mono text-sm text-blue">{tool.name}</span>
                        <span aria-hidden="true" className="flex shrink-0 items-center gap-3">
                          <span className="mono-label hidden sm:inline">
                            {tool.parameters.length > 0
                              ? `${tool.parameters.length} param${tool.parameters.length === 1 ? "" : "s"}`
                              : "no params"}
                          </span>
                          <span className="text-muted">{expanded ? "−" : "+"}</span>
                        </span>
                      </button>
                      <div
                        id={detailsId}
                        hidden={!expanded}
                        className="border-t border-border px-4 py-3"
                      >
                        <p className="text-sm leading-relaxed text-ink/90">{tool.description}</p>
                        {tool.parameters.length > 0 ? (
                          <div className="mt-3 flex flex-wrap gap-1.5">
                            {tool.parameters.map((parameter) => (
                              <span key={parameter} className="rounded border border-border px-2 py-0.5 font-mono text-[11px] text-muted">
                                {parameter}
                              </span>
                            ))}
                          </div>
                        ) : null}
                        <p className="mt-3 text-xs font-semibold text-muted">Say it like this</p>
                        <ul className="mt-1 space-y-1">
                          {tool.examples.map((example) => (
                            <li key={example} className="text-sm text-ink">“{example}”</li>
                          ))}
                        </ul>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        </div>

        <div className="mt-12 grid gap-6 md:grid-cols-2">
          <Spotlight className="rounded-lg border border-border bg-obsidian p-5">
            <h3 className="text-lg font-semibold text-ink">Built-in app skills</h3>
            <p className="mt-1 text-xs text-muted">Hotkeys and terminology only. Nothing here is executable code.</p>
            <ul className="mt-4 space-y-4">
              {skills.map((skill) => (
                <li key={skill.id}>
                  <p className="text-sm font-semibold text-ink">{skill.appName}</p>
                  <ul className="mt-1 space-y-1">
                    {Object.entries(skill.hotkeys).slice(0, 5).map(([action, keys]) => (
                      <li key={action} className="text-xs text-muted">
                        {action}: <span className="font-mono text-ink/90">{keys}</span>
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
          </Spotlight>
          <Spotlight className="rounded-lg border border-border bg-obsidian p-5">
            <h3 className="text-lg font-semibold text-ink">Voice shortcuts that run locally</h3>
            <p className="mt-1 text-xs text-muted">
              Matched before the model, so these work even when Ollama is offline.
            </p>
            <ul className="mt-4 space-y-2">
              {settingPhrases.map((group) => (
                <li key={group.group}>
                  <p className="text-xs font-semibold text-blue">{group.group}</p>
                  <p className="text-sm text-ink/90">{group.phrases.join(" · ")}</p>
                </li>
              ))}
            </ul>
          </Spotlight>
        </div>
      </div>
    </section>
  );
}
