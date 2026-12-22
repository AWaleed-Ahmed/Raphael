// The "Investigate a deploy" dialog. Only demo mode pre-fills the made-up sample target; live
// mode starts empty, and nothing is submitted until a repository and commit are filled in.
const DEMO_TARGET = { repo: "acme-platform/checkout", sha: "a5d9c13b2e4f8a77" };

// The repository and commit to submit, or null while either is missing.
export function createTarget(repo, sha) {
  const [owner, name] = String(repo ?? "").trim().split("/");
  const commit_sha = String(sha ?? "").trim();
  return owner && name && commit_sha ? { repository: { owner, name }, commit_sha } : null;
}

export function createRunModal({ demo = false, arrowIcon = "" } = {}) {
  const { repo, sha } = demo ? DEMO_TARGET : { repo: "", sha: "" };
  return `<div class="modal-backdrop"><div class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title"><button class="modal-close" data-close aria-label="Close">×</button><h2 id="modal-title">Investigate a deploy</h2><p class="modal-copy">Create a run from a pinned commit. Raphael will apply the same partner and sandbox gates as webhook-triggered runs.</p><label>Repository<input id="new-repo" value="${repo}" placeholder="owner/name" autocomplete="off" spellcheck="false" /></label><label>Commit SHA<input id="new-sha" value="${sha}" placeholder="Full commit SHA" autocomplete="off" spellcheck="false" /></label><label>Environment<select id="new-env"><option>staging</option><option>preview</option><option>production (observe only)</option></select></label><button class="primary-button full" data-submit-run ${createTarget(repo, sha) ? "" : "disabled"}>Start investigating ${arrowIcon}</button></div></div>`;
}

export function bindCreateRun(root, onSubmit) {
  const repo = root.querySelector("#new-repo");
  const sha = root.querySelector("#new-sha");
  const submit = root.querySelector("[data-submit-run]");
  const sync = () => { submit.disabled = !createTarget(repo.value, sha.value); };
  repo.addEventListener("input", sync);
  sha.addEventListener("input", sync);
  submit.addEventListener("click", () => {
    const target = createTarget(repo.value, sha.value);
    if (target) onSubmit({ ...target, target_environment: root.querySelector("#new-env").value });
  });
}
