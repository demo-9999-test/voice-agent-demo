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
        try:
            return e.code, json.loads(e.read().decode('utf-8'))
        except Exception:
            return e.code, e.reason

base_url = "http://localhost:8000"

print("==================================================================")
print("1. VERIFY HMAC-SHA256 CRYPTOGRAPHIC DELIVERY & PHONE FORMAT VALIDATION")
print("==================================================================")
init = post_form(f"{base_url}/api/session/start", {"persona": "female"})
sid = init["session_id"]
post_form(f"{base_url}/api/text/turn", {"session_id": sid, "message": "I need help with Pvt Ltd registration."})
post_form(f"{base_url}/api/text/turn", {"session_id": sid, "message": "My name is Rajesh Goel."})
# Turn with format-valid Indian mobile number (10 digits starting with 6-9)
post_form(f"{base_url}/api/text/turn", {"session_id": sid, "message": "Call me on 9811998877."})

# Fetch lead as Firm Sharma (the lead owner)
sharma_token = "sharma_ca_sec_8841a"
code, lead_res = get_json(f"{base_url}/api/leads/{sid}", headers={"Authorization": f"Bearer {sharma_token}"})
print(f"Lead Fetch [HTTP {code}]:")
print(json.dumps(lead_res.get("lead", {}).get("delivery", {}), indent=2))
print("Requirement Summary Privacy Check (No raw phone leaked into summary):")
print(lead_res.get("lead", {}).get("requirement_summary"))

print("\n==================================================================")
print("2. VERIFY MULTI-TENANT AUTHORIZATION & IDOR PREVENTION")
print("==================================================================")
# Test A: Missing Token -> 401
c_none, r_none = get_json(f"{base_url}/api/leads/list")
print(f"Test A (No Token): HTTP {c_none} -> {r_none}")

# Test B: Invalid Token -> 401
c_bad, r_bad = get_json(f"{base_url}/api/leads/list", headers={"Authorization": "Bearer invalid_secret_123"})
print(f"Test B (Invalid Token): HTTP {c_bad} -> {r_bad}")

# Test C: Cross-Tenant Access / IDOR Attack -> 403 Forbidden
# Firm Gupta trying to access Firm Sharma's lead
gupta_token = "gupta_tax_sec_3312b"
c_idor, r_idor = get_json(f"{base_url}/api/leads/{sid}", headers={"Authorization": f"Bearer {gupta_token}"})
print(f"Test C (IDOR Attack: Gupta accessing Sharma's lead): HTTP {c_idor} -> {r_idor}")

# Test D: Valid Tenant Access -> 200 OK
c_ok, r_ok = get_json(f"{base_url}/api/leads/{sid}", headers={"Authorization": f"Bearer {sharma_token}"})
print(f"Test D (Owner Access: Sharma accessing Sharma's lead): HTTP {c_ok}")
