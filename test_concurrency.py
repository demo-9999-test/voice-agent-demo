import urllib.request
import json
import time
import concurrent.futures
import sys

sys.stdout.reconfigure(encoding='utf-8')

def post_form(url, fields):
    boundary = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
    body = bytearray()
    for k, v in fields.items():
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode('utf-8'))
    body.extend(f'--{boundary}--\r\n'.encode('utf-8'))
    req = urllib.request.Request(url, data=bytes(body))
    req.add_header('Content-Type', f'multipart/form-data; boundary={boundary}')
    t0 = time.perf_counter()
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode('utf-8'))
        dur = time.perf_counter() - t0
        return res, dur

base_url = "http://localhost:8000"

def simulate_caller(caller_id):
    init, _ = post_form(f"{base_url}/api/session/start", {"persona": "female"})
    sid = init["session_id"]
    
    # Send inquiry
    res, dur = post_form(f"{base_url}/api/text/turn", {
        "session_id": sid,
        "message": f"Hello, I am Caller {caller_id}. I need GST registration for my firm."
    })
    return {
        "caller_id": caller_id,
        "session_id": sid,
        "total_latency": round(dur, 2),
        "gemini_latency": res.get("latency", {}).get("gemini"),
        "status": res.get("status")
    }

print("==================================================================")
print("EXECUTING 5 CONCURRENT SESSION LOAD & LATENCY STRESS TEST")
print("==================================================================")
start_t = time.perf_counter()
results = []
with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
    futures = [pool.submit(simulate_caller, i) for i in range(1, 6)]
    for f in concurrent.futures.as_completed(futures):
        results.append(f.result())

total_wall_time = time.perf_counter() - start_t
latencies = [r["total_latency"] for r in results]
latencies.sort()

p50 = latencies[len(latencies)//2]
p95 = latencies[int(len(latencies)*0.95)]
max_l = max(latencies)
avg_l = sum(latencies)/len(latencies)

print(f"Completed 5 Concurrent Sessions in {round(total_wall_time, 2)}s wall-clock time.")
print(f"Results: {json.dumps(results, indent=2)}")
print("------------------------------------------------------------------")
print(f"LATENCY PERCENTILES:")
print(f"  Average: {round(avg_l, 2)}s")
print(f"  p50 (Median): {round(p50, 2)}s")
print(f"  p95: {round(p95, 2)}s")
print(f"  Maximum: {round(max_l, 2)}s")
print(f"  Failures/Timeouts: {sum(1 for r in results if r['status'] != 'success')}")
print("==================================================================")
