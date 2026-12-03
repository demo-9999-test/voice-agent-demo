"""konrkx.ai Relational Database Access Layer.
Supports transactional ACID operations, schema initialization, and multi-tenant isolation.
Configured for SQLite WAL mode (zero external daemon required) with PostgreSQL compatibility.
"""

import os
import sqlite3
import json
import time
import threading
from typing import Optional, List, Dict, Any

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.path.join(CURRENT_DIR, "konrkx_primary.db")
DB_LOCK = threading.Lock()

def get_db_connection() -> sqlite3.Connection:
    """Returns a database connection with WAL mode and foreign keys enabled."""
    conn = sqlite3.connect(DB_FILE, timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn

def init_database_schema():
    """Initializes normalized relational schema matching the P2.6 architecture."""
    with DB_LOCK:
        conn = get_db_connection()
        cursor = conn.cursor()
        
        # 1. Firms table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS firms (
            firm_id TEXT PRIMARY KEY,
            firm_name TEXT NOT NULL,
            configured_destination TEXT NOT NULL,
            bearer_token TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)

        # 2. Leads table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS leads (
            lead_id TEXT PRIMARY KEY,
            session_id TEXT UNIQUE NOT NULL,
            firm_id TEXT NOT NULL,
            caller_name TEXT,
            caller_phone TEXT,
            client_type TEXT DEFAULT 'new_enquiry',
            service_type TEXT,
            requirement_summary TEXT,
            delivery_status TEXT DEFAULT 'notification_pending',
            cryptographic_receipt TEXT,
            destination TEXT,
            provider_message_id TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (firm_id) REFERENCES firms(firm_id)
        );
        """)

        # 3. Notification Outbox table
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS notification_outbox (
            outbox_id TEXT PRIMARY KEY,
            lead_id TEXT NOT NULL,
            firm_id TEXT NOT NULL,
            idempotency_key TEXT UNIQUE NOT NULL,
            destination TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued',
            retries INTEGER DEFAULT 0,
            max_retries INTEGER DEFAULT 3,
            scheduled_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (lead_id) REFERENCES leads(lead_id),
            FOREIGN KEY (firm_id) REFERENCES firms(firm_id)
        );
        """)

        # 4. Webhook Events ledger
        cursor.execute("""
        CREATE TABLE IF NOT EXISTS webhook_events (
            canonical_event_key TEXT PRIMARY KEY,
            lead_id TEXT NOT NULL,
            provider_message_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            processed_at TEXT NOT NULL
        );
        """)

        # 5. Seed default authorized CA firms
        cursor.execute("""
        INSERT OR IGNORE INTO firms (firm_id, firm_name, configured_destination, bearer_token, created_at)
        VALUES 
            ('firm_sharma_assoc', 'Sharma & Associates CA', 'partner@sharma-ca.in', 'sharma_ca_sec_8841a', datetime('now')),
            ('firm_gupta_tax', 'Gupta & Co Chartered Accountants', 'contact@gupta-tax.in', 'gupta_tax_sec_3312b', datetime('now'));
        """)

        conn.commit()
        conn.close()

# Initialize schema on module import
init_database_schema()

def transactional_save_lead_and_outbox(
    session_id: str,
    firm_id: str,
    caller_name: Optional[str],
    caller_phone: Optional[str],
    client_type: str,
    service_type: Optional[str],
    requirement_summary: str,
    queue_notification: bool = False
) -> Dict[str, Any]:
    """Atomic ACID transaction: updates lead state and enqueues outbox dispatch within a single commit."""
    with DB_LOCK:
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            lead_id = f"lead_{session_id.replace('sess_', '')}"
            
            # Fetch firm info
            cursor.execute("SELECT configured_destination FROM firms WHERE firm_id = ?", (firm_id,))
            firm_row = cursor.fetchone()
            destination = firm_row["configured_destination"] if firm_row else "notifications@firm.in"

            # Check if lead exists
            cursor.execute("SELECT * FROM leads WHERE session_id = ?", (session_id,))
            existing = cursor.fetchone()

            if not existing:
                init_status = "notification_queued" if (queue_notification and caller_phone) else "notification_pending"
                cursor.execute("""
                INSERT INTO leads (
                    lead_id, session_id, firm_id, caller_name, caller_phone, client_type,
                    service_type, requirement_summary, delivery_status, destination, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    lead_id, session_id, firm_id, caller_name, caller_phone, client_type,
                    service_type, requirement_summary, init_status, destination, now_iso, now_iso
                ))
            else:
                # Monotonic update
                curr_status = existing["delivery_status"]
                new_status = curr_status
                if queue_notification and caller_phone and curr_status == "notification_pending":
                    new_status = "notification_queued"

                cursor.execute("""
                UPDATE leads SET
                    caller_name = COALESCE(?, caller_name),
                    caller_phone = COALESCE(?, caller_phone),
                    client_type = COALESCE(?, client_type),
                    service_type = COALESCE(?, service_type),
                    requirement_summary = CASE 
                        WHEN ? != '' THEN requirement_summary || ' | ' || ?
                        ELSE requirement_summary 
                    END,
                    delivery_status = ?,
                    updated_at = ?
                WHERE session_id = ?
                """, (
                    caller_name, caller_phone, client_type, service_type,
                    requirement_summary, requirement_summary, new_status, now_iso, session_id
                ))

            # Queue outbox atomically if valid phone is present and not already dispatched
            if queue_notification and caller_phone:
                idempotency_key = f"idem_{lead_id}_{caller_phone}"
                outbox_id = f"outbox_{lead_id}"
                cursor.execute("""
                INSERT OR IGNORE INTO notification_outbox (
                    outbox_id, lead_id, firm_id, idempotency_key, destination, status, scheduled_at, created_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)
                """, (outbox_id, lead_id, firm_id, idempotency_key, destination, now_iso, now_iso))

            conn.commit()

            # Return updated lead representation
            cursor.execute("SELECT * FROM leads WHERE session_id = ?", (session_id,))
            updated_row = dict(cursor.fetchone())
            return updated_row

        except Exception as e:
            conn.rollback()
            raise e
        finally:
            conn.close()

def get_tenant_leads(firm_id: str) -> List[Dict[str, Any]]:
    """Returns all leads strictly scoped to the specified tenant firm."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT * FROM leads WHERE firm_id = ? ORDER BY updated_at DESC
    """, (firm_id,))
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def get_lead_by_session(session_id: str, firm_id: str) -> Optional[Dict[str, Any]]:
    """Fetches a lead with strict tenant ownership validation."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM leads WHERE session_id = ?", (session_id,))
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    res = dict(row)
    if res["firm_id"] != firm_id:
        return {"error": "forbidden"}
    return res
