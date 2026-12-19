import { describe, expect, it } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import CommandExplorer from "./CommandExplorer";

describe("CommandExplorer disclosure semantics", () => {
  it("associates each expand button with the panel it opens", async () => {
    const user = userEvent.setup();
    render(<CommandExplorer />);

    const button = screen.getByRole("button", { name: "open_application" });
    const controls = button.getAttribute("aria-controls");
    expect(controls).toBeTruthy();

    await user.click(button);
    const panel = document.getElementById(controls as string);
    expect(panel).not.toBeNull();
    expect(within(panel as HTMLElement).getByText(/Launch an application/i)).toBeInTheDocument();
  });
});
