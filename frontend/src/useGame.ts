import { useCallback, useEffect, useReducer, useRef } from "react";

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
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  const q = new URLSearchParams({ user_id: user });
  return `${scheme}://${location.host}/ws/${encodeURIComponent(room)}?${q}`;
}

/** One WebSocket per (room, user, attempt). `reconnect()` opens a fresh one. */
export function useGame(room: string, user: string) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const socket = useRef<WebSocket | null>(null);
  const [attempt, bump] = useReducer((n: number) => n + 1, 0);

  useEffect(() => {
    dispatch({ kind: "reset" });
    const ws = new WebSocket(socketUrl(room, user));
    socket.current = ws;

    ws.onmessage = (e) => dispatch({ kind: "server", msg: JSON.parse(e.data) as ServerMsg });
    ws.onclose = (e) => {
      if (socket.current !== ws) return; // an older socket we already replaced
      dispatch({ kind: "closed", reason: CLOSE_REASONS[e.code] ?? "Connection lost." });
    };

    return () => {
      socket.current = null;
      ws.close(1000);
    };
  }, [room, user, attempt]);

  const send = useCallback((msg: ClientMsg) => {
    const ws = socket.current;
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  }, []);

  return { state, send, reconnect: bump };
}
