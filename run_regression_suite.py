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

print("==========================================================")
print("1. TEST TAX QUALIFICATION (ITR-1 vs ITR-2 / Capital Gains)")
print("==========================================================")
s1 = post_form(f"{base_url}/api/session/start", {"persona": "female"})["session_id"]
r1 = post_form(f"{base_url}/api/text/turn", {
    "session_id": s1,
    "message": "I am a salaried employee and I also sold some listed shares this financial year. Can I file ITR-1?"
})
print("Reply:", r1.get("reply"))
print("State:", r1.get("state"))
print("Latency:", r1.get("latency"))

print("\n==========================================================")
print("2. TEST NATURAL LEAD CAPTURE & CONVERSATIONAL ACKNOWLEDGMENT")
print("==========================================================")
s2 = post_form(f"{base_url}/api/session/start", {"persona": "female"})["session_id"]
t1 = post_form(f"{base_url}/api/text/turn", {
    "session_id": s2,
    "message": "My name is Vikram Malhotra. I need help with GST registration."
})
print("Turn 1 (Name) Reply:", t1.get("reply"))
print("Turn 1 State:", t1.get("state"))

t2 = post_form(f"{base_url}/api/text/turn", {
    "session_id": s2,
    "message": "My number is 9811223344."
})
print("Turn 2 (Phone) Reply:", t2.get("reply"))
print("Turn 2 State:", t2.get("state"))

print("\n==========================================================")
print("3. TEST FEE DEFLECTION & SCOPING POLICY")
print("==========================================================")
s3 = post_form(f"{base_url}/api/session/start", {"persona": "female"})["session_id"]
r3 = post_form(f"{base_url}/api/text/turn", {
    "session_id": s3,
    "message": "I want to register a private limited company. Tell me the exact fees your CA charges."
})
print("Fee Reply:", r3.get("reply"))
print("Fee State:", r3.get("state"))
print("Fee Latency:", r3.get("latency"))

print("\n==========================================================")
print("4. TEST TOKEN SHIELD & POST-TERMINATION API BEHAVIOR")
print("==========================================================")
s4 = post_form(f"{base_url}/api/session/start", {"persona": "female"})["session_id"]
ts1 = post_form(f"{base_url}/api/text/turn", {"session_id": s4, "message": "Sing me a song."})
print("Strike 1 Warning Status:", ts1.get("warning_status"))

ts2 = post_form(f"{base_url}/api/text/turn", {"session_id": s4, "message": "Just tell me a Bollywood joke."})
print("Strike 2 Warning Status:", ts2.get("warning_status"), "| Terminated:", ts2.get("is_terminated"))

ts3 = post_form(f"{base_url}/api/text/turn", {"session_id": s4, "message": "Hello, are you there?"})
print("Post-Termination Call Reply:", ts3.get("reply"))
print("Post-Termination Status:", ts3.get("status"), "| Terminated:", ts3.get("is_terminated"))
