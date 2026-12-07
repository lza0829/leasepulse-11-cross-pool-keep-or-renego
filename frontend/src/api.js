const base = "/api";

async function req(path, opts) {
  const r = await fetch(base + path, {
    headers: { "Content-Type": "application/json", ...(opts?.headers || {}) },
    ...opts,
  });
  const text = await r.text();
  let data;
  try { data = text ? JSON.parse(text) : null; } catch { data = { raw: text }; }
  if (!r.ok) throw new Error((data && (data.detail || data.说明)) || r.statusText);
  return data;
}

export const api = {
  pools: () => req("/网段池"),
  clients: () => req("/客户端签"),
  offers: () => req("/索址单"),
  discover: (body) => req("/索址单/discover", { method: "POST", body: JSON.stringify(body) }),
  request: (body) => req("/索址单/request", { method: "POST", body: JSON.stringify(body) }),
  leases: () => req("/授址簿"),
  renewals: () => req("/续租鼓"),
  renew: (body) => req("/续租鼓/续", { method: "POST", body: JSON.stringify(body) }),
  reclaim: (id) => req("/到期镰/回收", { method: "POST", body: JSON.stringify({ ID: id }) }),
  naks: () => req("/拒授壁"),
  half: () => req("/半协商"),
  halfAbort: (id) => req("/半协商/放弃", { method: "POST", body: JSON.stringify({ ID: id }) }),
  policy: () => req("/脉钉板"),
  setPolicy: (body) => req("/脉钉板", { method: "POST", body: JSON.stringify(body) }),
  occupancy: () => req("/占用映"),
  events: () => req("/脉迹卷"),
  verify: () => req("/授占合缝"),
  migrationMode: () => req("/迁址口/听法"),
  setMigrationMode: (听法) => req("/迁址口/听法", { method: "POST", body: JSON.stringify({ 听法 }) }),
  migrations: () => req("/迁址口"),
  migrateStart: (客户端ID) => req("/迁址口/发起", { method: "POST", body: JSON.stringify({ 客户端ID }) }),
  migrateConfirm: (ID) => req("/迁址口/确认", { method: "POST", body: JSON.stringify({ ID }) }),
  migrateAbort: (ID) => req("/迁址口/退回", { method: "POST", body: JSON.stringify({ ID }) }),
  setPreferred: (客户端ID, 优选池ID) =>
    req("/客户端签/优选池", { method: "POST", body: JSON.stringify({ 客户端ID, 优选池ID }) }),
  health: () => req("/健康"),
};
