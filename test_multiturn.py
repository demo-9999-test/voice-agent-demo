import urllib.request
import json
import sys

# Ensure UTF-8 output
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

base_url = "http://localhost:8000"

print("=== Turn 2 ===")
res2 = post_form(f"{base_url}/api/text/turn", {
    "session_id": "sess_1794322053170",
    "message": "My name is Rahul Sharma. I run a small trading business and I need GST registration."
})
print("Turn 2 reply:", res2.get("reply"))
print("Turn 2 state:", json.dumps(res2.get("state", {}), indent=2))
print("Turn 2 latency:", json.dumps(res2.get("latency", {})))

print("\n=== Turn 3 ===")
res3 = post_form(f"{base_url}/api/text/turn", {
    "session_id": "sess_1794322053170",
    "message": "My phone number is 9876543210."
})
print("Turn 3 reply:", res3.get("reply"))
print("Turn 3 state:", json.dumps(res3.get("state", {}), indent=2))
print("Turn 3 latency:", json.dumps(res3.get("latency", {})))

print("\n=== Turn 4 ===")
res4 = post_form(f"{base_url}/api/text/turn", {
    "session_id": "sess_1794322053170",
    "message": "Can you tell me what service I contacted you for?"
})
print("Turn 4 reply:", res4.get("reply"))
print("Turn 4 state:", json.dumps(res4.get("state", {}), indent=2))
print("Turn 4 latency:", json.dumps(res4.get("latency", {})))
