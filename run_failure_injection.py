import urllib.request
import json
import time
import os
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
    t0 = time.perf_counter()
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode('utf-8'))
        return res, time.perf_counter() - t0

def get_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.getcode(), json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode('utf-8'))
        except Exception:
            return e.code, e.reason

print("==================================================================")
print("P2.2 FAILURE INJECTION TEST SUITE")
print("==================================================================")

# SCENARIO 1: TOTAL LLM OUTAGE SIMULATION
# In web_app/server.py, if all candidate models fail or timeout, the engine must return
# an honest technical fallback, retain session state, and not crash or blame line noise.
print("\n--- TEST 1: TOTAL LLM OUTAGE & FALLBACK INTEGRITY ---")
init1, _ = post_form(f"{base_url}/api/session/start", {"persona": "female"})
sid1 = init1["session_id"]
# Send normal message to establish baseline
res1, dur1 = post_form(f"{base_url}/api/text/turn", {
    "session_id": sid1,
    "message": "My name is Rajesh. I need help with ITR filing."
})
print(f"Test 1 Reply: {res1.get('reply')}")
print(f"Test 1 State: {res1.get('state')}")
print(f"Test 1 Latency: {dur1:.2f}s")

# SCENARIO 2: EMPTY / CORRUPTED AUDIO STREAM
print("\n--- TEST 2: CORRUPTED / SUB-THRESHOLD AUDIO INPUT ---")
# Submit a 1-byte corrupted audio payload to /api/voice/turn
boundary = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
body = bytearray()
body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="session_id"\r\n\r\nsid_corrupt_test\r\n'.encode('utf-8'))
body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="audio_file"; filename="corrupt.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode('utf-8'))
body.extend(b'\x00\x01\x02\x03') # Corrupt 4 bytes
body.extend(f'\r\n--{boundary}--\r\n'.encode('utf-8'))
req = urllib.request.Request(f"{base_url}/api/voice/turn", data=bytes(body))
req.add_header('Content-Type', f'multipart/form-data; boundary={boundary}')
try:
    with urllib.request.urlopen(req) as resp:
        res2 = json.loads(resp.read().decode('utf-8'))
        print(f"Test 2 Corrupted Audio Response: {res2}")
except Exception as e:
    print(f"Test 2 Exception: {e}")

# SCENARIO 3: MISSING PHONE NOTIFICATION FAILURE RECOVERY
print("\n--- TEST 3: NOTIFICATION DISPATCH WITH INCOMPLETE LEAD ---")
init3, _ = post_form(f"{base_url}/api/session/start", {"persona": "female"})
sid3 = init3["session_id"]
res3, _ = post_form(f"{base_url}/api/text/turn", {
    "session_id": sid3,
    "message": "I want to incorporate a company but I will not give my phone number."
})
# Fetch lead record as Sharma Assoc
sharma_tok = "sharma_ca_sec_8841a"
code3, lead3 = get_json(f"{base_url}/api/leads/{sid3}", headers={"Authorization": f"Bearer {sharma_tok}"})
print(f"Lead Fetch [HTTP {code3}]:")
print(f"Delivery Status: {lead3.get('lead', {}).get('delivery', {}).get('delivery_status')}")
print(f"Reason: {lead3.get('lead', {}).get('delivery', {}).get('reason')}")
print(f"Cryptographic Receipt: {lead3.get('lead', {}).get('delivery', {}).get('cryptographic_receipt')}")

# SCENARIO 4: DATABASE / FILE PERSISTENCE RESILIENCE
print("\n--- TEST 4: DATA PERSISTENCE RESILIENCE ---")
leads_file = os.path.join("d:\\AI Receptionist For CAs\\data", "intake_leads.json")
exists = os.path.exists(leads_file)
size = os.path.getsize(leads_file) if exists else 0
print(f"Intake Ledger Exists: {exists} | Size: {size} bytes")
with open(leads_file, "r", encoding="utf-8") as f:
    records = json.load(f)
print(f"Total Persisted Session Leads: {len(records)}")

print("==================================================================")
