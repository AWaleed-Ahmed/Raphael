// Which data the console shows. Demo (invented runs, identity and usage) is an explicit
// opt-in for local development: VITE_RAPHAEL_DEMO=1 with no VITE_RAPHAEL_API_URL.
// A missing variable never turns it on, and a configured core always wins.
export function resolveMode(env = {}) {
  const apiBase = String(env.VITE_RAPHAEL_API_URL || "").replace(/\/$/, "");
  const optIn = ["1", "true"].includes(String(env.VITE_RAPHAEL_DEMO || "").toLowerCase());
  return { apiBase, demo: optIn && !apiBase };
}

// What a failed or empty runs load means. Live mode never substitutes sample data: a failure
// keeps whatever real runs were already loaded and records the error for the page to show.
export function runsLoaded(state, runs) {
  state.runs = runs;
  state.loadError = "";
}

export function runsFailed(state, error) {
  state.loadError = error?.message || "The request failed";
}
