import type { PointerEvent, ReactNode } from "react";

type Props = {
  children: ReactNode;
  className?: string;
};

/**
 * Card wrapper with a pointer-tracked radial highlight.
 *
 * Writes two CSS custom properties on pointer move and lets the pseudo-element
 * paint the gradient, so there is no React re-render and no layout work: the
 * interaction stays at 60fps even on low-end machines.
 */
export default function Spotlight({ children, className = "" }: Props) {
  const track = (event: PointerEvent<HTMLDivElement>) => {
    const element = event.currentTarget;
    const rect = element.getBoundingClientRect();
    element.style.setProperty("--mx", `${event.clientX - rect.left}px`);
    element.style.setProperty("--my", `${event.clientY - rect.top}px`);
  };

  return (
    <div className={`spotlight ${className}`} onPointerMove={track}>
      {children}
    </div>
  );
}
