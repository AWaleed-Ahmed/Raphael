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

export const DEMO_IDENTITY = {
  github_login: "demo-user",
  expires_at: null,
  tenants: [{ tenant_id: "demo", role: "operator", github_login: "Demo workspace", account_type: "Organization" }],
};
