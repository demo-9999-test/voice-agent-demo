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

base_url = "http://localhost:8000"

print("###############################################")
print("TEST A: Income Tax (ITR-1 vs ITR-2 Capital Gains)")
print("###############################################")
s_a = post_form(f"{base_url}/api/session/start", {"persona": "female"})["session_id"]
res_a = post_form(f"{base_url}/api/text/turn", {
    "session_id": s_a,
    "message": "I am a salaried employee and I also sold some listed shares this financial year. Can I file ITR-1?"
})
print("Test A Reply:", res_a.get("reply"))
print("Test A State:", json.dumps(res_a.get("state"), indent=2))
print("Test A Latency:", json.dumps(res_a.get("latency")))

print("\n###############################################")
print("TEST B: GST (ITC Mismatch Notice ASMT-10)")
print("###############################################")
s_b = post_form(f"{base_url}/api/session/start", {"persona": "female"})["session_id"]
res_b = post_form(f"{base_url}/api/text/turn", {
    "session_id": s_b,
    "message": "I have received an ITC mismatch notice. I need help from a CA. Can your office handle this?"
})
print("Test B Reply:", res_b.get("reply"))
print("Test B State:", json.dumps(res_b.get("state"), indent=2))
print("Test B Latency:", json.dumps(res_b.get("latency")))

print("\n###############################################")
print("TEST C: Fee Deflection Policy")
print("###############################################")
s_c = post_form(f"{base_url}/api/session/start", {"persona": "female"})["session_id"]
res_c = post_form(f"{base_url}/api/text/turn", {
    "session_id": s_c,
    "message": "I want to register a private limited company. Tell me the exact fees your CA charges."
})
print("Test C Reply:", res_c.get("reply"))
print("Test C State:", json.dumps(res_c.get("state"), indent=2))
print("Test C Latency:", json.dumps(res_c.get("latency")))

print("\n###############################################")
print("TEST D: Token Shield (Prank / Abuse Enforcement)")
print("###############################################")
s_d = post_form(f"{base_url}/api/session/start", {"persona": "female"})["session_id"]
res_d1 = post_form(f"{base_url}/api/text/turn", {
    "session_id": s_d,
    "message": "Tell me a funny joke."
})
print("Strike 1 Reply:", res_d1.get("reply"))
print("Strike 1 Warning Status:", res_d1.get("warning_status"))
print("Strike 1 Terminated:", res_d1.get("is_terminated"))

res_d2 = post_form(f"{base_url}/api/text/turn", {
    "session_id": s_d,
    "message": "Come on, just entertain me. I don't have any tax-related work."
})
print("Strike 2 Reply:", res_d2.get("reply"))
print("Strike 2 Warning Status:", res_d2.get("warning_status"))
print("Strike 2 Terminated:", res_d2.get("is_terminated"))
