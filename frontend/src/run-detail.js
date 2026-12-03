// Per-run cache for full run records (GET /v1/runs/{run_id}).
// Records are keyed by run id plus the list row's updated_at, so a refreshed
// list row with a newer updated_at fetches the record again.
export function detailKey(runId, version) {
  return version ? `${runId}@${version}` : runId;
}

export function createDetailCache(fetchRun) {
  const records = new Map();
  const pending = new Map();
  const errors = new Map();

  function status(key) {
    if (records.has(key)) return "ready";
    if (pending.has(key)) return "loading";
    if (errors.has(key)) return "error";
    return "idle";
  }

  function load(runId, version) {
    const key = detailKey(runId, version);
    if (records.has(key)) return Promise.resolve(records.get(key));
    if (pending.has(key)) return pending.get(key);
    errors.delete(key);
    const promise = Promise.resolve()
      .then(() => fetchRun(runId))
      .then((record) => { records.set(key, record); return record; })
      .catch((error) => { errors.set(key, error); return null; })
      .finally(() => pending.delete(key));
    pending.set(key, promise);
    return promise;
  }

  return {
    status,
    load,
    get: (key) => records.get(key),
    error: (key) => errors.get(key),
    all: () => [...records.values()],
  };
}
