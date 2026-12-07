import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";

export default function Leases() {
  const [rows, setRows] = useState([]);
  useEffect(() => { api.leases().then(setRows).catch(console.error); }, []);
  return (
    <div className="page">
      <h1>授址簿</h1>
      <p className="lead">
        已绑定租约与 T1/T2/到期。续租鼓和到期镰都认这里的 ID。跨池迁址入口在这里，听法在迁址口里定。
      </p>
      <div className="panel">
        <table>
          <thead><tr><th>ID</th><th>客户端</th><th>池</th><th>IP</th><th>态</th><th>绑定</th><th>T1</th><th>T2</th><th>到期</th><th>迁址</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>{r.id}</td><td>{r.client_id}</td><td>{r.pool_id}</td><td>{r.ip}</td><td>{r.state}</td>
                <td>{r.bound_at}</td><td>{r.t1_at}</td><td>{r.t2_at}</td><td>{r.expire_at}</td>
                <td>
                  {(r.state === "绑定" || r.state === "续租中" || r.state === "将到期") && (
                    <Link to="/migrate">跨池迁址 →</Link>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

