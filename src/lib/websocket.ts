/**
 * Typed WebSocket control-plane client for the Murmur AI backend sidecar.
 * Protocol models mirror `backend/agent/state.py`.
 *
 * One connection per URL is shared between every subscriber — both the React
 * `useMurmurSocket` hook and the plain-API `subscribeSocket` — reference
 * counted so the socket opens once even when several consumers need it (for
 * example HudPill + StreamView, or an onboarding model pull), and closes when
 * the last subscriber detaches. This prevents duplicate connections to the
 * local sidecar.
 */

import { useCallback, useEffect, useState } from "react";

export const WS_URL = "ws://127.0.0.1:8765/ws";

export type ConnectionStatus = "connecting" | "connected" | "disconnected" | "error";

/** Messages the HUD may send to the backend. */
export type ClientMessage =
  | { type: "ping" }
  | { type: "state" }
  | { type: "text_input"; text: string }
  | { type: "audio_chunk"; data: string }
  | { type: "confirm"; request_id: string; approved: boolean }
  | { type: "guidance_response"; request_id: string; text: string }
  | { type: "abort_automation"; text?: string }
  | { type: "set_listening_mode"; mode: "active" | "sleep" }
  | { type: "set_muted"; muted: boolean }
  | { type: "update_available"; version?: string; notes?: string }
  | { type: "update_confirm"; request_id: string; approved: boolean }
  | { type: "update_status"; detail?: string }
  | { type: "permission_status"; permissions?: unknown }
  | { type: "be_quiet" }
  | { type: "cue"; text: string }
  | { type: "describe_screen"; focus?: string }
  | { type: "run_diagnostics" }
  | { type: "stream_start"; enabled?: boolean; target_fps?: number; max_dim?: number }
  | { type: "stream_stop" }
  | { type: "stream_config"; target_fps?: number; max_dim?: number };

/**
 * Anything the frontend may send over a shared connection: typed control-plane
 * `ClientMessage`s plus the minimal `{model}` frame the pull-model endpoint
 * expects (it is not part of the versioned /ws protocol).
 */
export type OutboundMessage = ClientMessage | { model: string };

/** Messages the backend may send to the HUD. */
export type ServerMessage =
  | { type: "pong"; ts: number }
  | { type: "state"; status: string; uptime_s: number; amplitude?: number }
  | { type: "text_output"; text: string }
  | { type: "audio_ack"; chunks: number }
  | {
      type: "confirmation_required";
      request_id: string;
      description: string;
      command: string;
    }
  | { type: "guidance_required"; request_id: string; text: string }
  | { type: "automation_stopped"; text: string }
  | { type: "progress"; text: string; percent?: number }
  | {
      type: "pull_progress";
      model: string;
      text: string;
      percent: number;
      detail: string;
    }
  | { type: "pull_complete"; model: string; text: string }
  | { type: "error"; detail: string }
  | { type: "info"; text: string }
  | {
      type: "update_available";
      request_id: string;
      version: string;
      notes: string;
      text: string;
    }
  | { type: "update_install"; request_id: string; version: string; text: string }
  | { type: "update_check_request"; text: string }
  | { type: "transcript"; text: string; role?: "user" | "assistant" | "system" }
  | { type: "activity"; text: string }
  | { type: "cursor"; x: number; y: number; kind?: string }
  | {
      type: "annotation";
      kind: string;
      x: number;
      y: number;
      w?: number;
      h?: number;
      text?: string;
      color?: string;
    }
  | { type: "autostart"; enabled: boolean }
  | { type: "stream_frame"; data: string; width: number; height: number; ts: number }
  | { type: "stream_status"; enabled: boolean; target_fps: number; max_dim: number };

export interface MurmurSocket {
  status: ConnectionStatus;
  lastMessage: ServerMessage | null;
  send: (message: ClientMessage) => void;
}

/** Plain-API socket subscription handlers for non-hook consumers. */
export interface SocketHandlers {
  onMessage?: (message: ServerMessage) => void;
  onStatus?: (status: ConnectionStatus) => void;
  onOpen?: () => void;
}

/**
 * A single shared WebSocket connection for one URL, with subscriber
 * reference-counting and fan-out to every listener using it.
 */
interface SharedConnection {
  ws: WebSocket;
  subscribers: number;
  messageListeners: Set<(message: ServerMessage) => void>;
  statusListeners: Set<(status: ConnectionStatus) => void>;
  queue: OutboundMessage[];
  reconnectTimeout: ReturnType<typeof setTimeout> | null;
  attempts: number;
  closed: boolean;
}

const connections = new Map<string, SharedConnection>();

function broadcast<T>(listeners: Set<(value: T) => void>, value: T) {
  for (const listener of Array.from(listeners)) {
    listener(value);
  }
}

function statusOf(ws: WebSocket): ConnectionStatus {
  if (ws.readyState === WebSocket.OPEN) return "connected";
  if (ws.readyState === WebSocket.CONNECTING) return "connecting";
  return "disconnected";
}

function createConnection(url: string): SharedConnection {
  const conn: SharedConnection = {
    ws: new WebSocket(url),
    subscribers: 0,
    messageListeners: new Set(),
    statusListeners: new Set(),
    queue: [],
    reconnectTimeout: null,
    attempts: 0,
    closed: false,
  };

  function setStatus(status: ConnectionStatus) {
    broadcast(conn.statusListeners, status);
  }

  function wire(c: SharedConnection) {
    c.ws.onopen = () => {
      c.attempts = 0;
      setStatus("connected");
      const queued = c.queue.splice(0);
      for (const message of queued) {
        if (c.ws.readyState === WebSocket.OPEN) {
          c.ws.send(JSON.stringify(message));
        }
      }
      // Identify the HUD to the control-plane sidecar on every (re)connect.
      // The pull-model endpoint speaks a minimal {model} protocol — never
      // send control-plane frames to it.
      if (c.ws.readyState === WebSocket.OPEN && url === WS_URL) {
        c.ws.send(JSON.stringify({ type: "ping" } satisfies ClientMessage));
      }
    };

    c.ws.onmessage = (event: MessageEvent<string>) => {
      try {
        const parsed = JSON.parse(event.data) as ServerMessage;
        broadcast(c.messageListeners, parsed);
      } catch {
        broadcast(c.messageListeners, {
          type: "error",
          detail: "Malformed message from backend",
        } as ServerMessage);
      }
    };

    c.ws.onerror = () => setStatus("error");

    c.ws.onclose = () => {
      if (c.closed) return;
      setStatus("disconnected");
      const delay = Math.min(1000 * 2 ** c.attempts, 8000);
      c.attempts += 1;
      c.reconnectTimeout = setTimeout(() => {
        // Reconnect only while subscribers still want the connection and it
        // was not deliberately closed by the last detach.
        if (!c.closed && c.subscribers > 0) {
          c.ws = new WebSocket(url);
          wire(c);
        }
      }, delay);
    };
  }

  wire(conn);

  return conn;
}

function getConnection(url: string): SharedConnection {
  let conn = connections.get(url);
  if (!conn) {
    conn = createConnection(url);
    connections.set(url, conn);
  }
  return conn;
}

function releaseConnection(url: string, conn: SharedConnection): void {
  conn.subscribers = Math.max(0, conn.subscribers - 1);
  if (conn.subscribers <= 0 && !conn.closed) {
    conn.closed = true;
    if (conn.reconnectTimeout) clearTimeout(conn.reconnectTimeout);
    conn.ws.close();
    connections.delete(url);
  }
}

/**
 * Subscribe to a shared WebSocket connection without React. Reuses the same
 * per-URL registry as `useMurmurSocket` (refcounted lifecycle), so a pull
 * operation and a HUD component never open two sockets to the same URL.
 *
 * The handler fires once immediately with the connection's current state so a
 * late subscriber synchronizes; `onOpen` also fires then if already connected.
 * Returns an unsubscribe function that decrements the reference count and
 * closes the socket when the last subscriber detaches.
 */
export function subscribeSocket(
  url: string,
  handlers: SocketHandlers,
): () => void {
  const conn = getConnection(url);
  conn.subscribers += 1;

  const onMessage = (message: ServerMessage) => {
    handlers.onMessage?.(message);
  };
  const onStatus = (nextStatus: ConnectionStatus) => {
    handlers.onStatus?.(nextStatus);
    if (nextStatus === "connected") {
      handlers.onOpen?.();
    }
  };

  conn.messageListeners.add(onMessage);
  conn.statusListeners.add(onStatus);
  onStatus(statusOf(conn.ws));

  let released = false;
  return () => {
    if (released) return;
    released = true;
    conn.messageListeners.delete(onMessage);
    conn.statusListeners.delete(onStatus);
    releaseConnection(url, conn);
  };
}

/**
 * Send one client message over a shared connection, queueing it until the
 * socket is open when a connection exists. Returns silently when no live
 * subscription holds the connection open.
 */
export function sendToSocket(url: string, message: OutboundMessage): void {
  const conn = connections.get(url);
  if (!conn) return;
  if (conn.ws.readyState === WebSocket.OPEN) {
    conn.ws.send(JSON.stringify(message));
    return;
  }
  conn.queue.push(message);
}

/**
 * Connect to the local sidecar with bounded exponential-backoff reconnection.
 * The connection is shared with every other subscriber of the same URL, so a
 * HUD that renders StreamView still opens exactly one WebSocket.
 * All local state is ephemeral; nothing is persisted or transmitted off-machine.
 */
export function useMurmurSocket(url: string = WS_URL): MurmurSocket {
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const [lastMessage, setLastMessage] = useState<ServerMessage | null>(null);

  useEffect(() => {
    return subscribeSocket(url, {
      onMessage: setLastMessage,
      onStatus: setStatus,
    });
  }, [url]);

  const send = useCallback(
    (message: ClientMessage) => {
      sendToSocket(url, message);
    },
    [url],
  );

  return { status, lastMessage, send };
}
