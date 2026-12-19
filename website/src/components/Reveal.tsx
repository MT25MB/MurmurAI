import { useEffect, useRef, useState, type ReactNode } from "react";

type Props = {
  children: ReactNode;
  /** Stagger in milliseconds, applied as a transition delay. */
  delay?: number;
  className?: string;
};

/** True only when the entrance animation can run safely. */
function motionAllowed(): boolean {
  if (typeof IntersectionObserver === "undefined") return false;
  if (typeof window === "undefined") return false;
  if (typeof window.matchMedia !== "function") return true;
  return !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Scroll-triggered entrance.
 *
 * Content is always rendered. Whether to hide-and-animate is decided on the
 * first render (not in an effect), so a section already in view never flashes
 * visible -> hidden -> visible. jsdom, older browsers and reduced-motion users
 * simply get the visible content.
 */
export default function Reveal({ children, delay = 0, className = "" }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [armed] = useState(motionAllowed);
  const [shown, setShown] = useState(false);

  useEffect(() => {
    if (!armed) return;
    const node = ref.current;
    if (!node) return;
    // threshold 0: any intersection reveals, so a section taller than the
    // viewport can never stay hidden waiting for a percentage of itself.
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setShown(true);
          observer.disconnect();
        }
      },
      { threshold: 0, rootMargin: "0px 0px -8% 0px" },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [armed]);

  return (
    <div
      ref={ref}
      className={`reveal ${shown ? "is-shown" : ""} ${className}`.trim()}
      data-armed={armed}
      style={delay ? { transitionDelay: `${delay}ms` } : undefined}
    >
      {children}
    </div>
  );
}
