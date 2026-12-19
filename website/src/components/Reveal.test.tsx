import { afterEach, describe, expect, it, vi } from "vitest";
import { act, render, screen } from "@testing-library/react";
import Reveal from "./Reveal";

class FakeObserver {
  static instances: FakeObserver[] = [];
  callback: IntersectionObserverCallback;
  options: IntersectionObserverInit | undefined;
  observed: Element[] = [];
  constructor(callback: IntersectionObserverCallback, options?: IntersectionObserverInit) {
    this.callback = callback;
    this.options = options;
    FakeObserver.instances.push(this);
  }
  observe(element: Element) { this.observed.push(element); }
  unobserve() {}
  disconnect() { this.observed = []; }
  takeRecords() { return []; }
  trigger(isIntersecting: boolean) {
    this.callback(
      [{ isIntersecting } as IntersectionObserverEntry],
      this as unknown as IntersectionObserver,
    );
  }
}

afterEach(() => {
  vi.unstubAllGlobals();
  FakeObserver.instances = [];
});

describe("Reveal", () => {
  it("renders children and stays visible when IntersectionObserver is unavailable", () => {
    render(<Reveal>Always readable</Reveal>);
    expect(screen.getByText("Always readable")).toBeInTheDocument();
    // jsdom has no IntersectionObserver: nothing may be hidden.
    expect(document.querySelector(".reveal")).toHaveAttribute("data-armed", "false");
  });

  it("arms synchronously (no flash) and reveals on intersection", () => {
    vi.stubGlobal("IntersectionObserver", FakeObserver);
    render(<Reveal>Reveal me</Reveal>);

    // Armed on the very first render, not after an effect: a section already
    // in view must never flash visible -> hidden -> visible.
    const wrapper = document.querySelector(".reveal");
    expect(wrapper).toHaveAttribute("data-armed", "true");
    expect(wrapper).not.toHaveClass("is-shown");

    act(() => FakeObserver.instances[0].trigger(true));
    expect(wrapper).toHaveClass("is-shown");
  });

  it("uses a threshold of 0 so tall sections always reveal", () => {
    vi.stubGlobal("IntersectionObserver", FakeObserver);
    render(<Reveal>Tall section</Reveal>);
    expect(FakeObserver.instances[0].options?.threshold).toBe(0);
  });

  it("respects reduced motion by staying visible", () => {
    vi.stubGlobal("IntersectionObserver", FakeObserver);
    vi.stubGlobal(
      "matchMedia",
      vi.fn().mockReturnValue({ matches: true } as MediaQueryList),
    );
    render(<Reveal>Reduced</Reveal>);
    expect(document.querySelector(".reveal")).toHaveAttribute("data-armed", "false");
  });
});
