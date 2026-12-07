from __future__ import annotations
from app.db import db
from app.services.common import add_seconds, ip_from_pool, now, row, rows


def log(conn, kind: str, detail: str) -> None:
    conn.execute("INSERT INTO events(kind, detail, at) VALUES (?,?,?)", (kind, detail, now()))


def policy(conn) -> dict:
    return row(conn.execute("SELECT * FROM policy WHERE id=1").fetchone())


def list_pools() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM pools ORDER BY id").fetchall())


def list_clients() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM clients ORDER BY id").fetchall())


def set_preferred_pool(client_id: int, pool_id: int) -> dict:
    with db() as conn:
        client = row(conn.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone())
        if not client:
            raise ValueError("无此客户端")
        pool = row(conn.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone())
        if not pool:
            raise ValueError("无此池")
        if _pending_migration(conn, client_id):
            raise ValueError("迁址单待确认，先提交或退回再改优选池")
        old = client["preferred_pool_id"]
        conn.execute("UPDATE clients SET preferred_pool_id=? WHERE id=?", (pool_id, client_id))
        log(conn, "优选池", f"client={client_id} 优选池 {old} → {pool_id}({pool['name']})")
        return {
            "结果": "已改优选池",
            "客户端ID": client_id,
            "原优选池": old,
            "新优选池": pool_id,
            "说明": "只改优选池不等于迁址，仍需在迁址口发起并确认",
        }


def list_offers() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM offers ORDER BY id DESC").fetchall())


def list_leases() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM leases ORDER BY id DESC").fetchall())


def list_renewals() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM renewals ORDER BY id DESC").fetchall())


def list_naks() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM naks ORDER BY id DESC").fetchall())


def list_half() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM half_nego ORDER BY id DESC").fetchall())


def list_occupancy() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM occupancy ORDER BY ip").fetchall())


def list_events() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT 80").fetchall())


def get_migration_mode() -> dict:
    with db() as conn:
        r = row(conn.execute("SELECT * FROM migration_setting WHERE id=1").fetchone())
        return {"mode": r["mode"], "可选项": ["保留", "强制"]}


def set_migration_mode(mode: str) -> dict:
    if mode not in ("保留", "强制"):
        raise ValueError("听法只能是 保留 或 强制")
    with db() as conn:
        conn.execute("UPDATE migration_setting SET mode=? WHERE id=1", (mode,))
        log(conn, "听法", f"跨池迁址听法设为 {mode}")
        return get_migration_mode()


def list_migrations() -> list[dict]:
    with db() as conn:
        return rows(conn.execute("SELECT * FROM migrations ORDER BY id DESC").fetchall())


def _active_lease(conn, client_id: int) -> dict | None:
    return row(
        conn.execute(
            "SELECT * FROM leases WHERE client_id=? AND state IN ('绑定','续租中','将到期') ORDER BY id DESC LIMIT 1",
            (client_id,),
        ).fetchone()
    )


def _pending_migration(conn, client_id: int) -> dict | None:
    return row(
        conn.execute(
            "SELECT * FROM migrations WHERE client_id=? AND state='待确认' ORDER BY id DESC LIMIT 1",
            (client_id,),
        ).fetchone()
    )


def migrate_start(client_id: int) -> dict:
    """打开跨池迁址确认单。只落待确认，不动绑定；听法此刻定死，确认时仍校验。"""
    with db() as conn:
        client = row(conn.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone())
        if not client:
            raise ValueError("无此客户端")
        pending = _pending_migration(conn, client_id)
        if pending:
            raise ValueError(f"已有待确认迁址 #{pending['id']}，先提交或退回")
        lease = _active_lease(conn, client_id)
        if not lease:
            raise ValueError("客户端当前没有可迁的绑定租约")
        to_pool_id = client["preferred_pool_id"]
        if to_pool_id is None or to_pool_id == lease["pool_id"]:
            raise ValueError("首选池未指向另一段，迁址入口不成立")
        to_pool = row(conn.execute("SELECT * FROM pools WHERE id=?", (to_pool_id,)).fetchone())
        if not to_pool:
            raise ValueError("目标池不存在")
        mode = get_migration_mode()["mode"]
        cur = conn.execute(
            """INSERT INTO migrations(client_id, from_pool_id, to_pool_id, from_lease_id, from_ip,
                                      mode, state, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (client_id, lease["pool_id"], to_pool_id, lease["id"], lease["ip"], mode, "待确认", now()),
        )
        mid = cur.lastrowid
        log(
            conn,
            "迁址待确认",
            f"迁址#{mid} client={client_id} lease={lease['id']} {lease['ip']} → {to_pool['name']} 听法={mode}",
        )
        return {
            "结果": "待确认",
            "迁址ID": mid,
            "租约ID": lease["id"],
            "原IP": lease["ip"],
            "目标池": to_pool["name"],
            "听法": mode,
        }


def _confirm_retain(conn, m: dict, lease: dict, to_pool: dict, pol: dict) -> dict:
    """保留听法：同一租约 ID 延续到乙段，换池换 IP，清旧占用、建新占用。"""
    used = _used_hosts(conn, to_pool["id"])
    client = row(conn.execute("SELECT * FROM clients WHERE id=?", (m["client_id"],)).fetchone())
    ip = None
    if pol.get("sticky_ip") == "是":
        ip = f"{to_pool['network']}.{int(m['from_ip'].rsplit('.', 1)[-1])}"
        host = int(ip.rsplit(".", 1)[-1])
        if host in used or not (to_pool["start_host"] <= host <= to_pool["end_host"]):
            ip = None
    if ip is None:
        for host in range(to_pool["start_host"], to_pool["end_host"] + 1):
            if host not in used:
                ip = ip_from_pool(to_pool["network"], host)
                break
    if ip is None:
        conn.execute(
            "INSERT INTO naks(client_id, reason, at) VALUES (?,?,?)",
            (m["client_id"], "迁址目标池耗尽", now()),
        )
        log(conn, "拒授", f"迁址#{m['id']} 目标池耗尽")
        return {"结果": "拒授", "说明": "目标池耗尽，迁址未提交", "迁址ID": m["id"]}

    lease_sec = int(pol["lease_sec"])
    t1 = int(lease_sec * float(pol["t1_ratio"]))
    t2 = int(lease_sec * float(pol["t2_ratio"]))
    t0 = now()
    conn.execute(
        """UPDATE leases SET pool_id=?, ip=?, state='绑定', bound_at=?, t1_at=?, t2_at=?, expire_at=?
           WHERE id=?""",
        (to_pool["id"], ip, t0, add_seconds(t0, t1), add_seconds(t0, t2), add_seconds(t0, lease_sec), lease["id"]),
    )
    conn.execute("DELETE FROM occupancy WHERE lease_id=?", (lease["id"],))
    conn.execute(
        "INSERT OR REPLACE INTO occupancy(ip, lease_id, client_mac, state, at) VALUES (?,?,?,?,?)",
        (ip, lease["id"], client["mac"], "占用", t0),
    )
    conn.execute(
        "UPDATE migrations SET state='已迁', new_lease_id=?, new_ip=?, confirmed_at=?, note=? WHERE id=?",
        (lease["id"], ip, t0, "保留：同租约延续", m["id"]),
    )
    log(
        conn,
        "迁址完成",
        f"迁址#{m['id']} 保留听法 lease={lease['id']} {m['from_ip']}({to_pool['name']}旧段) → {ip}",
    )
    return {
        "结果": "完成",
        "迁址ID": m["id"],
        "听法": "保留",
        "租约ID": lease["id"],
        "延续租约ID": lease["id"],
        "原IP": m["from_ip"],
        "新IP": ip,
        "目标池": to_pool["name"],
        "需重协商": False,
    }


def _confirm_forcenew(conn, m: dict, lease: dict, to_pool: dict) -> dict:
    """强制听法：旧约作废、旧占用释放，另起待重协商，必须重新 Discover→Ack。"""
    t0 = now()
    conn.execute("UPDATE leases SET state='已作废' WHERE id=?", (lease["id"],))
    conn.execute("DELETE FROM occupancy WHERE lease_id=?", (lease["id"],))
    conn.execute(
        "UPDATE migrations SET state='待重协商', new_lease_id=NULL, new_ip=NULL, confirmed_at=?, note=? WHERE id=?",
        (t0, "强制：旧约已作废，待 Discover→Ack", m["id"]),
    )
    log(
        conn,
        "迁址作废",
        f"迁址#{m['id']} 强制听法 lease={lease['id']} {m['from_ip']} 已作废，待 {to_pool['name']} 重新 Discover→Ack",
    )
    return {
        "结果": "已作废待重协商",
        "迁址ID": m["id"],
        "听法": "强制",
        "旧租约ID": lease["id"],
        "原IP": m["from_ip"],
        "目标池": to_pool["name"],
        "需重协商": True,
        "说明": "旧约已回收，客户端需重新 Discover→Ack 才能在目标池绑定",
    }


def migrate_confirm(migration_id: int) -> dict:
    with db() as conn:
        m = row(conn.execute("SELECT * FROM migrations WHERE id=?", (migration_id,)).fetchone())
        if not m:
            raise ValueError("无此迁址单")
        if m["state"] != "待确认":
            raise ValueError(f"迁址单状态为 {m['state']}，不能提交")
        client = row(conn.execute("SELECT * FROM clients WHERE id=?", (m["client_id"],)).fetchone())
        if not client or client["preferred_pool_id"] != m["to_pool_id"]:
            raise ValueError("提交时首选池已与迁址单不符，请退回后重开")
        current_mode = get_migration_mode()["mode"]
        if current_mode != m["mode"]:
            raise ValueError(f"听法在确认前被改动（{m['mode']}→{current_mode}），请退回后重开")
        lease = row(conn.execute("SELECT * FROM leases WHERE id=?", (m["from_lease_id"],)).fetchone())
        if not lease or lease["state"] not in ("绑定", "续租中", "将到期"):
            raise ValueError("原租约已不再绑定，迁址单失效")
        if lease["pool_id"] != m["from_pool_id"] or lease["ip"] != m["from_ip"]:
            raise ValueError("原租约已变动，迁址单失效")
        to_pool = row(conn.execute("SELECT * FROM pools WHERE id=?", (m["to_pool_id"],)).fetchone())
        pol = policy(conn)
        if m["mode"] == "保留":
            return _confirm_retain(conn, m, lease, to_pool, pol)
        return _confirm_forcenew(conn, m, lease, to_pool)


def migrate_abort(migration_id: int) -> dict:
    with db() as conn:
        m = row(conn.execute("SELECT * FROM migrations WHERE id=?", (migration_id,)).fetchone())
        if not m:
            raise ValueError("无此迁址单")
        if m["state"] != "待确认":
            raise ValueError("只有待确认迁址可退回")
        conn.execute("UPDATE migrations SET state='已退回' WHERE id=?", (migration_id,))
        log(conn, "迁址退回", f"迁址#{migration_id} 未提交即退回，绑定与池原样保留")
        return {"结果": "已退回", "迁址ID": migration_id}


def get_policy() -> dict:
    with db() as conn:
        return policy(conn)


def set_policy(fields: dict) -> dict:
    allowed = {"lease_sec", "t1_ratio", "t2_ratio", "early_renew", "sticky_ip", "conflict_probe", "stop_grant"}
    vals = {k: v for k, v in fields.items() if k in allowed}
    if not vals:
        raise ValueError("无有效字段")
    sets = ", ".join(f"{k}=?" for k in vals)
    with db() as conn:
        conn.execute(f"UPDATE policy SET {sets} WHERE id=1", tuple(vals.values()))
        log(conn, "脉钉", str(vals))
        return policy(conn)


def _used_hosts(conn, pool_id: int) -> set[int]:
    used = set()
    for r in conn.execute(
        "SELECT ip FROM leases WHERE pool_id=? AND state IN ('绑定','续租中','将到期')",
        (pool_id,),
    ):
        used.add(int(r["ip"].rsplit(".", 1)[-1]))
    for r in conn.execute(
        "SELECT ip FROM offers WHERE pool_id=? AND state='待确认'",
        (pool_id,),
    ):
        used.add(int(r["ip"].rsplit(".", 1)[-1]))
    return used


def _pick_ip(conn, pool: dict, client: dict) -> str | None:
    pol = policy(conn)
    used = _used_hosts(conn, pool["id"])
    if pol.get("sticky_ip") == "是":
        last = row(
            conn.execute(
                "SELECT ip FROM leases WHERE client_id=? AND pool_id=? ORDER BY id DESC LIMIT 1",
                (client["id"], pool["id"]),
            ).fetchone()
        )
        if last:
            host = int(last["ip"].rsplit(".", 1)[-1])
            if host not in used and pool["start_host"] <= host <= pool["end_host"]:
                return last["ip"]
    for host in range(pool["start_host"], pool["end_host"] + 1):
        if host not in used:
            return ip_from_pool(pool["network"], host)
    return None


def discover(client_id: int, xid: str) -> dict:
    with db() as conn:
        pending = _pending_migration(conn, client_id)
        if pending:
            raise ValueError(f"迁址#{pending['id']} 待确认，先提交或退回再索址")
        pol = policy(conn)
        if pol.get("stop_grant") == "是":
            conn.execute(
                "INSERT INTO naks(client_id, reason, at) VALUES (?,?,?)",
                (client_id, "止授中拒 Discover", now()),
            )
            log(conn, "拒授", f"client={client_id} 止授")
            return {"结果": "拒授", "说明": "止授中"}
        client = row(conn.execute("SELECT * FROM clients WHERE id=?", (client_id,)).fetchone())
        if not client:
            raise ValueError("无此客户端")
        pool_id = client["preferred_pool_id"] or 1
        pool = row(conn.execute("SELECT * FROM pools WHERE id=?", (pool_id,)).fetchone())
        ip = _pick_ip(conn, pool, client)
        if not ip:
            conn.execute(
                "INSERT INTO naks(client_id, reason, at) VALUES (?,?,?)",
                (client_id, "池耗尽", now()),
            )
            log(conn, "拒授", f"池耗尽 client={client_id}")
            return {"结果": "拒授", "说明": "池耗尽"}
        if pol.get("conflict_probe") == "是":
            # demo: host ending with 9 treated as conflict
            if ip.endswith(".9"):
                alt = _pick_ip(conn, pool, client)
                # mark .9 used fictively by inserting a phantom occupancy without lease
                conn.execute(
                    "INSERT OR REPLACE INTO occupancy(ip, lease_id, client_mac, state, at) VALUES (?,?,?,?,?)",
                    (ip, None, "冲突探测", "冲突", now()),
                )
                used = _used_hosts(conn, pool["id"])
                used.add(int(ip.rsplit(".", 1)[-1]))
                ip = None
                for host in range(pool["start_host"], pool["end_host"] + 1):
                    if host not in used:
                        ip = ip_from_pool(pool["network"], host)
                        break
                if not ip:
                    return {"结果": "拒授", "说明": "冲突后无空闲"}
        cur = conn.execute(
            "INSERT INTO offers(client_id, pool_id, ip, xid, state, at) VALUES (?,?,?,?,?,?)",
            (client_id, pool["id"], ip, xid, "待确认", now()),
        )
        oid = cur.lastrowid
        conn.execute(
            "INSERT INTO half_nego(client_id, offer_id, stage, state, at) VALUES (?,?,?,?,?)",
            (client_id, oid, "已Offer待Request", "进行中", now()),
        )
        log(conn, "索址", f"Discover→Offer {ip} xid={xid}")
        return {"结果": "完成", "OfferID": oid, "IP": ip, "XID": xid}


def request_ack(offer_id: int, requested_ip: str | None = None) -> dict:
    with db() as conn:
        pol = policy(conn)
        if pol.get("stop_grant") == "是":
            return {"结果": "拒授", "说明": "止授中"}
        off = row(conn.execute("SELECT * FROM offers WHERE id=?", (offer_id,)).fetchone())
        if not off or off["state"] != "待确认":
            raise ValueError("无有效 Offer")
        req_ip = requested_ip or off["ip"]
        if req_ip != off["ip"]:
            conn.execute(
                "INSERT INTO naks(client_id, reason, at) VALUES (?,?,?)",
                (off["client_id"], f"Request地址{req_ip}与Offer不符", now()),
            )
            conn.execute("UPDATE offers SET state='作废' WHERE id=?", (offer_id,))
            conn.execute(
                "UPDATE half_nego SET state='失败' WHERE offer_id=? AND state='进行中'",
                (offer_id,),
            )
            log(conn, "拒授", f"NAK offer={offer_id}")
            return {"结果": "拒授", "说明": "Request与Offer不符"}
        lease_sec = int(pol["lease_sec"])
        t1 = int(lease_sec * float(pol["t1_ratio"]))
        t2 = int(lease_sec * float(pol["t2_ratio"]))
        t0 = now()
        cur = conn.execute(
            """INSERT INTO leases(client_id, pool_id, ip, state, bound_at, t1_at, t2_at, expire_at, xid)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                off["client_id"],
                off["pool_id"],
                off["ip"],
                "绑定",
                t0,
                add_seconds(t0, t1),
                add_seconds(t0, t2),
                add_seconds(t0, lease_sec),
                off["xid"],
            ),
        )
        lid = cur.lastrowid
        client = row(conn.execute("SELECT * FROM clients WHERE id=?", (off["client_id"],)).fetchone())
        conn.execute(
            "INSERT OR REPLACE INTO occupancy(ip, lease_id, client_mac, state, at) VALUES (?,?,?,?,?)",
            (off["ip"], lid, client["mac"], "占用", t0),
        )
        conn.execute("UPDATE offers SET state='已Ack' WHERE id=?", (offer_id,))
        conn.execute(
            "UPDATE half_nego SET state='完成' WHERE offer_id=? AND state='进行中'",
            (offer_id,),
        )
        pending_new = conn.execute(
            "SELECT * FROM migrations WHERE client_id=? AND state='待重协商' ORDER BY id DESC LIMIT 1",
            (off["client_id"],),
        ).fetchone()
        if pending_new and pending_new["to_pool_id"] == off["pool_id"]:
            conn.execute(
                "UPDATE migrations SET state='已迁', new_lease_id=?, new_ip=?, note=? WHERE id=?",
                (lid, off["ip"], "强制：经重新 Discover→Ack 绑定", pending_new["id"]),
            )
            log(conn, "迁址完成", f"迁址#{pending_new['id']} 强制听法 新 lease={lid} ip={off['ip']} 经 Ack")
        log(conn, "授址", f"Ack lease={lid} ip={off['ip']}")
        return {"结果": "完成", "租约ID": lid, "IP": off["ip"]}


def renew(lease_id: int, kind: str = "T1") -> dict:
    with db() as conn:
        pol = policy(conn)
        lease = row(conn.execute("SELECT * FROM leases WHERE id=?", (lease_id,)).fetchone())
        if not lease or lease["state"] in ("已回收",):
            raise ValueError("无有效租约")
        if pol.get("early_renew") == "否" and kind == "提前":
            conn.execute(
                "INSERT INTO renewals(lease_id, kind, result, detail, at) VALUES (?,?,?,?,?)",
                (lease_id, kind, "拒绝", "禁止提前续租", now()),
            )
            log(conn, "续租", f"拒提前 lease={lease_id}")
            return {"结果": "拒绝", "说明": "禁止提前续租"}
        if pol.get("stop_grant") == "是" and lease["state"] == "绑定":
            # stop_grant blocks new grants; renew of bound still allowed unless we say otherwise
            pass
        lease_sec = int(pol["lease_sec"])
        t1 = int(lease_sec * float(pol["t1_ratio"]))
        t2 = int(lease_sec * float(pol["t2_ratio"]))
        t0 = now()
        conn.execute(
            "UPDATE leases SET state='续租中', bound_at=?, t1_at=?, t2_at=?, expire_at=? WHERE id=?",
            (t0, add_seconds(t0, t1), add_seconds(t0, t2), add_seconds(t0, lease_sec), lease_id),
        )
        conn.execute(
            "UPDATE leases SET state='绑定' WHERE id=?",
            (lease_id,),
        )
        conn.execute(
            "INSERT INTO renewals(lease_id, kind, result, detail, at) VALUES (?,?,?,?,?)",
            (lease_id, kind, "成功", f"新到期 {add_seconds(t0, lease_sec)}", t0),
        )
        log(conn, "续租", f"lease={lease_id} kind={kind}")
        return {"结果": "完成", "租约ID": lease_id, "到期": add_seconds(t0, lease_sec)}


def expire_reclaim(lease_id: int) -> dict:
    with db() as conn:
        lease = row(conn.execute("SELECT * FROM leases WHERE id=?", (lease_id,)).fetchone())
        if not lease:
            raise ValueError("无此租约")
        conn.execute("UPDATE leases SET state='已回收' WHERE id=?", (lease_id,))
        conn.execute("DELETE FROM occupancy WHERE lease_id=?", (lease_id,))
        log(conn, "回收", f"lease={lease_id} ip={lease['ip']}")
        return {"结果": "完成", "IP": lease["ip"]}


def abandon_half(half_id: int) -> dict:
    with db() as conn:
        h = row(conn.execute("SELECT * FROM half_nego WHERE id=?", (half_id,)).fetchone())
        if not h or h["state"] != "进行中":
            raise ValueError("无进行中半协商")
        if h["offer_id"]:
            conn.execute("UPDATE offers SET state='作废' WHERE id=?", (h["offer_id"],))
        conn.execute("UPDATE half_nego SET state='已放弃' WHERE id=?", (half_id,))
        log(conn, "半协商", f"放弃 half={half_id}")
        return {"结果": "完成"}


def verify_snapshot() -> dict:
    with db() as conn:
        leases = rows(
            conn.execute(
                "SELECT id, ip, state, client_id FROM leases WHERE state IN ('绑定','续租中','将到期')"
            ).fetchall()
        )
        occ = rows(conn.execute("SELECT * FROM occupancy").fetchall())
        occ_ips = {o["ip"] for o in occ if o["state"] == "占用"}
        lease_ips = {l["ip"] for l in leases}
        return {
            "授址绑定数": len(leases),
            "占用数": len(occ_ips),
            "仅授址有": sorted(lease_ips - occ_ips),
            "仅占用有": sorted(occ_ips - lease_ips),
            "对齐": lease_ips == occ_ips,
        }
