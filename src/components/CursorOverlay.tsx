import { useEffect, useRef, useState } from "react";
import { useMurmurSocket, type ServerMessage } from "../lib/websocket";

interface Marker {
  x: number;
  y: number;
  kind: string;
}

interface Annotation {
  id: number;
  kind: string;
  x: number;
  y: number;
  w: number;
  h: number;
  text?: string;
  color: string;
}

const MARKER_TTL_MS = 1400;
const ANNOTATION_TTL_MS = 10000;
const MAX_ANNOTATIONS = 3;

function colorFor(token?: string): string {
  return token === "red" ? "var(--color-red)" : "var(--color-blue)";
}

/**
 * Click-through, always-on-top overlay. It reacts to real events emitted by the
 * backend: a cursor marker immediately before an automated click or drag, and
 * guidance annotations (rings + callouts) used by the "show me where" mode.
 * Messages are consumed through the shared `useMurmurSocket` hook, so the
 * overlay never opens its own duplicate WebSocket.
 */
export default function CursorOverlay() {
  const [marker, setMarker] = useState<Marker | null>(null);
  const [annotations, setAnnotations] = useState<Annotation[]>([]);
  const markerTimer = useRef<number | undefined>(undefined);
  const annotationTimers = useRef<number[]>([]);
  const nextId = useRef(0);
  const { lastMessage } = useMurmurSocket();

  // Browser dev mode: skip the Tauri window sizing; the overlay still works
  // inside the viewport.
  useEffect(() => {
    let disposed = false;

    (async () => {
      try {
        const [{ getCurrentWindow }, { LogicalSize, LogicalPosition }] = await Promise.all([
          import("@tauri-apps/api/window"),
          import("@tauri-apps/api/dpi"),
        ]);
        const win = getCurrentWindow();
        // Click-through so the overlay never blocks the app underneath it.
        await win.setIgnoreCursorEvents(true);
        await win.setSize(new LogicalSize(window.screen.width, window.screen.height));
        await win.setPosition(new LogicalPosition(0, 0));
      } catch {
        // Browser dev mode: the overlay still works inside the viewport.
      }

      if (disposed) return;
    })();

    return () => {
      disposed = true;
    };
  }, []);

  // React to cursor markers and annotations from the shared socket stream.
  useEffect(() => {
    if (!lastMessage) return;
    const msg: ServerMessage = lastMessage;
    const scale = window.devicePixelRatio || 1;

    if (msg.type === "cursor") {
      setMarker({ x: msg.x / scale, y: msg.y / scale, kind: msg.kind ?? "click" });
      window.clearTimeout(markerTimer.current);
      markerTimer.current = window.setTimeout(() => setMarker(null), MARKER_TTL_MS);
      return;
    }

    if (msg.type === "annotation") {
      if (msg.kind === "clear") {
        setAnnotations([]);
        annotationTimers.current.forEach((timer) => window.clearTimeout(timer));
        annotationTimers.current = [];
        return;
      }
      const id = nextId.current++;
      const annotation: Annotation = {
        id,
        kind: msg.kind,
        x: msg.x / scale,
        y: msg.y / scale,
        w: Math.max(24, (msg.w ?? 48) / scale),
        h: Math.max(24, (msg.h ?? 48) / scale),
        text: msg.text,
        color: msg.color ?? "blue",
      };
      setAnnotations((current) => [...current.slice(-(MAX_ANNOTATIONS - 1)), annotation]);
      const timer = window.setTimeout(() => {
        setAnnotations((current) => current.filter((item) => item.id !== id));
        annotationTimers.current = annotationTimers.current.filter((value) => value !== timer);
      }, ANNOTATION_TTL_MS);
      annotationTimers.current.push(timer);
    }
  }, [lastMessage]);

  // Clear transient overlays when the overlay unmounts.
  useEffect(() => {
    return () => {
      window.clearTimeout(markerTimer.current);
      annotationTimers.current.forEach((timer) => window.clearTimeout(timer));
      annotationTimers.current = [];
    };
  }, []);

  return (
    <>
      {marker ? (
        <div
          aria-hidden="true"
          className="pointer-events-none fixed z-[9999] h-10 w-10 -translate-x-1/2 -translate-y-1/2"
          style={{ left: marker.x, top: marker.y, borderColor: colorFor(marker.kind === "drag" ? "red" : "blue") }}
        >
          <div
            className="absolute inset-0 animate-ping rounded-full border-2 opacity-70"
            style={{ borderColor: colorFor(marker.kind === "drag" ? "red" : "blue") }}
          />
          <div
            className="absolute inset-[6px] rounded-full border-2"
            style={{
              borderColor: colorFor(marker.kind === "drag" ? "red" : "blue"),
              background: "color-mix(in srgb, var(--color-blue) 15%, transparent)",
            }}
          />
        </div>
      ) : null}

      {annotations.length > 0 ? (
        <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-[9998]">
          {annotations.map((annotation) => (
            <div key={annotation.id} data-annotation={annotation.kind}>
              <div
                className="absolute -translate-x-1/2 -translate-y-1/2 rounded-full border-2"
                style={{
                  left: annotation.x,
                  top: annotation.y,
                  width: annotation.w,
                  height: annotation.h,
                  borderColor: colorFor(annotation.color),
                  background: `color-mix(in srgb, ${colorFor(annotation.color)} 8%, transparent)`,
                }}
              >
                <div
                  className="absolute inset-0 animate-ping rounded-full border-2 opacity-40"
                  style={{ borderColor: colorFor(annotation.color) }}
                />
              </div>
              {annotation.text ? (
                <div
                  className="absolute max-w-[260px] rounded-lg border border-border bg-surface px-3 py-2 text-xs font-medium text-ink shadow-xl"
                  style={{
                    left: Math.max(8, Math.min(annotation.x + annotation.w / 2 + 10, window.innerWidth - 270)),
                    top: Math.max(8, annotation.y - annotation.h / 2 - 6),
                  }}
                >
                  {annotation.text}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
    </>
  );
}
