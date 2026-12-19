import { describe, expect, it } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import Spotlight from "./Spotlight";

describe("Spotlight", () => {
  it("renders children and tracks the pointer in CSS custom properties", () => {
    render(
      <Spotlight className="card">
        <p>Sheen</p>
      </Spotlight>,
    );
    expect(screen.getByText("Sheen")).toBeInTheDocument();

    const card = document.querySelector(".spotlight") as HTMLElement;
    // jsdom has no PointerEvent; a MouseEvent named pointermove still reaches
    // React's onPointerMove handler with clientX/clientY intact.
    fireEvent(card, new MouseEvent("pointermove", { bubbles: true, clientX: 32, clientY: 48 }));
    // jsdom rects are all zero, so the offsets equal the client coordinates.
    expect(card.style.getPropertyValue("--mx")).toBe("32px");
    expect(card.style.getPropertyValue("--my")).toBe("48px");
  });
});
