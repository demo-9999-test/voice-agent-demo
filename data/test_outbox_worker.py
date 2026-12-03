import time
import concurrent.futures
import sys
import os

current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)
from database import get_db_connection, DB_LOCK
from outbox_worker import OutboxWorker

sys.stdout.reconfigure(encoding='utf-8')

print("==================================================================")
print("TESTING OUTBOX WORKER LEASE CLAIMING, DLQ & RECOVERY")
print("==================================================================")

# 1. Seed two test jobs
with DB_LOCK:
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM notification_outbox WHERE outbox_id IN ('test_job_1', 'test_job_2', 'test_dlq_job')")
    c.execute("DELETE FROM leads WHERE lead_id IN ('lead_test_1', 'lead_test_2', 'lead_test_3')")
    
    # Ensure test leads exist to satisfy foreign key
    c.execute("""
    INSERT INTO leads (lead_id, session_id, firm_id, caller_name, caller_phone, client_type, service_type, requirement_summary, delivery_status, created_at, updated_at)
    VALUES 
        ('lead_test_1', 'sess_test_1', 'firm_sharma_assoc', 'Test 1', '9876543210', 'new_enquiry', 'tax', 'summary', 'notification_queued', datetime('now'), datetime('now')),
        ('lead_test_2', 'sess_test_2', 'firm_sharma_assoc', 'Test 2', '9876543211', 'new_enquiry', 'tax', 'summary', 'notification_queued', datetime('now'), datetime('now')),
        ('lead_test_3', 'sess_test_3', 'firm_sharma_assoc', 'Test 3', '9876543212', 'new_enquiry', 'tax', 'summary', 'notification_queued', datetime('now'), datetime('now'))
    """)
    
    c.execute("""
    INSERT INTO notification_outbox (outbox_id, lead_id, firm_id, idempotency_key, destination, status, retries, max_retries, scheduled_at, created_at)
    VALUES 
        ('test_job_1', 'lead_test_1', 'firm_sharma_assoc', 'idem_test_1', 'p1@sharma.in', 'queued', 0, 3, datetime('now'), datetime('now')),
        ('test_job_2', 'lead_test_2', 'firm_sharma_assoc', 'idem_test_2', 'p2@sharma.in', 'queued', 0, 3, datetime('now'), datetime('now')),
        ('test_dlq_job', 'lead_test_3', 'firm_sharma_assoc', 'idem_test_3', 'p3@sharma.in', 'queued', 3, 3, datetime('now'), datetime('now'))
    """)
    conn.commit()
    conn.close()

# 2. Test Parallel Worker Race (Worker A and Worker B competing for test_job_1)
w1 = OutboxWorker("worker_alpha")
w2 = OutboxWorker("worker_beta")

def claim_job(worker):
    return worker.claim_next_job()

with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
    f1 = pool.submit(claim_job, w1)
    f2 = pool.submit(claim_job, w2)
    job_w1 = f1.result()
    job_w2 = f2.result()

print(f"Worker Alpha Claimed: {job_w1.get('outbox_id') if job_w1 else None}")
print(f"Worker Beta Claimed: {job_w2.get('outbox_id') if job_w2 else None}")
assert (job_w1 is not None and job_w2 is not None and job_w1["outbox_id"] != job_w2["outbox_id"]), "Workers must claim distinct jobs!"
print("Test 1 (Race Condition Defense: Mutually Exclusive Claims): PASSED")

# 3. Test DLQ Isolation (Job exceeding max_retries)
job_dlq = w1.claim_next_job()
assert job_dlq["outbox_id"] == "test_dlq_job", "Should claim DLQ candidate"
result = w1.process_job(job_dlq)
print(f"Test 2 (DLQ Processing Result): {result}")
assert result == "dead_letter", "Job exceeding retries must move to dead_letter"

# 4. Verify in DB
conn = get_db_connection()
c = conn.cursor()
c.execute("SELECT status FROM notification_outbox WHERE outbox_id = 'test_dlq_job'")
dlq_status = c.fetchone()[0]
conn.close()
print(f"DB Confirmed DLQ Status: {dlq_status}")
print("Test 2 (Dead-Letter Queue Isolation): PASSED")

# 5. Test Lease Recovery (Simulate crashed worker whose lease expired)
with DB_LOCK:
    conn = get_db_connection()
    c = conn.cursor()
    # Expire lease on test_job_1
    c.execute("UPDATE notification_outbox SET status = 'processing', scheduled_at = 100 WHERE outbox_id = 'test_job_1'")
    conn.commit()
    conn.close()

reclaimed_job = w2.claim_next_job()
print(f"Test 3 (Expired Lease Reclaimed by Worker Beta): {reclaimed_job.get('outbox_id') if reclaimed_job else None}")
assert reclaimed_job is not None and reclaimed_job["outbox_id"] == "test_job_1", "Expired lease must be safely reclaimed"
print("Test 3 (Crashed Worker Lease Expiration Recovery): PASSED")
print("==================================================================")
