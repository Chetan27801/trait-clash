import { useCallback, useEffect, useReducer, useRef, useState } from "react";

import { wsUrl } from "./backend";
import { closed, initialState, reduce, type GameState } from "./game";
import { CLOSE_REASONS, type ClientMsg, type ServerMsg } from "./protocol";

type Msg = { kind: "server"; msg: ServerMsg } | { kind: "closed"; reason: string } | { kind: "reset" };

function reducer(state: GameState, action: Msg): GameState {
  switch (action.kind) {
    case "server":
      return reduce(state, action.msg);
    case "closed":
      return closed(state, action.reason);
    case "reset":
      return initialState;
  }
}

export function socketUrl(room: string, user: string): string {
  const q = new URLSearchParams({ user_id: user });
  return wsUrl(`/ws/${encodeURIComponent(room)}?${q}`);
}

// A sleeping free-tier server refuses connections while it boots (~1 min). Sockets
// that fail before ever opening are retried quietly for a while instead of showing
// "Disconnected" straight away.
const WAKE_RETRY_MS = 4000;
const WAKE_RETRIES = 20;

/** One WebSocket per (room, user, attempt). `reconnect()` opens a fresh one. */
export function useGame(room: string, user: string) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const socket = useRef<WebSocket | null>(null);
  const [attempt, bump] = useReducer((n: number) => n + 1, 0);
  const [waking, setWaking] = useState(false);
  const failedOpens = useRef(0);

  useEffect(() => {
    dispatch({ kind: "reset" });
    const ws = new WebSocket(socketUrl(room, user));
    socket.current = ws;
    let opened = false;
    let retry: ReturnType<typeof setTimeout> | undefined;

    ws.onopen = () => {
      opened = true;
      failedOpens.current = 0;
      setWaking(false);
    };
    ws.onmessage = (e) => dispatch({ kind: "server", msg: JSON.parse(e.data) as ServerMsg });
    ws.onclose = (e) => {
      if (socket.current !== ws) return; // an older socket we already replaced
      if (!opened && failedOpens.current < WAKE_RETRIES) {
        failedOpens.current += 1;
        setWaking(true);
        retry = setTimeout(bump, WAKE_RETRY_MS);
        return;
      }
      setWaking(false);
      dispatch({ kind: "closed", reason: CLOSE_REASONS[e.code] ?? "Connection lost." });
    };

    return () => {
      clearTimeout(retry);
      socket.current = null;
      ws.close(1000);
    };
  }, [room, user, attempt]);

  const send = useCallback((msg: ClientMsg) => {
    const ws = socket.current;
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  }, []);

  const reconnect = useCallback(() => {
    failedOpens.current = 0;
    bump();
  }, []);

  return { state, send, reconnect, waking };
}
