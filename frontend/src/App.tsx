import { useState } from "react";

import { Lobby } from "./components/Lobby";
import { Table } from "./components/Table";

interface Seat {
  room: string;
  user: string;
}

function seatFromUrl(): Seat | null {
  const q = new URLSearchParams(location.search);
  const room = q.get("room");
  const user = q.get("user");
  return room && user ? { room, user } : null;
}

export function App() {
  // Room and name live in the URL, so a refresh rejoins the same seat.
  const [seat, setSeat] = useState<Seat | null>(seatFromUrl);

  const join = (s: Seat) => {
    history.replaceState(null, "", `?${new URLSearchParams(s as unknown as Record<string, string>)}`);
    setSeat(s);
  };
  const leave = () => {
    history.replaceState(null, "", location.pathname);
    setSeat(null);
  };

  return seat ? (
    <Table room={seat.room} user={seat.user} onLeave={leave} />
  ) : (
    <Lobby onJoin={join} />
  );
}
