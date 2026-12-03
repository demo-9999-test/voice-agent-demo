import urllib.request
import json
import hmac
import hashlib
import sys

sys.stdout.reconfigure(encoding='utf-8')

base_url = "http://localhost:8000"
GATEWAY_SECRET = "exotel_twilio_shared_gw_sec_2026"

def generate_gw_sig(lead_id, msg_id, event):
    payload = f"{lead_id}|{msg_id}|{event}"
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
print("P2.5 WEBHOOK SECURITY, REPLAY DEFENSE & OUTBOX AUDIT")
print("==================================================================")

lead_id = "lead_1794332204718"
msg_id = "msg_carrier_exotel_1001"

# TEST 1: Unsigned Webhook Callback -> Must be rejected with 401
c1, r1 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "accepted"
})
print(f"Test 1 (Unsigned Callback): HTTP {c1} -> {r1.get('detail')}")

# TEST 2: Forged / Invalid Signature Callback -> Must be rejected with 401
c2, r2 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "accepted"
}, headers={"X-Gateway-Signature": "sha256=invalid_forged_hash_12345"})
print(f"Test 2 (Forged Signature): HTTP {c2} -> {r2.get('detail')}")

# TEST 3: Authenticated Gateway Accepted Callback -> 200 OK
valid_sig_acc = generate_gw_sig(lead_id, msg_id, "accepted")
c3, r3 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "accepted"
}, headers={"X-Gateway-Signature": f"sha256={valid_sig_acc}"})
print(f"Test 3 (Valid Signature Accepted): HTTP {c3} -> state={r3.get('current_delivery_state', {}).get('delivery_status')}")

# TEST 4: Authenticated Gateway Delivered Callback -> 200 OK with HMAC integrity receipt
valid_sig_dlv = generate_gw_sig(lead_id, msg_id, "delivered")
c4, r4 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "delivered"
}, headers={"X-Gateway-Signature": f"sha256={valid_sig_dlv}"})
print(f"Test 4 (Valid Signature Delivered): HTTP {c4} -> state={r4.get('current_delivery_state', {}).get('delivery_status')}")
print(f"Receipt Generated: {r4.get('current_delivery_state', {}).get('cryptographic_receipt')}")

# TEST 5: Monotonicity & Replay Test (Accepted arrives after Delivered) -> Must NOT regress state!
c5, r5 = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": msg_id,
    "event_type": "accepted"
}, headers={"X-Gateway-Signature": f"sha256={valid_sig_acc}"})
print(f"Test 5 (Out-of-Order / Replay Accepted): HTTP {c5} -> state={r5.get('current_delivery_state', {}).get('delivery_status')} (Must remain notification_delivered!)")

# Trigger a fresh turn with phone to populate outbox queue
init = post_form(f"{base_url}/api/session/start", {"persona": "female"})[1]
sid = init["session_id"]
post_form(f"{base_url}/api/text/turn", {
    "session_id": sid,
    "message": "I need help with GST and my phone is 9811223344."
})

# TEST 6: Verify Durable Outbox Queue on Disk
with open("d:\\AI Receptionist For CAs\\data\\notification_outbox.json", "r", encoding="utf-8") as f:
    outbox_data = json.load(f)
print(f"\nTest 6 (Durable Outbox Record on Disk):")
print(f"Total Outbox Jobs Persisted: {len(outbox_data)}")
fresh_lead_id = f"lead_{sid.replace('sess_', '')}"
if fresh_lead_id in outbox_data:
    print(f"Job Status: {outbox_data[fresh_lead_id].get('status')} | Idempotency Key: {outbox_data[fresh_lead_id].get('idempotency_key')}")
print("==================================================================")
