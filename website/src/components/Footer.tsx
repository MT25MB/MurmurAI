import { REPO_URL } from "../config";

const columns = [
  {
    title: "Product",
    links: [
      ["Hardware", "#hardware"],
      ["Capabilities", "#capabilities"],
      ["Commands", "#commands"],
      ["Quick start", "#quickstart"],
    ],
  },
  {
    title: "Resources",
    links: [
      ["README", `${REPO_URL}#readme`],
      ["AGENTS.md", `${REPO_URL}/blob/main/AGENTS.md`],
      ["Contributing", `${REPO_URL}/blob/main/CONTRIBUTING.md`],
      ["Releases", `${REPO_URL}/releases`],
      ["Issues", `${REPO_URL}/issues`],
    ],
  },
  {
    title: "Legal",
    links: [
      ["MIT License", `${REPO_URL}/blob/main/LICENSE`],
      ["Source code", REPO_URL],
    ],
  },
] as const;

export default function Footer() {
  return (
    <footer className="border-t border-border">
      <div className="mx-auto max-w-7xl px-5 py-14 sm:px-8">
        <div className="grid gap-10 md:grid-cols-[1.4fr_repeat(3,1fr)]">
          <div>
            <div className="flex items-center gap-3">
              <img src="/MurmurAI/logo-blue.png" alt="" aria-hidden="true" className="h-9 w-9 object-contain" />
              <span className="text-sm font-semibold tracking-tight text-ink">
                MURMUR<span className="text-blue">/AI</span>
              </span>
            </div>
            <p className="label-text mt-4 max-w-xs">
              A voice-controlled desktop agent that runs entirely on your machine.
              100% local, $0 forever.
            </p>
          </div>

          {columns.map((column) => (
            <nav key={column.title} aria-label={column.title}>
              <p className="mono-label">{column.title}</p>
              <ul className="mt-2 flex flex-col">
                {column.links.map(([label, href]) => (
                  <li key={label}>
                    <a
                      href={href}
                      className="footer-link"
                      {...(href.startsWith("http") ? { target: "_blank", rel: "noreferrer" } : {})}
                    >
                      {label}
                    </a>
                  </li>
                ))}
              </ul>
            </nav>
          ))}
        </div>

        <div className="mt-12 flex flex-col items-start justify-between gap-4 border-t border-border pt-6 sm:flex-row sm:items-center">
          <p className="mono-label">© 2026 Murmur AI · MIT licensed · built locally</p>
          <a href="#top" className="footer-link">
            Back to top ↑
          </a>
        </div>
      </div>
    </footer>
  );
}
