// Sidebar rail: the remembered collapsed state and the labels shown beside icons.
const COLLAPSED_KEY = "raphael.sidebar.collapsed";
const TIP_DELAY = 350;

export function loadCollapsed(storage) {
  try { return (storage || localStorage).getItem(COLLAPSED_KEY) === "1"; } catch { return false; }
}

export function saveCollapsed(collapsed, storage) {
  try { (storage || localStorage).setItem(COLLAPSED_KEY, collapsed ? "1" : "0"); } catch { /* private mode: keep it for this page only */ }
}

// One tooltip outside the sidebar, because the sidebar scrolls and would clip it.
// The first one waits; moving to a neighbour right after shows the next at once.
export function createTooltips() {
  const tip = document.createElement("div");
  tip.className = "nav-tip";
  tip.setAttribute("aria-hidden", "true");
  document.body.append(tip);
  let timer = 0;
  let hiddenAt = 0;
  let current = null;

  function hide() {
    clearTimeout(timer);
    if (tip.classList.contains("visible")) hiddenAt = Date.now();
    tip.classList.remove("visible");
    current = null;
  }

  function show(target, immediate) {
    if (target === current) return;
    hide();
    current = target;
    const instant = immediate || Date.now() - hiddenAt < 300;
    const place = () => {
      if (!target.isConnected) return;
      const rect = target.getBoundingClientRect();
      tip.textContent = target.dataset.tip;
      tip.style.left = `${rect.right + 10}px`;
      tip.style.top = `${rect.top + rect.height / 2}px`;
      tip.classList.toggle("instant", instant);
      tip.classList.add("visible");
    };
    if (instant) place(); else timer = setTimeout(place, TIP_DELAY);
  }

  // data-tip shows only on the rail; data-tip-always shows in both widths.
  function find(node) {
    const target = node instanceof Element ? node.closest(".sidebar [data-tip]") : null;
    if (!target) return null;
    return target.hasAttribute("data-tip-always") || target.closest(".nav-collapsed") ? target : null;
  }

  document.addEventListener("pointerover", (event) => {
    if (event.pointerType === "touch") return;
    const target = find(event.target);
    if (target) show(target, false); else hide();
  });
  document.addEventListener("focusin", (event) => { const target = find(event.target); if (target?.matches(":focus-visible")) show(target, true); else hide(); });
  document.addEventListener("focusout", hide);
  document.addEventListener("pointerdown", hide);
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") hide(); });
  document.addEventListener("scroll", hide, true);

  return { hide };
}
