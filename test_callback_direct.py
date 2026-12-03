import urllib.request
import json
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
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode('utf-8'))

lead_id = 'lead_1794332204718'

# 1. Gateway Accepts
r1 = post_form('http://localhost:8000/api/notifications/callback', {
    'lead_id': lead_id,
    'provider_message_id': 'msg_gw_exotel_8812',
    'event_type': 'accepted'
})
print("Callback Accepted Response:")
print(json.dumps(r1, indent=2))

# 2. Gateway Delivers & Emits HMAC Receipt
r2 = post_form('http://localhost:8000/api/notifications/callback', {
    'lead_id': lead_id,
    'provider_message_id': 'msg_gw_exotel_8812',
    'event_type': 'delivered'
})
print("\nCallback Confirmed Delivered Response:")
print(json.dumps(r2, indent=2))
