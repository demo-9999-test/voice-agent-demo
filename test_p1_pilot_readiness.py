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

def get_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.getcode(), json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8')

base_url = "http://localhost:8000"

print("==================================================================")
print("1. TEST COMPLETE END-TO-END LEAD CAPTURE & DELIVERY WORKFLOW")
print("==================================================================")
init = post_form(f"{base_url}/api/session/start", {"persona": "female"})
sid = init["session_id"]
print(f"Session Started: {sid}")

# Turn 1: Service Inquiry
print("\n--- Turn 1: Service Inquiry (Private Limited Incorporation) ---")
r1 = post_form(f"{base_url}/api/text/turn", {
    "session_id": sid,
    "message": "I want to incorporate a private limited software development company."
})
print("Agent Reply:", r1.get("reply"))

# Turn 2: Name Capture
print("\n--- Turn 2: Name Capture ---")
r2 = post_form(f"{base_url}/api/text/turn", {
    "session_id": sid,
    "message": "My name is Ankit Verma."
})
print("Agent Reply:", r2.get("reply"))

# Turn 3: Phone Capture & Validation
print("\n--- Turn 3: Phone Capture & Validation ---")
r3 = post_form(f"{base_url}/api/text/turn", {
    "session_id": sid,
    "message": "My mobile number is 9822334455."
})
print("Agent Reply:", r3.get("reply"))

print("\n==================================================================")
print("2. VERIFY SINGLE MONOTONIC LEAD & DELIVERY RECEIPT")
print("==================================================================")
# Check lead detail via authenticated endpoint
auth_token = "konrkx_ca_sec_9941a8"
code, lead_res = get_json(f"{base_url}/api/leads/{sid}", headers={"Authorization": f"Bearer {auth_token}"})
print(f"Authenticated Lead Fetch [HTTP {code}]:")
print(json.dumps(lead_res, ensure_ascii=False, indent=2))

print("\n==================================================================")
print("3. VERIFY SECURITY: UNAUTHENTICATED LEAD ACCESS REJECTION")
print("==================================================================")
unauth_code, unauth_body = get_json(f"{base_url}/api/leads/list")
print(f"Unauthenticated Access Check: HTTP {unauth_code} (Should be 401)")
