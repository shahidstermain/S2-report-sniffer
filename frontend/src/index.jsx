import React from "react";
import ReactDOM from "react-dom/client";
import { initHostContext } from "@/lib/hostContext";
import "@/index.css";
import App from "@/App";

// Register here because the desktop CSP blocks inline scripts.
window.addEventListener("error", (event) => {
  const { error } = event;
  if (
    error instanceof DOMException &&
    error.name === "DataCloneError" &&
    error.message.includes("PerformanceServerTiming")
  ) {
    event.stopImmediatePropagation();
    event.preventDefault();
  }
}, true);

initHostContext();

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
