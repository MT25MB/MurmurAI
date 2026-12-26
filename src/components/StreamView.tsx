import { useEffect, useRef, useState } from "react";
import { useMurmurSocket } from "../lib/websocket";

/**
 * Displays the live screen stream from the backend as an <img> fed by
 * base64 JPEG frames over WebSocket. Click-through is not needed here
 * because the HUD pill is app-region-drag and the stream image sits
 * behind the controls; the overlay annotations (rings) are handled by
 * CursorOverlay separately.
 *
 * Only rendered when the backend reports stream_status.enabled === true.
 */
export default function StreamView() {
  const { lastMessage, send } = useMurmurSocket();
  const [frameData, setFrameData] = useState<string | null>(null);
  const [streamActive, setStreamActive] = useState(false);
  const [fps, setFps] = useState(4);
  const [maxDim, setMaxDim] = useState(720);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    if (lastMessage?.type === "stream_frame") {
      setFrameData(lastMessage.data);
    }
    if (lastMessage?.type === "stream_status") {
      setStreamActive(!!lastMessage.enabled);
      setFps(lastMessage.target_fps ?? 4);
      setMaxDim(lastMessage.max_dim ?? 720);
    }
  }, [lastMessage]);

  // When the stream stops, clear the frame so the HUD doesn't show a stale image.
  useEffect(() => {
    if (!streamActive) setFrameData(null);
  }, [streamActive]);

  // Stop the stream when this component unmounts so we don't keep capturing.
  useEffect(() => {
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
      if (streamActive) {
        void send({ type: "stream_stop" });
      }
    };
  }, [streamActive, send]);

  if (!streamActive) return null;

  return (
    <div
      className="fixed inset-0 z-[9995] pointer-events-none overflow-hidden"
      aria-hidden="true"
    >
      <img
        ref={imgRef}
        src={frameData ? `data:image/jpeg;base64,${frameData}` : ""}
        alt="Live screen stream"
        className="absolute inset-0 w-full h-full object-cover opacity-40 grayscale-[30%]"
      />
      <div className="absolute top-4 right-4 flex flex-col gap-1 pointer-events-none z-[9996]">
        <span className="text-[10px] font-bold text-blue bg-obsidian/80 backdrop-blur px-2 py-0.5 rounded border border-blue/40">
          LIVE STREAM
        </span>
        <span className="text-[10px] text-muted bg-obsidian/60 px-1.5 py-0.5 rounded border border-border/30">
          {fps} fps · {maxDim} px
        </span>
      </div>
    </div>
  );
}
