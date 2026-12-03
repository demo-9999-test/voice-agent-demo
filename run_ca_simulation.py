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

print("==================================================================")
print("STARTING CA CUSTOMER SIMULATION (SESSION CREATION)")
print("==================================================================")
init_resp = post_form(f"{base_url}/api/session/start", {"persona": "female"})
session_id = init_resp["session_id"]
print(f"Generated Session ID: {session_id}")
print("Agent Greeting:", init_resp.get("reply"))

# Test 1: Managing Partner Inquiry
print("\n------------------------------------------------------------------")
print("TEST 1: Managing Partner Operational & ROI Query")
print("------------------------------------------------------------------")
msg_1 = (
    "I am a managing partner at a CA firm with four partners. We receive around 70 to 100 calls every day. "
    "Many calls are from existing clients asking about filing status, GST returns and documentation. "
    "We also receive new enquiries for GST registration, company incorporation and income tax filing. "
    "How exactly can your receptionist save our time?"
)
resp_1 = post_form(f"{base_url}/api/text/turn", {"session_id": session_id, "message": msg_1})
print("TEST 1 FULL JSON RESPONSE:")
print(json.dumps(resp_1, ensure_ascii=False, indent=2))

# Test 2: Existing Client Handling
print("\n------------------------------------------------------------------")
print("TEST 2: Existing Client Status Handling")
print("------------------------------------------------------------------")
msg_2 = "What happens when an existing client calls asking about their ITR filing status? Can your AI check their actual filing status?"
resp_2 = post_form(f"{base_url}/api/text/turn", {"session_id": session_id, "message": msg_2})
print("TEST 2 FULL JSON RESPONSE:")
print(json.dumps(resp_2, ensure_ascii=False, indent=2))

# Test 3: Business Lead Qualification
print("\n------------------------------------------------------------------")
print("TEST 3: Business Lead Qualification & Callback Workflow")
print("------------------------------------------------------------------")
msg_3 = "What happens when someone calls asking to register a private limited company? How do you make sure this enquiry reaches our CA?"
resp_3 = post_form(f"{base_url}/api/text/turn", {"session_id": session_id, "message": msg_3})
print("TEST 3 FULL JSON RESPONSE:")
print(json.dumps(resp_3, ensure_ascii=False, indent=2))

# Test 4: Commercial Objection
print("\n------------------------------------------------------------------")
print("TEST 4: Commercial Objection (2 Human Receptionists Already)")
print("------------------------------------------------------------------")
msg_4 = "I already have two receptionists. Why should I pay for your AI receptionist?"
resp_4 = post_form(f"{base_url}/api/text/turn", {"session_id": session_id, "message": msg_4})
print("TEST 4 FULL JSON RESPONSE:")
print(json.dumps(resp_4, ensure_ascii=False, indent=2))
