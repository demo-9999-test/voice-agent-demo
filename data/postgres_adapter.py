"""PostgreSQL 16 Production Database Adapter for konrkx.ai.
Features:
- Connection pooling via psycopg_pool.ConnectionPool
- Transaction-local tenant context isolation for Row-Level Security (RLS)
- Atomic lead intake and notification outbox enqueueing
- Non-blocking job claiming using `SELECT ... FOR UPDATE SKIP LOCKED`
- Strict error handling, rollback semantics, and connection release
"""

import os
import time
import uuid
import hmac
import hashlib
from typing import Optional, Dict, Any, List
from contextlib import contextmanager

try:
    import psycopg
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
    PSYCOPG_AVAILABLE = True
except ImportError:
    PSYCOPG_AVAILABLE = False
    ConnectionPool = None

# Configuration from Environment
PG_HOST = os.getenv("POSTGRES_HOST", "localhost")
PG_PORT = int(os.getenv("POSTGRES_PORT", "5432"))
PG_DB = os.getenv("POSTGRES_DB", "konrkx_production")
PG_USER = os.getenv("POSTGRES_USER", "konrkx_app")
PG_PASSWORD = os.getenv("POSTGRES_PASSWORD", "konrkx_secure_pass")
PG_MAX_POOL_SIZE = int(os.getenv("POSTGRES_MAX_POOL", "20"))

CONN_STRING = f"postgresql://{PG_USER}:{PG_PASSWORD}@{PG_HOST}:{PG_PORT}/{PG_DB}"

# DDL Schema Definition including Row-Level Security
POSTGRES_SCHEMA_SQL = """
-- 1. Create Application Role (if not exists)
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'konrkx_app') THEN
        CREATE ROLE konrkx_app WITH LOGIN PASSWORD 'konrkx_secure_pass';
    END IF;
END
$$;

-- 2. Firms Table (Master tenant registry)
CREATE TABLE IF NOT EXISTS firms (
    firm_id VARCHAR(64) PRIMARY KEY,
    firm_name VARCHAR(255) NOT NULL,
    configured_destination VARCHAR(255) NOT NULL,
    bearer_token VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Leads Table (Tenant-scoped)
CREATE TABLE IF NOT EXISTS leads (
    lead_id VARCHAR(64) PRIMARY KEY,
    session_id VARCHAR(64) UNIQUE NOT NULL,
    firm_id VARCHAR(64) NOT NULL REFERENCES firms(firm_id) ON DELETE RESTRICT,
    caller_name VARCHAR(255),
    caller_phone VARCHAR(32),
    client_type VARCHAR(64) DEFAULT 'new_enquiry',
    service_type VARCHAR(128),
    requirement_summary TEXT,
    delivery_status VARCHAR(64) DEFAULT 'notification_pending',
    cryptographic_receipt VARCHAR(128),
    destination VARCHAR(255),
    provider_message_id VARCHAR(128),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexing for rapid queries
CREATE INDEX IF NOT EXISTS idx_leads_firm_id ON leads(firm_id);
CREATE INDEX IF NOT EXISTS idx_leads_session_id ON leads(session_id);

-- 4. Notification Outbox (Tenant-scoped, high-throughput queue)
CREATE TABLE IF NOT EXISTS notification_outbox (
    outbox_id VARCHAR(64) PRIMARY KEY,
    lead_id VARCHAR(64) NOT NULL REFERENCES leads(lead_id) ON DELETE CASCADE,
    firm_id VARCHAR(64) NOT NULL REFERENCES firms(firm_id) ON DELETE RESTRICT,
    idempotency_key VARCHAR(128) UNIQUE NOT NULL,
    destination VARCHAR(255) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    retries INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 3,
    scheduled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_outbox_claiming ON notification_outbox (status, scheduled_at) WHERE status IN ('queued', 'processing');

-- 5. Webhook Events (Deduplication ledger)
CREATE TABLE IF NOT EXISTS webhook_events (
    canonical_event_key VARCHAR(128) PRIMARY KEY,
    provider VARCHAR(64) NOT NULL,
    event_id VARCHAR(128) NOT NULL,
    status VARCHAR(64) NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    payload_hash VARCHAR(128) NOT NULL
);

-- ====================================================================
-- ROW-LEVEL SECURITY (RLS) POLICIES
-- ====================================================================

-- Enable RLS and force it even for table owners
ALTER TABLE leads ENABLE ROW LEVEL SECURITY;
ALTER TABLE leads FORCE ROW LEVEL SECURITY;

ALTER TABLE notification_outbox ENABLE ROW LEVEL SECURITY;
ALTER TABLE notification_outbox FORCE ROW LEVEL SECURITY;

-- Leads RLS: isolate by transaction-local setting 'app.current_firm_id'
DROP POLICY IF EXISTS tenant_isolation_policy_leads ON leads;
CREATE POLICY tenant_isolation_policy_leads ON leads
    FOR ALL
    USING (firm_id = CURRENT_SETTING('app.current_firm_id', true))
    WITH CHECK (firm_id = CURRENT_SETTING('app.current_firm_id', true));

-- Outbox RLS: isolate by transaction-local setting
DROP POLICY IF EXISTS tenant_isolation_policy_outbox ON notification_outbox;
CREATE POLICY tenant_isolation_policy_outbox ON notification_outbox
    FOR ALL
    USING (firm_id = CURRENT_SETTING('app.current_firm_id', true))
    WITH CHECK (firm_id = CURRENT_SETTING('app.current_firm_id', true));
"""

class PostgresDatabaseManager:
    """Manages connection pooling, RLS tenant isolation, and transactional operations on PostgreSQL."""
    
    def __init__(self, connection_string: str = CONN_STRING, min_pool: int = 2, max_pool: int = PG_MAX_POOL_SIZE):
        if not PSYCOPG_AVAILABLE:
            raise RuntimeError("psycopg or psycopg_pool is not installed in the environment.")
        self.connection_string = connection_string
        self.pool = ConnectionPool(
            conninfo=self.connection_string,
            min_size=min_pool,
            max_size=max_pool,
            kwargs={"row_factory": dict_row, "autocommit": False}
        )

    def close(self):
        if self.pool:
            self.pool.close()

    @contextmanager
    def get_connection(self):
        with self.pool.connection() as conn:
            yield conn

    @contextmanager
    def tenant_transaction(self, firm_id: str):
        """Context manager setting transaction-local RLS context 'app.current_firm_id'.
        Guarantees that SET LOCAL app.current_firm_id resets on commit or rollback,
        preventing any context leakage across pooled connections.
        """
        with self.pool.connection() as conn:
            try:
                with conn.transaction():
                    with conn.cursor() as cur:
                        # Transaction-local parameter prevents pool contamination
                        cur.execute("SET LOCAL app.current_firm_id = %s;", (firm_id,))
                        yield cur
            except Exception:
                raise

    def transactional_save_lead_and_outbox(
        self,
        session_id: str,
        firm_id: str,
        lead_data: Dict[str, Any],
        idempotency_key: Optional[str] = None,
        destination: Optional[str] = None
    ) -> Dict[str, Any]:
        """Atomically inserts or updates a lead and writes a queued outbox record in a single transaction under RLS."""
        lead_id = lead_data.get("lead_id") or f"lead_{uuid.uuid4().hex[:12]}"
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        caller_name = lead_data.get("caller_name")
        caller_phone = lead_data.get("caller_phone")
        client_type = lead_data.get("client_type", "new_enquiry")
        service_type = lead_data.get("service_type")
        summary = lead_data.get("requirement_summary")
        delivery_status = lead_data.get("delivery_status", "notification_pending")

        with self.tenant_transaction(firm_id) as cur:
            # 1. Upsert Lead record
            cur.execute("""
            INSERT INTO leads (
                lead_id, session_id, firm_id, caller_name, caller_phone, 
                client_type, service_type, requirement_summary, delivery_status, 
                created_at, updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
            ON CONFLICT (session_id) DO UPDATE SET
                caller_name = EXCLUDED.caller_name,
                caller_phone = EXCLUDED.caller_phone,
                client_type = EXCLUDED.client_type,
                service_type = EXCLUDED.service_type,
                requirement_summary = EXCLUDED.requirement_summary,
                delivery_status = EXCLUDED.delivery_status,
                updated_at = NOW()
            RETURNING *;
            """, (lead_id, session_id, firm_id, caller_name, caller_phone, client_type, service_type, summary, delivery_status))
            
            saved_lead = cur.fetchone()

            # 2. Conditionally queue Outbox Notification if contact acquired
            outbox_job = None
            if caller_phone and idempotency_key and destination:
                outbox_id = f"outbox_{lead_id}"
                cur.execute("""
                INSERT INTO notification_outbox (
                    outbox_id, lead_id, firm_id, idempotency_key, destination, 
                    status, retries, max_retries, scheduled_at, created_at
                )
                VALUES (%s, %s, %s, %s, %s, 'queued', 0, 3, NOW(), NOW())
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING *;
                """, (outbox_id, saved_lead["lead_id"], firm_id, idempotency_key, destination))
                outbox_job = cur.fetchone()

            return {
                "lead": saved_lead,
                "outbox": outbox_job
            }

    def claim_outbox_job_skip_locked(self, worker_id: str, lease_seconds: int = 30) -> Optional[Dict[str, Any]]:
        """Worker claiming using PostgreSQL's row-level locking: SELECT ... FOR UPDATE SKIP LOCKED.
        Guarantees that active claims per job <= 1 across any number of independent processes,
        without requiring application-level locks.
        """
        with self.pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    # RLS bypass or system queue mode: worker queries across queued items
                    # SELECT FOR UPDATE SKIP LOCKED locks the specific row instantly
                    cur.execute("""
                    SELECT * FROM notification_outbox
                    WHERE status = 'queued'
                       OR (status = 'processing' AND scheduled_at < NOW())
                    ORDER BY created_at ASC
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED;
                    """)
                    job = cur.fetchone()
                    if not job:
                        return None
                    
                    # Update status to processing with new lease timestamp
                    cur.execute("""
                    UPDATE notification_outbox
                    SET status = 'processing',
                        scheduled_at = NOW() + INTERVAL '%s seconds'
                    WHERE outbox_id = %s
                    RETURNING *;
                    """, (lease_seconds, job["outbox_id"]))
                    claimed_job = cur.fetchone()
                    return claimed_job
