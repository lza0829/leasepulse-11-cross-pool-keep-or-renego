import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { formatResult } from "../format";

export default function Clients() {
  const [rows, setRows] = useState([]);
  const [pools, setPools] = useState([]);
  const [draft, setDraft] = useState({});
  const [msg, setMsg] = useState("");

  const load = async () => {
    const [cs, ps] = await Promise.all([api.clients(), api.pools()]);
    setRows(cs);
    setPools(ps);
    const d = {};
    cs.forEach((c) => { d[c.id] = c.preferred_pool_id; });
    setDraft(d);
  };
  useEffect(() => { load().catch(console.error); }, []);

  const save = async (id) => {
    try {
      setMsg(formatResult(await api.setPreferred(id, draft[id])));
    } catch (e) {
      setMsg("未成：" + e.message);
    }
    await load();
  };

  const startMig = async (id) => {
    try {
      setMsg(formatResult(await api.migrateStart(id)) + " · 去迁址口确认");
    } catch (e) {
      setMsg("未成：" + e.message);
    }
    await load();
  };

  return (
    <div className="page">
      <h1>客户端签</h1>
      <p className="lead">
        MAC 与主机名。改优选池只改偏好，不等于迁址；迁址要去迁址口发起并确认。
      </p>
      <div className="panel">
        <table>
          <thead><tr><th>ID</th><th>MAC</th><th>主机名</th><th>首选池</th><th>备注</th><th>偏好</th><th>迁址</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td>
                <td>{r.mac}</td>
                <td>{r.hostname}</td>
                <td>
                  <select
                    value={draft[r.id] ?? r.preferred_pool_id ?? ""}
                    onChange={(e) => setDraft({ ...draft, [r.id]: +e.target.value })}
                  >
                    {pools.map((p) => <option key={p.id} value={p.id}>{p.id} · {p.name}</option>)}
                  </select>
                </td>
                <td>{r.note}</td>
                <td><button onClick={() => save(r.id)}>改优选池</button></td>
                <td>
                  <button onClick={() => startMig(r.id)}>发起迁址</button>
                  <Link to="/migrate" style={{ marginLeft: 8 }}>迁址口 →</Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {msg && <div className="panel"><div className="msg">{msg}</div></div>}
    </div>
  );
}
