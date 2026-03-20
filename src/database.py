"""
database.py — SQLite battery fleet database with full history tracking.

Stores battery records, SOH test history, maintenance logs, and alerts.
Designed for local-first operation with OneDrive sync capability.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

# ─── Database path ────────────────────────────────────────────────────────

DEFAULT_DB_DIR = Path.home() / ".battery_soh"
DEFAULT_DB_NAME = "fleet.db"


def get_db_path(db_dir: Optional[Path] = None) -> Path:
    """Return path to the SQLite database, creating the directory if needed."""
    d = db_dir or DEFAULT_DB_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d / DEFAULT_DB_NAME


# ─── Schema ───────────────────────────────────────────────────────────────

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS batteries (
    battery_id      TEXT PRIMARY KEY,          -- e.g. "EXL120122", "BAT-007"
    nickname        TEXT DEFAULT '',            -- optional friendly name
    pack_type       TEXT DEFAULT 'P42A 6s3p',  -- pack configuration
    design_cap_mAh  REAL DEFAULT 12600,
    status          TEXT DEFAULT 'operational', -- operational | degrading | maintenance | retired
    location        TEXT DEFAULT '',            -- warehouse, field, drone assignment
    assigned_to     TEXT DEFAULT '',            -- drone ID or operator
    purchase_date   TEXT DEFAULT '',
    notes           TEXT DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS soh_tests (
    test_id         TEXT PRIMARY KEY,
    battery_id      TEXT NOT NULL,
    test_date       TEXT NOT NULL,              -- ISO 8601
    csv_filename    TEXT DEFAULT '',
    csv_path        TEXT DEFAULT '',

    -- SOH results (from soh_engine)
    soh_primary_pct     REAL,                  -- best available SOH
    soh_method          TEXT DEFAULT '',        -- 'coulomb_counting' | 'delta_soc' | 'regression'
    soh_cc_pct          REAL,                  -- full-cycle Coulomb counting
    soh_delta_soc_pct   REAL,                  -- ΔSOC method
    soh_regression_pct  REAL,                  -- regression fallback
    q_measured_mAh      REAL,

    -- Measurements
    v_ocv_cell          REAL,                  -- V/cell
    v_ocv_end_cell      REAL,                  -- post-discharge OCV
    r_dc_cell_mOhm     REAL,
    surge_mV            REAL,
    i_stable_A          REAL,
    soc_start_pct       REAL,
    soc_end_pct         REAL,
    delta_soc_pct       REAL,

    -- Cell balance
    cell_voltages       TEXT DEFAULT '[]',     -- JSON array
    max_imbalance_mV    REAL,

    -- Metadata
    window_confidence   TEXT DEFAULT '',
    notes               TEXT DEFAULT '[]',     -- JSON array of engine notes
    operator            TEXT DEFAULT '',
    created_at          TEXT NOT NULL,

    FOREIGN KEY (battery_id) REFERENCES batteries(battery_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS maintenance_logs (
    log_id          TEXT PRIMARY KEY,
    battery_id      TEXT NOT NULL,
    log_date        TEXT NOT NULL,
    maint_type      TEXT NOT NULL,              -- 'inspection' | 'balance' | 'deep_cycle' | 'repair' | 'retirement'
    description     TEXT DEFAULT '',
    operator        TEXT DEFAULT '',
    next_due_date   TEXT DEFAULT '',            -- when next maintenance is due
    created_at      TEXT NOT NULL,

    FOREIGN KEY (battery_id) REFERENCES batteries(battery_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id        TEXT PRIMARY KEY,
    battery_id      TEXT NOT NULL,
    alert_type      TEXT NOT NULL,              -- 'low_soh' | 'high_resistance' | 'imbalance' | 'overdue_maint' | 'retirement'
    severity        TEXT DEFAULT 'standard',    -- 'critical' | 'urgent' | 'standard' | 'info'
    message         TEXT NOT NULL,
    is_resolved     INTEGER DEFAULT 0,
    resolved_at     TEXT DEFAULT '',
    created_at      TEXT NOT NULL,

    FOREIGN KEY (battery_id) REFERENCES batteries(battery_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS app_settings (
    key             TEXT PRIMARY KEY,
    value           TEXT NOT NULL
);

-- Indexes for fast queries
CREATE INDEX IF NOT EXISTS idx_soh_tests_battery ON soh_tests(battery_id);
CREATE INDEX IF NOT EXISTS idx_soh_tests_date ON soh_tests(test_date);
CREATE INDEX IF NOT EXISTS idx_maintenance_battery ON maintenance_logs(battery_id);
CREATE INDEX IF NOT EXISTS idx_alerts_battery ON alerts(battery_id);
CREATE INDEX IF NOT EXISTS idx_alerts_resolved ON alerts(is_resolved);
CREATE INDEX IF NOT EXISTS idx_batteries_status ON batteries(status);
"""


# ─── Database Manager ─────────────────────────────────────────────────────


class FleetDatabase:
    """SQLite database manager for the battery fleet."""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or get_db_path()
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self._create_tables()

    def _create_tables(self):
        self.conn.executescript(SCHEMA_SQL)
        self.conn.commit()

    def close(self):
        self.conn.close()

    # ── Battery CRUD ──────────────────────────────────────────────────────

    def add_battery(self, battery_id: str, **kwargs) -> bool:
        """Add a new battery. Returns False if ID already exists."""
        now = datetime.now().isoformat()
        try:
            self.conn.execute(
                """INSERT INTO batteries (battery_id, nickname, pack_type,
                   design_cap_mAh, status, location, assigned_to,
                   purchase_date, notes, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    battery_id.strip(),
                    kwargs.get("nickname", ""),
                    kwargs.get("pack_type", "P42A 6s3p"),
                    kwargs.get("design_cap_mAh", 12600),
                    kwargs.get("status", "operational"),
                    kwargs.get("location", ""),
                    kwargs.get("assigned_to", ""),
                    kwargs.get("purchase_date", ""),
                    kwargs.get("notes", ""),
                    now, now,
                ),
            )
            self.conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def battery_exists(self, battery_id: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM batteries WHERE battery_id = ?", (battery_id.strip(),)
        ).fetchone()
        return row is not None

    def get_battery(self, battery_id: str) -> Optional[dict]:
        row = self.conn.execute(
            "SELECT * FROM batteries WHERE battery_id = ?", (battery_id.strip(),)
        ).fetchone()
        return dict(row) if row else None

    def update_battery(self, battery_id: str, **kwargs) -> bool:
        """Update battery fields. Only updates provided kwargs."""
        if not self.battery_exists(battery_id):
            return False
        kwargs["updated_at"] = datetime.now().isoformat()
        sets = ", ".join(f"{k} = ?" for k in kwargs)
        vals = list(kwargs.values()) + [battery_id.strip()]
        self.conn.execute(f"UPDATE batteries SET {sets} WHERE battery_id = ?", vals)
        self.conn.commit()
        return True

    def delete_battery(self, battery_id: str) -> bool:
        if not self.battery_exists(battery_id):
            return False
        self.conn.execute("DELETE FROM batteries WHERE battery_id = ?", (battery_id.strip(),))
        self.conn.commit()
        return True

    def list_batteries(
        self,
        status: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: str = "battery_id",
        sort_dir: str = "ASC",
        limit: int = 500,
        offset: int = 0,
    ) -> list[dict]:
        """List batteries with optional filtering and pagination."""
        query = "SELECT * FROM batteries WHERE 1=1"
        params: list = []

        if status and status != "all":
            query += " AND status = ?"
            params.append(status)

        if search:
            query += " AND (battery_id LIKE ? OR nickname LIKE ? OR location LIKE ? OR assigned_to LIKE ?)"
            s = f"%{search}%"
            params.extend([s, s, s, s])

        allowed_sorts = {"battery_id", "status", "created_at", "updated_at", "nickname", "location"}
        if sort_by not in allowed_sorts:
            sort_by = "battery_id"
        sort_dir = "DESC" if sort_dir.upper() == "DESC" else "ASC"

        query += f" ORDER BY {sort_by} {sort_dir} LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        rows = self.conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def count_batteries(self, status: Optional[str] = None) -> int:
        if status and status != "all":
            row = self.conn.execute(
                "SELECT COUNT(*) as cnt FROM batteries WHERE status = ?", (status,)
            ).fetchone()
        else:
            row = self.conn.execute("SELECT COUNT(*) as cnt FROM batteries").fetchone()
        return row["cnt"]

    # ── SOH Test CRUD ─────────────────────────────────────────────────────

    def add_soh_test(self, battery_id: str, result_dict: dict) -> str:
        """
        Store an SOH test result. Returns test_id.
        result_dict should contain keys matching soh_tests columns.
        """
        test_id = str(uuid.uuid4())[:12]
        now = datetime.now().isoformat()

        self.conn.execute(
            """INSERT INTO soh_tests (
                test_id, battery_id, test_date, csv_filename, csv_path,
                soh_primary_pct, soh_method,
                soh_cc_pct, soh_delta_soc_pct, soh_regression_pct, q_measured_mAh,
                v_ocv_cell, v_ocv_end_cell, r_dc_cell_mOhm, surge_mV, i_stable_A,
                soc_start_pct, soc_end_pct, delta_soc_pct,
                cell_voltages, max_imbalance_mV,
                window_confidence, notes, operator, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                test_id,
                battery_id.strip(),
                result_dict.get("test_date", now),
                result_dict.get("csv_filename", ""),
                result_dict.get("csv_path", ""),
                result_dict.get("soh_primary_pct"),
                result_dict.get("soh_method", ""),
                result_dict.get("soh_cc_pct"),
                result_dict.get("soh_delta_soc_pct"),
                result_dict.get("soh_regression_pct"),
                result_dict.get("q_measured_mAh"),
                result_dict.get("v_ocv_cell"),
                result_dict.get("v_ocv_end_cell"),
                result_dict.get("r_dc_cell_mOhm"),
                result_dict.get("surge_mV"),
                result_dict.get("i_stable_A"),
                result_dict.get("soc_start_pct"),
                result_dict.get("soc_end_pct"),
                result_dict.get("delta_soc_pct"),
                json.dumps(result_dict.get("cell_voltages", [])),
                result_dict.get("max_imbalance_mV"),
                result_dict.get("window_confidence", ""),
                json.dumps(result_dict.get("notes", [])),
                result_dict.get("operator", ""),
                now,
            ),
        )
        self.conn.commit()

        # Update battery status based on SOH
        soh = result_dict.get("soh_primary_pct")
        if soh is not None:
            if soh < 60:
                self.update_battery(battery_id, status="retired")
            elif soh < 70:
                self.update_battery(battery_id, status="maintenance")
            elif soh < 85:
                self.update_battery(battery_id, status="degrading")
            # Auto-generate alerts
            self._check_soh_alerts(battery_id, result_dict)

        return test_id

    def get_latest_soh(self, battery_id: str) -> Optional[dict]:
        """Get the most recent SOH test for a battery."""
        row = self.conn.execute(
            "SELECT * FROM soh_tests WHERE battery_id = ? ORDER BY test_date DESC LIMIT 1",
            (battery_id.strip(),),
        ).fetchone()
        if row:
            d = dict(row)
            d["cell_voltages"] = json.loads(d.get("cell_voltages", "[]"))
            d["notes"] = json.loads(d.get("notes", "[]"))
            return d
        return None

    def get_soh_history(self, battery_id: str, limit: int = 100) -> list[dict]:
        """Get all SOH test history for a battery, newest first."""
        rows = self.conn.execute(
            "SELECT * FROM soh_tests WHERE battery_id = ? ORDER BY test_date DESC LIMIT ?",
            (battery_id.strip(), limit),
        ).fetchall()
        results = []
        for row in rows:
            d = dict(row)
            d["cell_voltages"] = json.loads(d.get("cell_voltages", "[]"))
            d["notes"] = json.loads(d.get("notes", "[]"))
            results.append(d)
        return results

    def get_all_latest_soh(self) -> list[dict]:
        """Get the latest SOH test for every battery (for dashboard)."""
        rows = self.conn.execute(
            """SELECT s.* FROM soh_tests s
               INNER JOIN (
                   SELECT battery_id, MAX(test_date) as max_date
                   FROM soh_tests GROUP BY battery_id
               ) latest ON s.battery_id = latest.battery_id
                       AND s.test_date = latest.max_date"""
        ).fetchall()
        results = []
        for row in rows:
            d = dict(row)
            d["cell_voltages"] = json.loads(d.get("cell_voltages", "[]"))
            d["notes"] = json.loads(d.get("notes", "[]"))
            results.append(d)
        return results

    # ── Fleet-wide analytics ──────────────────────────────────────────────

    def get_fleet_stats(self) -> dict:
        """Compute fleet-wide KPIs from latest SOH tests."""
        total = self.count_batteries()
        by_status = {}
        for st in ("operational", "degrading", "maintenance", "retired"):
            by_status[st] = self.count_batteries(status=st)

        latest = self.get_all_latest_soh()
        soh_values = [t["soh_primary_pct"] for t in latest if t.get("soh_primary_pct")]
        rdc_values = [t["r_dc_cell_mOhm"] for t in latest if t.get("r_dc_cell_mOhm")]
        imb_values = [t["max_imbalance_mV"] for t in latest if t.get("max_imbalance_mV")]

        avg_soh = sum(soh_values) / len(soh_values) if soh_values else None
        min_soh = min(soh_values) if soh_values else None
        max_soh = max(soh_values) if soh_values else None
        avg_rdc = sum(rdc_values) / len(rdc_values) if rdc_values else None

        # SOH distribution buckets
        soh_dist = {"excellent": 0, "good": 0, "fair": 0, "poor": 0, "critical": 0}
        for s in soh_values:
            if s >= 90:
                soh_dist["excellent"] += 1
            elif s >= 80:
                soh_dist["good"] += 1
            elif s >= 70:
                soh_dist["fair"] += 1
            elif s >= 60:
                soh_dist["poor"] += 1
            else:
                soh_dist["critical"] += 1

        # Unresolved alerts
        alert_count = self.conn.execute(
            "SELECT COUNT(*) as cnt FROM alerts WHERE is_resolved = 0"
        ).fetchone()["cnt"]

        # Batteries needing test (no test in last 30 days)
        cutoff = (datetime.now() - timedelta(days=30)).isoformat()
        tested_ids = {r["battery_id"] for r in latest if r.get("test_date", "") > cutoff}
        all_ids = {r["battery_id"] for r in self.list_batteries(limit=10000)}
        needs_test = len(all_ids - tested_ids)

        return {
            "total_batteries": total,
            "by_status": by_status,
            "tested_count": len(soh_values),
            "avg_soh": round(avg_soh, 1) if avg_soh else None,
            "min_soh": round(min_soh, 1) if min_soh else None,
            "max_soh": round(max_soh, 1) if max_soh else None,
            "avg_rdc_mOhm": round(avg_rdc, 1) if avg_rdc else None,
            "soh_distribution": soh_dist,
            "active_alerts": alert_count,
            "needs_test_count": needs_test,
        }

    def get_batteries_with_latest_soh(
        self,
        status: Optional[str] = None,
        soh_min: Optional[float] = None,
        soh_max: Optional[float] = None,
        search: Optional[str] = None,
        sort_by: str = "battery_id",
        sort_dir: str = "ASC",
        limit: int = 500,
        offset: int = 0,
    ) -> list[dict]:
        """Get batteries joined with their latest SOH test data."""
        query = """
            SELECT b.*,
                   s.soh_primary_pct, s.soh_method, s.soh_cc_pct,
                   s.soh_delta_soc_pct, s.soh_regression_pct,
                   s.r_dc_cell_mOhm, s.max_imbalance_mV,
                   s.test_date as last_test_date, s.q_measured_mAh
            FROM batteries b
            LEFT JOIN (
                SELECT st.* FROM soh_tests st
                INNER JOIN (
                    SELECT battery_id, MAX(test_date) as max_date
                    FROM soh_tests GROUP BY battery_id
                ) latest ON st.battery_id = latest.battery_id
                        AND st.test_date = latest.max_date
            ) s ON b.battery_id = s.battery_id
            WHERE 1=1
        """
        params: list = []

        if status and status != "all":
            query += " AND b.status = ?"
            params.append(status)

        if soh_min is not None:
            query += " AND (s.soh_primary_pct >= ? OR s.soh_primary_pct IS NULL)"
            params.append(soh_min)
        if soh_max is not None:
            query += " AND (s.soh_primary_pct <= ? OR s.soh_primary_pct IS NULL)"
            params.append(soh_max)

        if search:
            query += " AND (b.battery_id LIKE ? OR b.nickname LIKE ? OR b.location LIKE ? OR b.assigned_to LIKE ?)"
            s = f"%{search}%"
            params.extend([s, s, s, s])

        # Sort mapping
        sort_map = {
            "battery_id": "b.battery_id",
            "status": "b.status",
            "soh": "s.soh_primary_pct",
            "last_test": "s.test_date",
            "r_dc": "s.r_dc_cell_mOhm",
            "imbalance": "s.max_imbalance_mV",
            "location": "b.location",
        }
        sort_col = sort_map.get(sort_by, "b.battery_id")
        sort_dir = "DESC" if sort_dir.upper() == "DESC" else "ASC"

        query += f" ORDER BY {sort_col} {sort_dir} LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        rows = self.conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ── Maintenance CRUD ──────────────────────────────────────────────────

    def add_maintenance_log(self, battery_id: str, maint_type: str, **kwargs) -> str:
        log_id = str(uuid.uuid4())[:12]
        now = datetime.now().isoformat()
        self.conn.execute(
            """INSERT INTO maintenance_logs
               (log_id, battery_id, log_date, maint_type, description,
                operator, next_due_date, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                log_id,
                battery_id.strip(),
                kwargs.get("log_date", now),
                maint_type,
                kwargs.get("description", ""),
                kwargs.get("operator", ""),
                kwargs.get("next_due_date", ""),
                now,
            ),
        )
        self.conn.commit()
        return log_id

    def get_maintenance_history(self, battery_id: str, limit: int = 50) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM maintenance_logs WHERE battery_id = ? ORDER BY log_date DESC LIMIT ?",
            (battery_id.strip(), limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_overdue_maintenance(self) -> list[dict]:
        """Get all batteries with overdue maintenance."""
        now = datetime.now().isoformat()
        rows = self.conn.execute(
            """SELECT m.*, b.status, b.nickname FROM maintenance_logs m
               JOIN batteries b ON m.battery_id = b.battery_id
               WHERE m.next_due_date != '' AND m.next_due_date < ?
               AND b.status != 'retired'
               ORDER BY m.next_due_date ASC""",
            (now,),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_upcoming_maintenance(self, days: int = 30) -> list[dict]:
        """Get maintenance due within N days."""
        now = datetime.now().isoformat()
        cutoff = (datetime.now() + timedelta(days=days)).isoformat()
        rows = self.conn.execute(
            """SELECT m.*, b.status, b.nickname FROM maintenance_logs m
               JOIN batteries b ON m.battery_id = b.battery_id
               WHERE m.next_due_date != '' AND m.next_due_date >= ? AND m.next_due_date <= ?
               AND b.status != 'retired'
               ORDER BY m.next_due_date ASC""",
            (now, cutoff),
        ).fetchall()
        return [dict(r) for r in rows]

    # ── Alerts ────────────────────────────────────────────────────────────

    def add_alert(self, battery_id: str, alert_type: str, severity: str, message: str) -> str:
        alert_id = str(uuid.uuid4())[:12]
        now = datetime.now().isoformat()
        self.conn.execute(
            """INSERT INTO alerts (alert_id, battery_id, alert_type, severity, message, created_at)
               VALUES (?,?,?,?,?,?)""",
            (alert_id, battery_id.strip(), alert_type, severity, message, now),
        )
        self.conn.commit()
        return alert_id

    def resolve_alert(self, alert_id: str):
        self.conn.execute(
            "UPDATE alerts SET is_resolved = 1, resolved_at = ? WHERE alert_id = ?",
            (datetime.now().isoformat(), alert_id),
        )
        self.conn.commit()

    def get_active_alerts(self, battery_id: Optional[str] = None, limit: int = 100) -> list[dict]:
        if battery_id:
            rows = self.conn.execute(
                "SELECT * FROM alerts WHERE battery_id = ? AND is_resolved = 0 ORDER BY created_at DESC LIMIT ?",
                (battery_id.strip(), limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """SELECT a.*, b.nickname FROM alerts a
                   JOIN batteries b ON a.battery_id = b.battery_id
                   WHERE a.is_resolved = 0 ORDER BY
                   CASE a.severity
                       WHEN 'critical' THEN 1
                       WHEN 'urgent' THEN 2
                       WHEN 'standard' THEN 3
                       ELSE 4
                   END, a.created_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def _check_soh_alerts(self, battery_id: str, result: dict):
        """Auto-generate alerts based on SOH test results."""
        soh = result.get("soh_primary_pct")
        rdc = result.get("r_dc_cell_mOhm")
        imb = result.get("max_imbalance_mV")

        if soh is not None:
            if soh < 60:
                self.add_alert(battery_id, "retirement", "critical",
                               f"SOH critically low at {soh:.1f}% — schedule retirement")
            elif soh < 70:
                self.add_alert(battery_id, "low_soh", "urgent",
                               f"SOH below 70% at {soh:.1f}% — limited missions only")
            elif soh < 80:
                self.add_alert(battery_id, "low_soh", "standard",
                               f"SOH declining at {soh:.1f}% — monitor closely")

        if rdc is not None and rdc > 50:
            self.add_alert(battery_id, "high_resistance", "urgent",
                           f"High internal resistance: {rdc:.1f} mΩ/cell — check connections")

        if imb is not None and imb > 50:
            sev = "critical" if imb > 100 else "urgent"
            self.add_alert(battery_id, "imbalance", sev,
                           f"Cell imbalance: {imb:.0f} mV — BMS balancing needed")

    # ── Settings ──────────────────────────────────────────────────────────

    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute(
            "SELECT value FROM app_settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str):
        self.conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)",
            (key, value),
        )
        self.conn.commit()

    # ── Export ─────────────────────────────────────────────────────────────

    def export_fleet_json(self) -> dict:
        """Export entire fleet database as JSON (for OneDrive sync)."""
        batteries = self.list_batteries(limit=100000)
        tests = []
        for b in batteries:
            tests.extend(self.get_soh_history(b["battery_id"], limit=10000))
        maint = []
        for b in batteries:
            maint.extend(self.get_maintenance_history(b["battery_id"], limit=10000))
        alerts = self.conn.execute("SELECT * FROM alerts").fetchall()

        return {
            "export_date": datetime.now().isoformat(),
            "batteries": batteries,
            "soh_tests": tests,
            "maintenance_logs": maint,
            "alerts": [dict(a) for a in alerts],
        }

    def import_fleet_json(self, data: dict, merge: bool = True):
        """Import fleet data from JSON. If merge=True, only adds new records."""
        for b in data.get("batteries", []):
            if merge and self.battery_exists(b["battery_id"]):
                continue
            self.add_battery(b["battery_id"], **{k: v for k, v in b.items() if k != "battery_id"})

        for t in data.get("soh_tests", []):
            if merge:
                existing = self.conn.execute(
                    "SELECT 1 FROM soh_tests WHERE test_id = ?", (t["test_id"],)
                ).fetchone()
                if existing:
                    continue
            self.conn.execute(
                """INSERT OR IGNORE INTO soh_tests (
                    test_id, battery_id, test_date, csv_filename, csv_path,
                    soh_primary_pct, soh_method,
                    soh_cc_pct, soh_delta_soc_pct, soh_regression_pct, q_measured_mAh,
                    v_ocv_cell, v_ocv_end_cell, r_dc_cell_mOhm, surge_mV, i_stable_A,
                    soc_start_pct, soc_end_pct, delta_soc_pct,
                    cell_voltages, max_imbalance_mV,
                    window_confidence, notes, operator, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    t.get("test_id", str(uuid.uuid4())[:12]),
                    t["battery_id"], t.get("test_date", ""),
                    t.get("csv_filename", ""), t.get("csv_path", ""),
                    t.get("soh_primary_pct"), t.get("soh_method", ""),
                    t.get("soh_cc_pct"), t.get("soh_delta_soc_pct"),
                    t.get("soh_regression_pct"), t.get("q_measured_mAh"),
                    t.get("v_ocv_cell"), t.get("v_ocv_end_cell"),
                    t.get("r_dc_cell_mOhm"), t.get("surge_mV"),
                    t.get("i_stable_A"), t.get("soc_start_pct"),
                    t.get("soc_end_pct"), t.get("delta_soc_pct"),
                    json.dumps(t.get("cell_voltages", [])),
                    t.get("max_imbalance_mV"), t.get("window_confidence", ""),
                    json.dumps(t.get("notes", [])), t.get("operator", ""),
                    t.get("created_at", datetime.now().isoformat()),
                ),
            )
        self.conn.commit()

    # ── Excel Import / Export ─────────────────────────────────────────────

    def export_to_excel(self, path: str) -> dict:
        """
        Export entire fleet database to a formatted Excel workbook.
        Returns summary dict: {batteries, tests, maintenance, alerts}.
        """
        from openpyxl import Workbook
        from openpyxl.styles import (
            Font, PatternFill, Alignment, Border, Side, GradientFill
        )
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        wb.remove(wb.active)  # remove default sheet

        # ── Style helpers ──────────────────────────────────────────────
        HDR_BG   = "1E2A3A"
        HDR_FONT = Font(name="Calibri", bold=True, color="FFFFFF", size=10)
        ROW_FONT = Font(name="Calibri", size=10)
        ALT_FILL = PatternFill("solid", fgColor="1A2332")
        NORM_FILL= PatternFill("solid", fgColor="141B27")
        BORDER_SIDE = Side(style="thin", color="2D3F55")
        CELL_BORDER = Border(
            left=BORDER_SIDE, right=BORDER_SIDE,
            top=BORDER_SIDE, bottom=BORDER_SIDE
        )

        STATUS_COLORS = {
            "operational": "2ECC71", "degrading": "F39C12",
            "maintenance": "E67E22", "retired": "E74C3C",
        }

        def style_header(ws, headers, col_widths=None):
            ws.row_dimensions[1].height = 22
            for col_idx, h in enumerate(headers, 1):
                cell = ws.cell(row=1, column=col_idx, value=h)
                cell.font = HDR_FONT
                cell.fill = PatternFill("solid", fgColor=HDR_BG)
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border = CELL_BORDER
                if col_widths and col_idx - 1 < len(col_widths):
                    ws.column_dimensions[get_column_letter(col_idx)].width = col_widths[col_idx - 1]

        def style_row(ws, row_idx, n_cols, alt=False):
            fill = ALT_FILL if alt else NORM_FILL
            for col_idx in range(1, n_cols + 1):
                cell = ws.cell(row=row_idx, column=col_idx)
                cell.font = ROW_FONT
                cell.fill = fill
                cell.border = CELL_BORDER
                cell.alignment = Alignment(vertical="center")

        def safe(v):
            if v is None:
                return ""
            if isinstance(v, float):
                return round(v, 3)
            return v

        # ── Sheet 1: Batteries ─────────────────────────────────────────
        ws_bat = wb.create_sheet("Batteries")
        ws_bat.sheet_properties.tabColor = "4F8CFF"
        bat_headers = [
            "Battery ID", "Nickname", "Pack Type", "Design Cap (mAh)",
            "Status", "Location", "Assigned To", "Purchase Date",
            "Notes", "Created", "Updated"
        ]
        bat_widths = [14, 14, 14, 16, 14, 16, 14, 14, 24, 20, 20]
        style_header(ws_bat, bat_headers, bat_widths)

        batteries = self.list_batteries(limit=100000)
        for ri, b in enumerate(batteries, 2):
            row_data = [
                b["battery_id"], b.get("nickname", ""), b.get("pack_type", ""),
                safe(b.get("design_cap_mAh")), b.get("status", ""),
                b.get("location", ""), b.get("assigned_to", ""),
                b.get("purchase_date", ""), b.get("notes", ""),
                b.get("created_at", ""), b.get("updated_at", ""),
            ]
            style_row(ws_bat, ri, len(bat_headers), alt=(ri % 2 == 0))
            for ci, val in enumerate(row_data, 1):
                cell = ws_bat.cell(row=ri, column=ci, value=val)
            # Colour status cell
            status_val = b.get("status", "")
            if status_val in STATUS_COLORS:
                ws_bat.cell(row=ri, column=5).font = Font(
                    name="Calibri", size=10, bold=True,
                    color=STATUS_COLORS[status_val]
                )
        ws_bat.freeze_panes = "A2"

        # ── Sheet 2: SOH History ───────────────────────────────────────
        ws_soh = wb.create_sheet("SOH History")
        ws_soh.sheet_properties.tabColor = "2ECC71"
        soh_headers = [
            "Test ID", "Battery ID", "Test Date", "SOH % (Primary)", "Method",
            "SOH CC %", "SOH ΔSOC %", "SOH Regression %", "Q Measured (mAh)",
            "OCV Cell (V)", "OCV End Cell (V)", "R_DC (mΩ/cell)", "Surge (mV)",
            "I Stable (A)", "SOC Start %", "SOC End %", "ΔSOC %",
            "Max Imbalance (mV)", "Cell Voltages (JSON)", "Confidence",
            "Operator", "Notes", "CSV File", "Created"
        ]
        soh_widths = [14,12,20,14,18,10,12,16,16,14,16,14,12,12,12,12,10,16,30,14,14,30,24,20]
        style_header(ws_soh, soh_headers, soh_widths)

        all_tests = []
        for b in batteries:
            all_tests.extend(self.get_soh_history(b["battery_id"], limit=100000))
        # Sort newest first
        all_tests.sort(key=lambda t: t.get("test_date", ""), reverse=True)

        for ri, t in enumerate(all_tests, 2):
            soh_val = t.get("soh_primary_pct")
            row_data = [
                t.get("test_id", ""), t.get("battery_id", ""), t.get("test_date", ""),
                safe(soh_val), t.get("soh_method", ""),
                safe(t.get("soh_cc_pct")), safe(t.get("soh_delta_soc_pct")),
                safe(t.get("soh_regression_pct")), safe(t.get("q_measured_mAh")),
                safe(t.get("v_ocv_cell")), safe(t.get("v_ocv_end_cell")),
                safe(t.get("r_dc_cell_mOhm")), safe(t.get("surge_mV")),
                safe(t.get("i_stable_A")), safe(t.get("soc_start_pct")),
                safe(t.get("soc_end_pct")), safe(t.get("delta_soc_pct")),
                safe(t.get("max_imbalance_mV")),
                json.dumps(t.get("cell_voltages", [])) if t.get("cell_voltages") else "",
                t.get("window_confidence", ""), t.get("operator", ""),
                json.dumps(t.get("notes", [])) if t.get("notes") else "",
                t.get("csv_filename", ""), t.get("created_at", ""),
            ]
            style_row(ws_soh, ri, len(soh_headers), alt=(ri % 2 == 0))
            for ci, val in enumerate(row_data, 1):
                ws_soh.cell(row=ri, column=ci, value=val)
            # Colour SOH cell
            if soh_val is not None:
                soh_color = (
                    "2ECC71" if soh_val >= 85 else
                    "F1C40F" if soh_val >= 70 else
                    "E67E22" if soh_val >= 60 else "E74C3C"
                )
                ws_soh.cell(row=ri, column=4).font = Font(
                    name="Calibri", size=10, bold=True, color=soh_color
                )
        ws_soh.freeze_panes = "A2"

        # ── Sheet 3: Maintenance Logs ──────────────────────────────────
        ws_maint = wb.create_sheet("Maintenance")
        ws_maint.sheet_properties.tabColor = "F39C12"
        maint_headers = [
            "Log ID", "Battery ID", "Date", "Type",
            "Description", "Operator", "Next Due Date", "Created"
        ]
        maint_widths = [14, 12, 20, 18, 36, 14, 20, 20]
        style_header(ws_maint, maint_headers, maint_widths)

        all_maint = []
        for b in batteries:
            all_maint.extend(self.get_maintenance_history(b["battery_id"], limit=100000))
        all_maint.sort(key=lambda m: m.get("log_date", ""), reverse=True)

        for ri, m in enumerate(all_maint, 2):
            row_data = [
                m.get("log_id", ""), m.get("battery_id", ""), m.get("log_date", ""),
                m.get("maint_type", ""), m.get("description", ""),
                m.get("operator", ""), m.get("next_due_date", ""),
                m.get("created_at", ""),
            ]
            style_row(ws_maint, ri, len(maint_headers), alt=(ri % 2 == 0))
            for ci, val in enumerate(row_data, 1):
                ws_maint.cell(row=ri, column=ci, value=val)
        ws_maint.freeze_panes = "A2"

        # ── Sheet 4: Alerts ────────────────────────────────────────────
        ws_alert = wb.create_sheet("Alerts")
        ws_alert.sheet_properties.tabColor = "E74C3C"
        alert_headers = [
            "Alert ID", "Battery ID", "Type", "Severity",
            "Message", "Resolved", "Resolved At", "Created"
        ]
        alert_widths = [14, 12, 16, 12, 40, 10, 20, 20]
        style_header(ws_alert, alert_headers, alert_widths)

        all_alerts = self.conn.execute(
            "SELECT * FROM alerts ORDER BY created_at DESC"
        ).fetchall()
        SEV_COLORS = {"critical": "E74C3C", "urgent": "E67E22", "standard": "F1C40F", "info": "3498DB"}
        for ri, a in enumerate(all_alerts, 2):
            a = dict(a)
            row_data = [
                a.get("alert_id", ""), a.get("battery_id", ""),
                a.get("alert_type", ""), a.get("severity", ""),
                a.get("message", ""), "Yes" if a.get("is_resolved") else "No",
                a.get("resolved_at", ""), a.get("created_at", ""),
            ]
            style_row(ws_alert, ri, len(alert_headers), alt=(ri % 2 == 0))
            for ci, val in enumerate(row_data, 1):
                ws_alert.cell(row=ri, column=ci, value=val)
            sev = a.get("severity", "")
            if sev in SEV_COLORS:
                ws_alert.cell(row=ri, column=4).font = Font(
                    name="Calibri", size=10, bold=True, color=SEV_COLORS[sev]
                )
        ws_alert.freeze_panes = "A2"

        # ── Sheet 5: Instructions ──────────────────────────────────────
        ws_info = wb.create_sheet("Instructions")
        ws_info.sheet_properties.tabColor = "95A5A6"
        ws_info.column_dimensions["A"].width = 80

        info_lines = [
            ("AEREO BATTERY FLEET — SHARED DATA FILE", True),
            ("", False),
            ("HOW TO USE THIS FILE", True),
            ("", False),
            ("1. DOWNLOAD  →  Download this file from the shared OneDrive folder", False),
            ("2. IMPORT    →  Open the SOH Tool app → Settings → Import Fleet Excel → select this file", False),
            ("3. WORK      →  Use the app normally: analyse batteries, log maintenance, view dashboard", False),
            ("4. EXPORT    →  When done, go to Settings → Export Fleet Excel → save the file", False),
            ("5. UPLOAD    →  Upload the exported file back to OneDrive, replacing this file", False),
            ("", False),
            ("IMPORTANT NOTES", True),
            ("", False),
            ("⚠  Only one person should use the app at a time to avoid overwriting each other's data.", False),
            ("⚠  Always export and upload BEFORE telling someone else they can use the app.", False),
            ("⚠  Do not manually edit the other sheets — the app manages all data.", False),
            ("⚠  Keep the filename the same: AereoFleet_BatteryDatabase.xlsx", False),
            ("", False),
            ("SHEET OVERVIEW", True),
            ("", False),
            ("  Batteries      — All registered battery units and their current status", False),
            ("  SOH History    — Every SOH test result (full history, newest first)", False),
            ("  Maintenance    — All maintenance log entries and upcoming due dates", False),
            ("  Alerts         — System-generated alerts (low SOH, high resistance, imbalance)", False),
            ("  Instructions   — This sheet (do not delete)", False),
            ("", False),
            (f"Last exported: {datetime.now().strftime('%Y-%m-%d %H:%M')}", False),
            (f"Total batteries: {len(batteries)}", False),
            (f"Total SOH tests: {len(all_tests)}", False),
        ]

        for ri, (text, bold) in enumerate(info_lines, 1):
            cell = ws_info.cell(row=ri, column=1, value=text)
            cell.font = Font(
                name="Calibri",
                bold=bold,
                size=13 if bold else 11,
                color="4F8CFF" if bold else "C8D8E8",
            )
            cell.fill = PatternFill("solid", fgColor="0F1117")
            ws_info.row_dimensions[ri].height = 20 if text else 8

        # Dark background for whole instructions sheet
        for row in ws_info.iter_rows(min_row=1, max_row=40, min_col=1, max_col=5):
            for cell in row:
                if cell.value is None:
                    cell.fill = PatternFill("solid", fgColor="0F1117")

        wb.save(path)

        return {
            "batteries": len(batteries),
            "tests": len(all_tests),
            "maintenance": len(all_maint),
            "alerts": len(all_alerts),
            "path": path,
        }

    def import_from_excel(self, path: str) -> dict:
        """
        Import fleet data from an Excel workbook produced by export_to_excel().
        Merges data — existing records (by ID) are not overwritten.
        Returns summary: {imported_batteries, imported_tests, imported_maintenance, skipped}.
        """
        from openpyxl import load_workbook

        wb = load_workbook(path, read_only=True, data_only=True)
        imported_batteries = imported_tests = imported_maint = skipped = 0

        # ── Batteries sheet ────────────────────────────────────────────
        if "Batteries" in wb.sheetnames:
            ws = wb["Batteries"]
            headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row[0]:
                    continue
                data = dict(zip(headers, row))
                bid = str(data.get("Battery ID", "")).strip()
                if not bid:
                    continue
                if self.battery_exists(bid):
                    skipped += 1
                    continue
                self.add_battery(
                    bid,
                    nickname=data.get("Nickname") or "",
                    pack_type=data.get("Pack Type") or "P42A 6s3p",
                    design_cap_mAh=data.get("Design Cap (mAh)") or 12600,
                    status=data.get("Status") or "operational",
                    location=data.get("Location") or "",
                    assigned_to=data.get("Assigned To") or "",
                    purchase_date=str(data.get("Purchase Date") or ""),
                    notes=data.get("Notes") or "",
                )
                imported_batteries += 1

        # ── SOH History sheet ──────────────────────────────────────────
        if "SOH History" in wb.sheetnames:
            ws = wb["SOH History"]
            headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row[0]:
                    continue
                data = dict(zip(headers, row))
                test_id = str(data.get("Test ID", "")).strip()
                bid = str(data.get("Battery ID", "")).strip()
                if not test_id or not bid:
                    continue
                # Ensure battery exists
                if not self.battery_exists(bid):
                    self.add_battery(bid)
                existing = self.conn.execute(
                    "SELECT 1 FROM soh_tests WHERE test_id = ?", (test_id,)
                ).fetchone()
                if existing:
                    skipped += 1
                    continue

                # Parse notes/cell_voltages JSON strings
                notes_raw = data.get("Notes (JSON)") or data.get("Notes") or "[]"
                cv_raw = data.get("Cell Voltages (JSON)") or "[]"
                try:
                    notes_val = json.dumps(json.loads(str(notes_raw))) if notes_raw and str(notes_raw).startswith("[") else "[]"
                except Exception:
                    notes_val = "[]"
                try:
                    cv_val = json.dumps(json.loads(str(cv_raw))) if cv_raw and str(cv_raw).startswith("[") else "[]"
                except Exception:
                    cv_val = "[]"

                def _f(v):
                    try:
                        return float(v) if v not in (None, "") else None
                    except (TypeError, ValueError):
                        return None

                now = datetime.now().isoformat()
                self.conn.execute(
                    """INSERT OR IGNORE INTO soh_tests (
                        test_id, battery_id, test_date, csv_filename, csv_path,
                        soh_primary_pct, soh_method,
                        soh_cc_pct, soh_delta_soc_pct, soh_regression_pct, q_measured_mAh,
                        v_ocv_cell, v_ocv_end_cell, r_dc_cell_mOhm, surge_mV, i_stable_A,
                        soc_start_pct, soc_end_pct, delta_soc_pct,
                        cell_voltages, max_imbalance_mV,
                        window_confidence, notes, operator, created_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        test_id, bid,
                        str(data.get("Test Date") or now),
                        str(data.get("CSV File") or ""),
                        "",
                        _f(data.get("SOH % (Primary)")),
                        str(data.get("Method") or ""),
                        _f(data.get("SOH CC %")), _f(data.get("SOH ΔSOC %")),
                        _f(data.get("SOH Regression %")), _f(data.get("Q Measured (mAh)")),
                        _f(data.get("OCV Cell (V)")), _f(data.get("OCV End Cell (V)")),
                        _f(data.get("R_DC (mΩ/cell)")), _f(data.get("Surge (mV)")),
                        _f(data.get("I Stable (A)")), _f(data.get("SOC Start %")),
                        _f(data.get("SOC End %")), _f(data.get("ΔSOC %")),
                        cv_val, _f(data.get("Max Imbalance (mV)")),
                        str(data.get("Confidence") or ""),
                        notes_val, str(data.get("Operator") or ""),
                        str(data.get("Created") or now),
                    ),
                )
                imported_tests += 1

        # ── Maintenance sheet ──────────────────────────────────────────
        if "Maintenance" in wb.sheetnames:
            ws = wb["Maintenance"]
            headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row[0]:
                    continue
                data = dict(zip(headers, row))
                log_id = str(data.get("Log ID", "")).strip()
                bid = str(data.get("Battery ID", "")).strip()
                if not log_id or not bid:
                    continue
                existing = self.conn.execute(
                    "SELECT 1 FROM maintenance_logs WHERE log_id = ?", (log_id,)
                ).fetchone()
                if existing:
                    skipped += 1
                    continue
                if not self.battery_exists(bid):
                    self.add_battery(bid)
                now = datetime.now().isoformat()
                self.conn.execute(
                    """INSERT OR IGNORE INTO maintenance_logs
                       (log_id, battery_id, log_date, maint_type, description,
                        operator, next_due_date, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (
                        log_id, bid,
                        str(data.get("Date") or now),
                        str(data.get("Type") or "inspection"),
                        str(data.get("Description") or ""),
                        str(data.get("Operator") or ""),
                        str(data.get("Next Due Date") or ""),
                        str(data.get("Created") or now),
                    ),
                )
                imported_maint += 1

        # ── Alerts sheet ───────────────────────────────────────────────
        if "Alerts" in wb.sheetnames:
            ws = wb["Alerts"]
            headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
            for row in ws.iter_rows(min_row=2, values_only=True):
                if not row[0]:
                    continue
                data = dict(zip(headers, row))
                alert_id = str(data.get("Alert ID", "")).strip()
                bid = str(data.get("Battery ID", "")).strip()
                if not alert_id or not bid:
                    continue
                existing = self.conn.execute(
                    "SELECT 1 FROM alerts WHERE alert_id = ?", (alert_id,)
                ).fetchone()
                if existing:
                    continue
                if not self.battery_exists(bid):
                    self.add_battery(bid)
                now = datetime.now().isoformat()
                self.conn.execute(
                    """INSERT OR IGNORE INTO alerts
                       (alert_id, battery_id, alert_type, severity, message,
                        is_resolved, resolved_at, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (
                        alert_id, bid,
                        str(data.get("Type") or ""),
                        str(data.get("Severity") or "standard"),
                        str(data.get("Message") or ""),
                        1 if str(data.get("Resolved", "")).lower() == "yes" else 0,
                        str(data.get("Resolved At") or ""),
                        str(data.get("Created") or now),
                    ),
                )

        self.conn.commit()
        wb.close()

        return {
            "imported_batteries": imported_batteries,
            "imported_tests": imported_tests,
            "imported_maintenance": imported_maint,
            "skipped": skipped,
        }
