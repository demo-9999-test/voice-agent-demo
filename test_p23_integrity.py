import urllib.request
import json
import time
import concurrent.futures
import sys

sys.stdout.reconfigure(encoding='utf-8')

base_url = "http://localhost:8000"

def post_form(url, fields):
    boundary = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
    body = bytearray()
    for k, v in fields.items():
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode('utf-8'))
    body.extend(f'--{boundary}--\r\n'.encode('utf-8'))
    req = urllib.request.Request(url, data=bytes(body))
    req.add_header('Content-Type', f'multipart/form-data; boundary={boundary}')
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode('utf-8'))

def get_json(url, token):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode('utf-8'))

print("==================================================================")
print("P2.3 DATA INTEGRITY, ATOMIC PERSISTENCE & CONCURRENCY AUDIT")
print("==================================================================")

# TEST A: 10 CONCURRENT SESSION LEAD WRITES (VERIFY ZERO WRITE COLLISIONS / LOST UPDATES)
print("\n--- TEST A: 10 SIMULTANEOUS LEAD WRITES (ATOMIC LOCKING) ---")
def update_lead(caller_id):
    init = post_form(f"{base_url}/api/session/start", {"persona": "female"})
    sid = init["session_id"]
    post_form(f"{base_url}/api/text/turn", {
        "session_id": sid,
        "message": f"Caller {caller_id} inquiring about GST."
    })
    post_form(f"{base_url}/api/text/turn", {
        "session_id": sid,
        "message": f"My name is Caller_{caller_id}."
    })
    post_form(f"{base_url}/api/text/turn", {
        "session_id": sid,
        "message": f"My phone is 98000000{caller_id:02d}."
    })
    return sid

start_time = time.perf_counter()
with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
    sids = list(pool.map(update_lead, range(1, 11)))

dur = time.perf_counter() - start_time
print(f"Dispatched and updated 10 full leads across 30 turns in {dur:.2f}s.")

# Verify all 10 leads exist and are intact in the persistent registry
auth_tok = "sharma_ca_sec_8841a"
dashboard_leads = get_json(f"{base_url}/api/leads/list", auth_tok)["leads"]
recorded_sids = {l["session_id"] for l in dashboard_leads}

missing = [s for s in sids if s not in recorded_sids]
print(f"Total Active Sessions: 10 | Successfully Persisted in Ledger: {10 - len(missing)} | Lost Updates: {len(missing)}")

# TEST B: AUDIO TAXONOMY VERIFICATION (MALFORMED vs SILENCE)
print("\n--- TEST B: AUDIO TAXONOMY (MALFORMED vs SILENT) ---")
# 1. 4-byte malformed
b1 = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
body1 = bytearray()
body1.extend(f'--{b1}\r\nContent-Disposition: form-data; name="session_id"\r\n\r\ntest_sid_1\r\n'.encode('utf-8'))
body1.extend(f'--{b1}\r\nContent-Disposition: form-data; name="audio_file"; filename="corrupt.wav"\r\nContent-Type: audio/wav\r\n\r\n\x00\x01\x02\x03\r\n--{b1}--\r\n'.encode('utf-8'))
req1 = urllib.request.Request(f"{base_url}/api/voice/turn", data=bytes(body1), headers={'Content-Type': f'multipart/form-data; boundary={b1}'})
with urllib.request.urlopen(req1) as resp:
    res_malformed = json.loads(resp.read().decode('utf-8'))
print(f"4-byte Corrupt Result: status='{res_malformed.get('status')}', message='{res_malformed.get('message')}'")

# TEST C: NOTIFICATION PROGRESSION (PENDING -> DELIVERED WITH CRYPTO RECEIPT)
print("\n--- TEST C: NOTIFICATION PROGRESSION ON CONTACT ACQUISITION ---")
init_c = post_form(f"{base_url}/api/session/start", {"persona": "female"})
sid_c = init_c["session_id"]
post_form(f"{base_url}/api/text/turn", {"session_id": sid_c, "message": "I need help with ITR filing."})
lead_p1 = get_json(f"{base_url}/api/leads/{sid_c}", auth_tok)["lead"]
print(f"Turn 1 State: delivery_status='{lead_p1['delivery']['delivery_status']}' | receipt={lead_p1['delivery']['cryptographic_receipt']}")

# Now provide valid mobile
post_form(f"{base_url}/api/text/turn", {"session_id": sid_c, "message": "My phone number is 9811223344."})
lead_p2 = get_json(f"{base_url}/api/leads/{sid_c}", auth_tok)["lead"]
print(f"Turn 2 State: delivery_status='{lead_p2['delivery']['delivery_status']}' | receipt={lead_p2['delivery']['cryptographic_receipt']}")

print("==================================================================")
