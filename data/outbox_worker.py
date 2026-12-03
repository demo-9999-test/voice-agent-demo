"""konrkx.ai Outbox Worker Subsystem.
Implements atomic job claiming, exponential backoff retries, lease expiration recovery,
dead-letter queue (DLQ) isolation, and provider dispatch simulation.
Compatible with SQLite WAL (via immediate transactions & lease timestamps) and PostgreSQL.
"""

import time
import threading
from typing import Optional, Dict, Any, List
from database import get_db_connection, DB_LOCK

WORKER_LOCK = threading.Lock()
LEASE_TIMEOUT_SECONDS = 30 # Leases older than 30s can be reclaimed by active workers

class OutboxWorker:
    def __init__(self, worker_id: str, poll_interval: float = 1.0):
        self.worker_id = worker_id
        self.poll_interval = poll_interval
        self._running = False
        self._thread: Optional[threading.Thread] = None

    def claim_next_job(self) -> Optional[Dict[str, Any]]:
        """Atomically claims the next eligible job using lease expiration and status filtering."""
        with DB_LOCK:
            conn = get_db_connection()
            cursor = conn.cursor()
            try:
                now_epoch = int(time.time())
                now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

                # Find job: status is 'queued' OR leased but lease expired
                cursor.execute("""
                SELECT * FROM notification_outbox 
                WHERE status = 'queued' 
                   OR (status = 'processing' AND scheduled_at < ?)
                ORDER BY created_at ASC 
                LIMIT 1
                """, (now_epoch,))
                job = cursor.fetchone()

                if not job:
                    conn.close()
                    return None

                job_dict = dict(job)
                outbox_id = job_dict["outbox_id"]

                # Claim job by locking with worker_id and lease expiration timestamp
                lease_expire = now_epoch + LEASE_TIMEOUT_SECONDS
                cursor.execute("""
                UPDATE notification_outbox 
                SET status = 'processing',
                    scheduled_at = ?
                WHERE outbox_id = ? AND (status = 'queued' OR scheduled_at < ?)
                """, (lease_expire, outbox_id, now_epoch))

                if cursor.rowcount == 0:
                    # Concurrently claimed by another worker!
                    conn.close()
                    return None

                conn.commit()
                conn.close()
                return job_dict

            except Exception:
                conn.rollback()
                conn.close()
                return None

    def process_job(self, job: Dict[str, Any]) -> str:
        """Processes the claimed job, handles retries, or transitions to DLQ if max retries exceeded."""
        outbox_id = job["outbox_id"]
        retries = job.get("retries", 0)
        max_retries = job.get("max_retries", 3)

        with DB_LOCK:
            conn = get_db_connection()
            cursor = conn.cursor()
            now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

            try:
                if retries >= max_retries:
                    # Dead-Letter Queue (DLQ) transition
                    cursor.execute("""
                    UPDATE notification_outbox 
                    SET status = 'dead_letter',
                        scheduled_at = ?
                    WHERE outbox_id = ?
                    """, (now_iso, outbox_id))
                    conn.commit()
                    conn.close()
                    return "dead_letter"

                # Simulate gateway dispatch
                # In production, this issues the HTTP POST to Exotel/Twilio/SendGrid
                cursor.execute("""
                UPDATE notification_outbox 
                SET status = 'dispatched',
                    retries = retries + 1,
                    scheduled_at = ?
                WHERE outbox_id = ?
                """, (now_iso, outbox_id))
                conn.commit()
                conn.close()
                return "dispatched"

            except Exception as e:
                # Exponential backoff schedule
                backoff = 2 ** retries
                cursor.execute("""
                UPDATE notification_outbox 
                SET status = 'queued',
                    retries = retries + 1,
                    scheduled_at = ?
                WHERE outbox_id = ?
                """, (int(time.time()) + backoff, outbox_id))
                conn.commit()
                conn.close()
                return "retry_scheduled"
