import { createRoot } from "react-dom/client";

import { App } from "./App";
import "./styles.css";

// No <StrictMode>: in dev it mounts effects twice, which would open two sockets for the
// same seat and make the server close one with 4002 ("replaced by a newer connection").
createRoot(document.getElementById("root")!).render(<App />);
