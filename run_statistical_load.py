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

def single_request(req_id):
    try:
        init, _ = post_form(f"{base_url}/api/session/start", {"persona": "female"})
        sid = init["session_id"]
        res, dur = post_form(f"{base_url}/api/text/turn", {
            "session_id": sid,
            "message": f"Client {req_id}: I need assistance filing my company annual return and GST."
        })
        return {
            "id": req_id,
            "success": res.get("status") == "success",
            "total_latency": round(dur, 2),
            "gemini_latency": res.get("latency", {}).get("gemini", 0),
            "tts_latency": res.get("latency", {}).get("tts", 0)
        }
    except Exception as e:
        return {"id": req_id, "success": False, "error": str(e), "total_latency": 99.0}

print("==================================================================")
print("EXECUTING STATISTICALLY VALID LOAD BENCHMARK (N=20 REQUESTS, CONCURRENCY=5)")
print("==================================================================")
start_wall = time.perf_counter()
results = []
TOTAL_N = 20

with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
    futures = [pool.submit(single_request, i) for i in range(1, TOTAL_N + 1)]
    for f in concurrent.futures.as_completed(futures):
        results.append(f.result())

total_wall = time.perf_counter() - start_wall

successful = [r for r in results if r["success"]]
latencies = sorted([r["total_latency"] for r in successful])

if latencies:
    p50 = latencies[int(len(latencies) * 0.50)]
    p90 = latencies[int(len(latencies) * 0.90)]
    p95 = latencies[min(int(len(latencies) * 0.95), len(latencies)-1)]
    avg_l = sum(latencies) / len(latencies)
    max_l = max(latencies)
    min_l = min(latencies)
else:
    p50 = p90 = p95 = avg_l = max_l = min_l = 0

print(f"Total Requests Executed: {TOTAL_N}")
print(f"Successful Requests: {len(successful)} ({round(len(successful)/TOTAL_N*100, 1)}%)")
print(f"Total Wall Clock Duration: {round(total_wall, 2)}s")
print(f"Throughput: {round(TOTAL_N / total_wall, 2)} requests/second")
print("------------------------------------------------------------------")
print("EMPIRICAL LATENCY DISTRIBUTION:")
print(f"  Minimum: {min_l}s")
print(f"  Average: {round(avg_l, 2)}s")
print(f"  p50 (Median): {p50}s")
print(f"  p90: {p90}s")
print(f"  p95: {p95}s")
print(f"  Maximum: {max_l}s")
print("==================================================================")
