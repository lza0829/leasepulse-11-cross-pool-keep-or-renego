import React, { useEffect, useState } from "react";
import { api } from "../api";
import { formatResult } from "../format";

export default function Migrate() {
  const [clients, setClients] = useState([]);
  const [rows, setRows] = useState([]);
  const [mode, setMode] = useState("保留");
  const [cid, setCid] = useState(1);
  const [msg, setMsg] = useState("");

  const load = async () => {
    const [cs, ms, md] = await Promise.all([api.clients(), api.migrations(), api.migrationMode()]);
    setClients(cs);
    setRows(ms);
    setMode(md.mode);
  };
  useEffect(() => { load().catch(console.error); }, []);

  const act = async (fn) => {
    try {
      setMsg(formatResult(await fn()));
    } catch (e) {
      setMsg("未成：" + e.message);
    }
    await load();
  };

  const pending = rows.find((r) => r.client_id === cid && r.state === "待确认");
  const client = clients.find((c) => c.id === cid);

  return (
    <div className="page">
      <h1>迁址口</h1>
      <p className="lead">
        跨池迁址只在这里发起并确认。听法定死走哪条：保留=同一租约 ID 延续到目标段；强制=旧约作废、旧占用释放，
        必须重新 Discover→Ack。只改客户端签的优选池数字不算迁完。
      </p>

      <div className="panel">
        <div className="row">
          <label>
            听法
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option>保留</option>
              <option>强制</option>
            </select>
          </label>
          <button onClick={() => act(() => api.setMigrationMode(mode))}>钉上听法</button>
          <span className="msg">当前听法：{mode}</span>
        </div>
      </div>

      <div className="panel">
        <div className="row">
          <label>
            客户端
            <select value={cid} onChange={(e) => setCid(+e.target.value)}>
              {clients.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.id} · {c.hostname} · 优选池 {c.preferred_pool_id}
                </option>
              ))}
            </select>
          </label>
          <button onClick={() => act(() => api.migrateStart(cid))}>发起跨池迁址</button>
        </div>
        {pending && (
          <div className={`panel seam-block ${pending.mode === "保留" ? "warn" : "danger"}`} style={{ marginTop: 12 }}>
            <div className="seam-title">迁址 #{pending.id} 待确认</div>
            <div className="msg">
              客户端 {pending.client_id} · 租约 {pending.from_lease_id} · {pending.from_ip} → 池 {pending.to_pool_id} · 听法 {pending.mode}
            </div>
            <div className="row">
              <button onClick={() => act(() => api.migrateConfirm(pending.id))}>确认迁址</button>
              <button className="secondary" onClick={() => act(() => api.migrateAbort(pending.id))}>退回（不动绑定）</button>
            </div>
          </div>
        )}
        {msg && <div className="msg">{msg}</div>}
      </div>

      <div className="panel">
        <table>
          <thead>
            <tr><th>ID</th><th>客户端</th><th>原池</th><th>目标池</th><th>原租约</th><th>原IP</th><th>听法</th><th>态</th><th>新租约</th><th>新IP</th><th>提交</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.client_id}</td><td>{r.from_pool_id}</td><td>{r.to_pool_id}</td>
                <td>{r.from_lease_id}</td><td>{r.from_ip}</td><td>{r.mode}</td><td>{r.state}</td>
                <td>{r.new_lease_id ?? "—"}</td><td>{r.new_ip ?? "—"}</td><td>{r.confirmed_at ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {client && (
        <div className="panel">
          <div className="msg">
            客户端签当前：{client.hostname} 优选池 {client.preferred_pool_id}（{client.preferred_pool_id === 2 ? "乙段" : "甲段"}）
          </div>
        </div>
      )}
    </div>
  );
}
