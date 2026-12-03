import urllib.request
import json
import time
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
print("TESTING 4-STAGE RIGOROUS NOTIFICATION LIFECYCLE & CALLBACK AUDIT")
print("==================================================================")

auth_tok = "sharma_ca_sec_8841a"

# 1. Turn 1: Caller inquires without phone number
init = post_form(f"{base_url}/api/session/start", {"persona": "female"})
sid = init["session_id"]
post_form(f"{base_url}/api/text/turn", {
    "session_id": sid,
    "message": "I want to register an LLP firm."
})
lead_1 = get_json(f"{base_url}/api/leads/{sid}", auth_tok)["lead"]
print(f"STATE 1 (Inquiry without phone):")
print(f"  delivery_status: {lead_1['delivery']['delivery_status']}")
print(f"  reason: {lead_1['delivery'].get('reason')}")
print(f"  receipt: {lead_1['delivery'].get('cryptographic_receipt')}")

# 2. Turn 2: Caller provides format-valid Indian phone number
post_form(f"{base_url}/api/text/turn", {
    "session_id": sid,
    "message": "My number is 9876543210."
})
lead_2 = get_json(f"{base_url}/api/leads/{sid}", auth_tok)["lead"]
print(f"\nSTATE 2 (Phone Acquired -> Queued, NOT Delivered!):")
print(f"  delivery_status: {lead_2['delivery']['delivery_status']}")
print(f"  queued_timestamp: {lead_2['delivery'].get('queued_timestamp')}")
print(f"  receipt: {lead_2['delivery'].get('cryptographic_receipt')} (Must be None!)")

# 3. Simulate Provider Gateway Webhook: ACCEPTED
lead_id = lead_2["lead_id"]
res_accept = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": "msg_ext_gw_9921",
    "event_type": "accepted"
})
lead_3 = get_json(f"{base_url}/api/leads/{sid}", auth_tok)["lead"]
print(f"\nSTATE 3 (Provider Gateway Accepted Webhook):")
print(f"  delivery_status: {lead_3['delivery']['delivery_status']}")
print(f"  provider_message_id: {lead_3['delivery'].get('provider_message_id')}")
print(f"  receipt: {lead_3['delivery'].get('cryptographic_receipt')} (Must be None!)")

# 4. Simulate Provider Gateway Webhook: CONFIRMED DELIVERED
res_deliv = post_form(f"{base_url}/api/notifications/callback", {
    "lead_id": lead_id,
    "provider_message_id": "msg_ext_gw_9921",
    "event_type": "delivered"
})
lead_4 = get_json(f"{base_url}/api/leads/{sid}", auth_tok)["lead"]
print(f"\nSTATE 4 (Provider Delivery Receipt Confirmed):")
print(f"  delivery_status: {lead_4['delivery']['delivery_status']}")
print(f"  delivery_timestamp: {lead_4['delivery'].get('delivery_timestamp')}")
print(f"  provider_message_id: {lead_4['delivery'].get('provider_message_id')}")
print(f"  cryptographic_receipt: {lead_4['delivery'].get('cryptographic_receipt')}")
print("==================================================================")
