"""Multi-Process Stress Test for SQLite Outbox Claiming.
Launches multiple independent OS processes competing for the same set of outbox jobs.
Validates the invariant: Active claims per job <= 1 across separate processes without DB_LOCK.
"""

import sys
import os
import time
import sqlite3
import multiprocessing

DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "konrkx_primary.db")

def init_test_jobs(num_jobs=20):
    conn = sqlite3.connect(DB_FILE, timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    c = conn.cursor()
    
    # Clean previous mp test jobs
    c.execute("DELETE FROM notification_outbox WHERE outbox_id LIKE 'mp_job_%'")
    c.execute("DELETE FROM leads WHERE lead_id LIKE 'mp_lead_%'")
    
    now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    
    # Insert test leads
    leads_data = [
        (f"mp_lead_{i}", f"mp_sess_{i}", "firm_sharma_assoc", f"MP Caller {i}", f"981111{i:04d}",
         "new_enquiry", "tax", f"MP requirement {i}", "notification_queued", now_iso, now_iso)
        for i in range(num_jobs)
    ]
    c.executemany("""
    INSERT INTO leads (lead_id, session_id, firm_id, caller_name, caller_phone, client_type, service_type, requirement_summary, delivery_status, created_at, updated_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, leads_data)
    
    # Insert outbox jobs
    outbox_data = [
        (f"mp_job_{i}", f"mp_lead_{i}", "firm_sharma_assoc", f"mp_idem_{i}", f"dest_{i}@sharma.in",
         "queued", 0, 3, now_iso, now_iso)
        for i in range(num_jobs)
    ]
    c.executemany("""
    INSERT INTO notification_outbox (outbox_id, lead_id, firm_id, idempotency_key, destination, status, retries, max_retries, scheduled_at, created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, outbox_data)
    
    conn.commit()
    conn.close()
    print(f"Seeded {num_jobs} test jobs and leads successfully.")

def worker_process(worker_id, claimed_queue):
    """Independent process function that opens its own DB connection and claims jobs atomically."""
    conn = sqlite3.connect(DB_FILE, timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    c = conn.cursor()
    
    claimed = []
    
    while True:
        try:
            # Atomic claim using SQLite BEGIN IMMEDIATE
            conn.execute("BEGIN IMMEDIATE")
            now_epoch = int(time.time())
            
            c.execute("""
            SELECT outbox_id FROM notification_outbox 
            WHERE status = 'queued' AND outbox_id LIKE 'mp_job_%'
            ORDER BY created_at ASC 
            LIMIT 1
            """)
            row = c.fetchone()
            if not row:
                conn.commit()
                break
                
            outbox_id = row[0]
            lease_expire = now_epoch + 30
            c.execute("""
            UPDATE notification_outbox 
            SET status = 'processing', scheduled_at = ?
            WHERE outbox_id = ? AND status = 'queued'
            """, (lease_expire, outbox_id))
            
            if c.rowcount == 1:
                claimed.append(outbox_id)
            conn.commit()
            time.sleep(0.01) # brief yield
        except sqlite3.OperationalError as e:
            # Busy timeout / retry
            conn.rollback()
            time.sleep(0.02)
        except Exception as e:
            conn.rollback()
            break
            
    conn.close()
    claimed_queue.put((worker_id, claimed))

if __name__ == "__main__":
    multiprocessing.freeze_support()
    print("==================================================================")
    print("RUNNING MULTI-PROCESS SQLITE OUTBOX CLAIMING CONCURRENCY BENCHMARK")
    print("==================================================================")
    
    num_jobs = 30
    num_processes = 6
    init_test_jobs(num_jobs)
    
    queue = multiprocessing.Queue()
    processes = []
    
    start_time = time.time()
    for i in range(num_processes):
        p = multiprocessing.Process(target=worker_process, args=(f"proc_worker_{i}", queue))
        processes.append(p)
        p.start()
        
    for p in processes:
        p.join()
        
    duration = time.time() - start_time
    
    # Collect results
    total_claims = []
    worker_stats = {}
    while not queue.empty():
        wid, c_list = queue.get()
        worker_stats[wid] = len(c_list)
        total_claims.extend(c_list)
        
    print(f"\nExecution Duration: {duration:.3f}s across {num_processes} distinct processes")
    for wid, count in sorted(worker_stats.items()):
        print(f" - {wid}: claimed {count} jobs")
        
    print(f"Total jobs claimed across all processes: {len(total_claims)}")
    unique_claims = set(total_claims)
    print(f"Unique jobs claimed: {len(unique_claims)}")
    
    # Assert Invariant: Active claims per job <= 1
    duplicate_claims = len(total_claims) - len(unique_claims)
    print(f"Duplicate claims (Double-delivery): {duplicate_claims}")
    assert duplicate_claims == 0, f"FAILED: {duplicate_claims} duplicate claims detected across processes!"
    assert len(unique_claims) == num_jobs, f"FAILED: Expected {num_jobs} claimed jobs, but got {len(unique_claims)}"
    print("Invariant [Active claims per job <= 1 across independent processes]: VERIFIED PASS")
    print("==================================================================")
