// Session, identity and tenancy helpers for the console. Pure so tests can import them.

// Mirrors check_interface_auth in agent/raphael_agent/http_api/auth.py: an
// operator-only route admits operators; a producer route admits producers and operators.
export function roleAllows(role, needed) {
  if (!needed) return true;
  if (needed === "producer") return role === "producer" || role === "operator";
  return role === needed;
}

// Keep the remembered tenant when /v1/me still lists it, otherwise fall back to the first.
export function pickTenant(tenants, stored) {
  const ids = (tenants || []).map((item) => item.tenant_id);
  return ids.includes(stored) ? stored : ids[0] || "";
}

export function userInitials(login) {
  return String(login || "?").replace(/[^a-z0-9]/gi, "").slice(0, 2).toUpperCase() || "?";
}

const roleName = (role) => String(role || "").replace(/^\w/, (char) => char.toUpperCase());

// What the user row and profile popover show: login, the role on the current
// tenant and, for a real session, when it ends.
export function identityView(me, tenant, { demo = false, formatDate = (value) => value } = {}) {
  if (!me) return { initials: "?", name: "Signing in", role: "Checking session", session: "" };
  return {
    initials: userInitials(me.github_login),
    name: me.github_login,
    role: demo ? "Demo identity" : roleName(tenant?.role) || "No workspace",
    session: !demo && me.expires_at ? `Session until ${formatDate(me.expires_at)}` : "",
  };
}

export const DEMO_IDENTITY = {
  github_login: "demo-user",
  expires_at: null,
  tenants: [{ tenant_id: "demo", role: "operator", github_login: "Demo workspace", account_type: "Organization" }],
};

export const TENANT_KEY = "raphael.tenant";

// Switching tenant drops everything read under the previous one, so another
// tenant's run record or usage can never show while the new list loads.
export function applyTenantSwitch({ state, cache, storage, tenantId }) {
  if (!state.me?.tenants?.some((item) => item.tenant_id === tenantId) || tenantId === state.tenantId) return false;
  try { storage.setItem(TENANT_KEY, tenantId); } catch { /* private mode: the header still follows state */ }
  state.tenantId = tenantId;
  state.runs = [];
  state.selectedRunId = null;
  state.metrics = null;
  state.metricsError = "";
  cache.clear();
  return true;
}
