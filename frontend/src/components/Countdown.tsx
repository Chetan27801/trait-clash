import { useEffect, useRef, useState } from "react";

const R = 47; // ring radius in a 100x100 viewBox
const C = 2 * Math.PI * R;

/** A ring that drains as the deadline (Unix seconds from the server) approaches.
 *  The client isn't told the turn length, so the first time it sees a deadline it
 *  takes "time left right now" as the full ring. */
export function CountdownRing({ deadline }: { deadline: number | null }) {
  const [now, setNow] = useState(() => Date.now() / 1000);
  const total = useRef<{ deadline: number; span: number } | null>(null);

  useEffect(() => {
    if (deadline === null) return;
    const id = setInterval(() => setNow(Date.now() / 1000), 200);
    return () => clearInterval(id);
  }, [deadline]);

  if (deadline === null) return null;
  if (total.current?.deadline !== deadline) {
    total.current = { deadline, span: Math.max(1, deadline - Date.now() / 1000) };
  }
  // Known limitation: assumes the browser clock matches the server's.
  const left = Math.max(0, deadline - now);
  const fraction = Math.min(1, left / total.current.span);
  const seconds = Math.ceil(left);

  return (
    <>
      <svg className="ring" viewBox="0 0 100 100" aria-hidden="true">
        <circle className="ring-track" cx="50" cy="50" r={R} />
        <circle
          className={`ring-fill${seconds <= 5 ? " urgent" : ""}`}
          cx="50"
          cy="50"
          r={R}
          strokeDasharray={C}
          strokeDashoffset={C * (1 - fraction)}
        />
      </svg>
      <span className={`ring-seconds${seconds <= 5 ? " urgent" : ""}`}>{seconds}s</span>
    </>
  );
}
