import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import SectionHeading from "./SectionHeading";

describe("SectionHeading", () => {
  it("renders an indexed eyebrow, heading and optional description", () => {
    render(
      <SectionHeading
        index="07"
        eyebrow="Audit"
        title="Everything checked"
        description="Each section names its own evidence."
      />,
    );
    expect(screen.getByRole("heading", { level: 2, name: "Everything checked" })).toBeInTheDocument();
    expect(screen.getByText("07")).toBeInTheDocument();
    expect(screen.getByText(/audit/i)).toBeInTheDocument();
    expect(screen.getByText("Each section names its own evidence.")).toBeInTheDocument();
  });

  it("omits the description when none is given", () => {
    const { container } = render(<SectionHeading index="01" eyebrow="Bare" title="Only a title" />);
    expect(container.querySelectorAll("p")).toHaveLength(1);
  });
});
