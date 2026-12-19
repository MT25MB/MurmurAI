import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "vitest-axe";
import Nav from "./Nav";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Nav", () => {
  it("renders every section link and the GitHub action", () => {
    render(<Nav />);
    for (const label of ["Hardware", "Capabilities", "Commands", "Quick start", "Docs"]) {
      expect(screen.getAllByRole("link", { name: label }).length).toBeGreaterThan(0);
    }
    expect(screen.getByRole("link", { name: /GitHub|Star on GitHub/i })).toHaveAttribute(
      "href",
      "https://github.com/MT25MB/MurmurAI",
    );
  });

  it("toggles the mobile menu and closes it on Escape with focus restored", async () => {
    const user = userEvent.setup();
    render(<Nav />);

    const toggle = screen.getByRole("button", { name: "Open menu" });
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "Close menu" })).toBe(toggle);

    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.getByRole("button", { name: "Open menu" })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Open menu" }));
  });

  it("has no detectable WCAG axe violations", async () => {
    const { container } = render(<Nav />);
    expect(await axe(container)).toHaveNoViolations();
  });
});
