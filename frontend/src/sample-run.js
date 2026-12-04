// "Watch a sample run": one demo run told step by step, played once. A native dialog on
// <body>, so Escape and focus come with it and the console can re-render underneath.
import { feedMarkup, storyFeed } from "./overview.js";

const BEAT = 900;

export function sampleRunMarkup(run, record, { canOpen = false } = {}) {
  const items = storyFeed([run], { [run.run_id]: record }, Infinity).reverse();
  return `<div class="sample-head"><h2 id="sample-title">A sample run</h2><p>${run.repository.owner}/${run.repository.name} · demo data, nothing is live</p></div>
    <div class="sample-steps">${feedMarkup(items, { runs: [run] }).replace(/<button type="button" class="feed-item" [^>]*>(.*?)<\/button>/g, `<div class="feed-item">$1</div>`)}</div>
    <div class="sample-actions"><button type="button" class="outline-button" data-sample-close>Close</button>${canOpen ? `<button type="button" class="primary-button" data-sample-open>Open this run</button>` : ""}</div>`;
}

export function playSampleRun(run, record, { onOpen, returnFocus } = {}) {
  document.querySelector(".sample-dialog")?.remove();
  const dialog = document.createElement("dialog");
  dialog.className = "sample-dialog";
  dialog.setAttribute("aria-labelledby", "sample-title");
  dialog.innerHTML = sampleRunMarkup(run, record, { canOpen: Boolean(onOpen) });
  document.body.append(dialog);

  // Every step is laid out from the start, so revealing one moves nothing.
  const steps = [...dialog.querySelectorAll(".feed li")];
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const timers = steps.map((step, i) => setTimeout(() => step.classList.add("on"), still ? 0 : 200 + i * BEAT));
  let opened = false;
  dialog.addEventListener("close", () => {
    timers.forEach(clearTimeout);
    dialog.remove();
    if (!opened) returnFocus?.()?.focus();
  });
  dialog.addEventListener("click", (event) => { if (event.target === dialog) dialog.close(); });
  dialog.querySelector("[data-sample-close]").addEventListener("click", () => dialog.close());
  dialog.querySelector("[data-sample-open]")?.addEventListener("click", () => { opened = true; dialog.close(); onOpen(); });
  dialog.showModal();
}
