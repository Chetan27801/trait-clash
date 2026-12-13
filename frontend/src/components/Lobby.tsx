import { useState, type FormEvent } from "react";

import { useServerStatus, type ServerStatus } from "../useServerStatus";

const ID = /^[A-Za-z0-9_-]{1,64}$/;

function randomRoom(): string {
  return Math.random().toString(36).slice(2, 8);
}

export function Emblem() {
  // A starburst with a lightning slash: loud, generic, ours.
  return (
    <svg className="emblem" viewBox="0 0 40 40" aria-hidden="true">
      <polygon
        className="emblem-burst"
        points="20,1 24,9 33,5 31,14 39,17 32,22 37,30 28,29 26,38 20,32 14,38 12,29 3,30 8,22 1,17 9,14 7,5 16,9"
      />
      <path className="emblem-bolt" d="M22 9 L14 22 H19 L16 31 L26 17 H21 Z" />
    </svg>
  );
}

export function Lobby({ onJoin }: { onJoin: (s: { room: string; user: string }) => void }) {
  const [room, setRoom] = useState(randomRoom);
  const [user, setUser] = useState("");
  const valid = ID.test(room) && ID.test(user);
  const server = useServerStatus(); // also wakes a sleeping server while you type
  // Only complain about something the player actually typed.
  const badInput = [room, user].some((v) => v !== "" && !ID.test(v));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (valid) onJoin({ room, user });
  };

  return (
    <div className="stage lobby">
      <form onSubmit={submit} className="lobby-card">
        <Emblem />
        <h1>
          Trait <span>Clash!</span>
        </h1>
        <p className="lobby-tag">Pick a card · pick a trait · wager your energy</p>
        <ServerBadge status={server} />
        <label>
          <span>Your name</span>
          <input value={user} onChange={(e) => setUser(e.target.value)} placeholder="e.g. yuji" autoFocus />
        </label>
        <label>
          <span>Room</span>
          <input value={room} onChange={(e) => setRoom(e.target.value)} />
        </label>
        <button type="submit" className="gold" disabled={!valid}>
          Take a seat
        </button>
        <p className="lobby-hint">
          {badInput
            ? "Letters, digits, - and _ only."
            : "Share the room name. The first two players in a room duel each other."}
        </p>
      </form>
    </div>
  );
}

const SERVER_TEXT: Record<ServerStatus, string> = {
  checking: "Checking the game server…",
  ready: "Server ready",
  waking: "Waking up the server (free hosting, up to a minute)…",
  down: "The game server isn't answering. Try again later.",
};

function ServerBadge({ status }: { status: ServerStatus }) {
  return (
    <p className={`server-badge ${status}`} role="status">
      <span className="dot" aria-hidden="true" />
      {SERVER_TEXT[status]}
    </p>
  );
}
