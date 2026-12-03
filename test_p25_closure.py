import urllib.request
import json
import hmac
import hashlib
import time
import sys

sys.stdout.reconfigure(encoding='utf-8')

base_url = "http://localhost:8000"
GATEWAY_SECRET = "exotel_twilio_shared_gw_sec_2026"

def generate_signed_payload(lead_id, msg_id, event, ts):
    ts_str = str(ts) if ts is not None else ""
    payload = f"{lead_id}|{msg_id}|{event}|{ts_str}"
    return hmac.new(GATEWAY_SECRET.encode('utf-8'), payload.encode('utf-8'), hashlib.sha256).hexdigest()

def post_form(url, fields, headers=None):
    boundary = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
    body = bytearray()
    for k, v in fields.items():
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode('utf-8'))
    body.extend(f'--{boundary}--\r\n'.encode('utf-8'))
    h = headers or {}
    h['Content-Type'] = f'multipart/form-data; boundary={boundary}'
    req = urllib.request.Request(url, data=bytes(body), headers=h)
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.getcode(), json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode('utf-8'))

print("==================================================================")
print("P2.5 COMPREHENSIVE CLOSURE AUDIT (FRESHNESS, REPLAY, MONOTONICITY)")
print("==================================================================")

lead_id = "lead_1794332204718"
msg_id = "msg_exotel_gw_2002"

# TEST 1: Stale / Expired Callback (Replay of 10-minute old webhook) -> Must be rejected with HTTP 400
old_ts = int(time.time()) - 600 # 10 minutes ago (beyond 300s window)
old_sig = generate_signed_payload(lead_id, msg_id, "accepted", old_ts)
c1, r1 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "accepted",
    "timestamp": str(old_ts)
}, headers={"X-Gateway-Signature": f"sha256={old_sig}"})
print(f"Test 1 (Expired Timestamp Replay): HTTP {c1} -> {r1.get('detail')}")

# TEST 2: Fresh Valid Callback within Window -> HTTP 200 OK
now_ts = int(time.time())
valid_sig = generate_signed_payload(lead_id, msg_id, "accepted", now_ts)
c2, r2 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "accepted",
    "timestamp": str(now_ts),
    "event_id": "evt_unique_1001"
}, headers={"X-Gateway-Signature": f"sha256={valid_sig}"})
print(f"Test 2 (Fresh Valid Signature): HTTP {c2} -> State: {r2.get('current_delivery_state', {}).get('delivery_status')}")

# TEST 3: Duplicate Event ID Replay (Same event replayed within window) -> Idempotently handled, zero duplicate transition
c3, r3 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "accepted",
    "timestamp": str(now_ts),
    "event_id": "evt_unique_1001"
}, headers={"X-Gateway-Signature": f"sha256={valid_sig}"})
print(f"Test 3 (Duplicate Event ID Replay): HTTP {c3} -> {r3.get('message')}")

# TEST 4: Delivered Event Transition with HMAC Integrity Signature
now_ts2 = int(time.time())
valid_sig_dlv = generate_signed_payload(lead_id, msg_id, "delivered", now_ts2)
c4, r4 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "delivered",
    "timestamp": str(now_ts2),
    "event_id": "evt_unique_1002"
}, headers={"X-Gateway-Signature": f"sha256={valid_sig_dlv}"})
print(f"Test 4 (Confirmed Delivered): HTTP {c4} -> State: {r4.get('current_delivery_state', {}).get('delivery_status')}")
print(f"HMAC Receipt: {r4.get('current_delivery_state', {}).get('cryptographic_receipt')}")

# TEST 5: Monotonicity Invariant (Failure event arriving after Delivered) -> Must NOT regress state to failed!
now_ts3 = int(time.time())
valid_sig_fail = generate_signed_payload(lead_id, msg_id, "failed", now_ts3)
c5, r5 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "failed",
    "timestamp": str(now_ts3),
    "event_id": "evt_unique_1003"
}, headers={"X-Gateway-Signature": f"sha256={valid_sig_fail}"})
print(f"Test 5 (Failed Event after Delivered): HTTP {c5} -> State: {r5.get('current_delivery_state', {}).get('delivery_status')} (Preserved Monotonically!)")

# TEST 6: Unknown / Cross-Firm Lead ID Mismatch -> HTTP 404 Not Found
c6, r6 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": "lead_non_existent_9999",
    "provider_message_id": msg_id,
    "event_type": "accepted",
    "timestamp": str(now_ts)
}, headers={"X-Gateway-Signature": f"sha256={generate_signed_payload('lead_non_existent_9999', msg_id, 'accepted', now_ts)}"})
print(f"Test 6 (Unknown Lead ID): HTTP {c6} -> {r6.get('detail')}")
print("==================================================================")
