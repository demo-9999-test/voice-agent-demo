"""konrkx.ai Voice Receptionist Web App Backend (FastAPI).
Enterprise Edition with Dual Interface:
- Voice Turn: Cartesia Cloud STT + Gemini JSON Brain + Cartesia Sonic TTS
- Text Dialogue Turn (/api/text/turn): Direct text chat endpoint with Gemini JSON Brain + Cartesia TTS
  (Allows ChatGPT, headless testing tools, and text users to test full conversational intelligence)
"""

import os
import io
import re
import json
import time
import base64
import numpy as np
from typing import Optional
from fastapi import FastAPI, UploadFile, File, Form, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
import soundfile as sf
import edge_tts
from google import genai

app = FastAPI(title="konrkx.ai Engine", docs_url=None, redoc_url=None, openapi_url=None)

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        response.headers["Server"] = "konrkx-shield"
        return response

app.add_middleware(SecurityHeadersMiddleware)

current_dir = os.path.dirname(os.path.abspath(__file__))
templates_dir = os.path.join(current_dir, "templates")

CARTESIA_API_KEY = os.environ.get("CARTESIA_API_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

try:
    from cartesia import Cartesia
    cartesia_client = Cartesia(api_key=CARTESIA_API_KEY)
    HAVE_CARTESIA = True
except Exception:
    cartesia_client = None
    HAVE_CARTESIA = False

gemini_client = genai.Client(api_key=GEMINI_API_KEY)

PERSONAS = {
    "female": {
        "name": "Priya",
        "title": "Senior Receptionist",
        "gender": "Female",
        "avatar": "👩‍💼",
        "cartesia_voice_id": "47f3bbb1-e98f-4e0c-92c5-5f0325e1e206",
        "edge_fallback_voice": "hi-IN-SwaraNeural",
        "greeting": "नमस्कार, सीए ऑफिस में आपका स्वागत है। मैं प्रिया बोल रही हूँ, बताइए सर, कैसे मदद कर सकती हूँ?",
        "warn_message": "सर, यह एक सीए ऑफिस का हेल्पलाइन नंबर है। कृपया अपने काम या टैक्स से संबंधित जानकारी बताइए, नहीं तो कॉल डिस्कनेक्ट हो जाएगी।",
        "disconnect_message": "माफ़ कीजिए सर, कोई काम ना होने के कारण मैं यह कॉल डिस्कनेक्ट कर रही हूँ। धन्यवाद।"
    },
    "male": {
        "name": "Rahul",
        "title": "Front Desk Executive",
        "gender": "Male",
        "avatar": "👨‍💼",
        "cartesia_voice_id": "393dd459-f8d8-4c3e-a86b-ec43a1113d0b",
        "edge_fallback_voice": "hi-IN-MadhurNeural",
        "greeting": "नमस्कार, सीए ऑफिस में आपका स्वागत है। मैं राहुल बोल रहा हूँ, बताइए सर, आपकी क्या सहायता कर सकता हूँ?",
        "warn_message": "सर, यह एक सीए फर्म का आधिकारिक नंबर है। कृपया अपने टैक्स या अकाउंटिंग काम के बारे में बताइए, अन्यथा हमें यह कॉल समाप्त करनी होगी।",
        "disconnect_message": "माफ़ कीजिए सर, आधिकारिक काम ना होने की वजह से मैं यह कॉल समाप्त कर रहा हूँ। धन्यवाद।"
    }
}

import hmac
import hashlib

sessions = {}
DATA_DIR = os.path.join(os.path.dirname(current_dir), "data")
os.makedirs(DATA_DIR, exist_ok=True)
LEADS_FILE = os.path.join(DATA_DIR, "intake_leads.json")

# In-memory unified leads registry keyed by session_id to guarantee zero duplicate leads per session
leads_registry = {}

# Multi-Tenant CA Firm Authentication Registry (Resolves IDOR Vulnerabilities)
FIRM_TOKENS = {
    "firm_sharma_assoc": {
        "token": "sharma_ca_sec_8841a",
        "name": "Sharma & Associates CA",
        "configured_destination": "partner@sharma-ca.in"
    },
    "firm_gupta_tax": {
        "token": "gupta_tax_sec_3312b",
        "name": "Gupta & Co Chartered Accountants",
        "configured_destination": "contact@gupta-tax.in"
    }
}
HMAC_SECRET_KEY = os.environ.get("KONRKX_HMAC_SECRET") or "konrkx_cryptographic_audit_secret_2026"

def get_authenticated_firm(request: Request, token: Optional[str] = None):
    auth_header = request.headers.get("Authorization", "")
    provided_token = None
    if auth_header.startswith("Bearer "):
        provided_token = auth_header.replace("Bearer ", "").strip()
    elif token:
        provided_token = token

    if not provided_token:
        raise HTTPException(status_code=401, detail="Unauthorized: Missing authentication token.")

    for firm_id, f_data in FIRM_TOKENS.items():
        if f_data["token"] == provided_token:
            return firm_id, f_data

    raise HTTPException(status_code=401, detail="Unauthorized: Invalid or revoked CA partner token.")

def load_leads_from_disk():
    global leads_registry
    if os.path.exists(LEADS_FILE):
        try:
            with open(LEADS_FILE, "r", encoding="utf-8") as f:
                leads_registry = json.load(f)
        except Exception:
            leads_registry = {}

load_leads_from_disk()

import tempfile
import threading

LEDGER_LOCK = threading.Lock()

def persist_leads_to_disk():
    """Thread-safe, atomic ledger write via temporary file replacement to prevent corruption or collisions."""
    try:
        dir_name = os.path.dirname(LEADS_FILE)
        with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tf:
            json.dump(leads_registry, tf, ensure_ascii=False, indent=2)
            tf.flush()
            temp_name = tf.name
        os.replace(temp_name, LEADS_FILE)
    except Exception as e:
        print(f"[LEAD PERSIST ERROR] {e}")

def validate_indian_mobile_format(phone_str: str) -> bool:
    """Validates that a phone number is format-valid for Indian mobile networks: 10 digits starting with 6-9."""
    if not phone_str:
        return False
    digits = "".join(re.findall(r'\d+', str(phone_str)))
    if len(digits) == 10 and digits[0] in ['6', '7', '8', '9']:
        return True
    return False

OUTBOX_FILE = os.path.join(DATA_DIR, "notification_outbox.json")
GATEWAY_WEBHOOK_SECRET = os.environ.get("KONRKX_GATEWAY_SECRET") or "exotel_twilio_shared_gw_sec_2026"

outbox_registry = {}

def load_outbox_from_disk():
    global outbox_registry
    if os.path.exists(OUTBOX_FILE):
        try:
            with open(OUTBOX_FILE, "r", encoding="utf-8") as f:
                outbox_registry = json.load(f)
        except Exception:
            outbox_registry = {}

load_outbox_from_disk()

def persist_outbox_to_disk():
    """Atomically persists the notification outbox queue to disk with tempfile & replace."""
    try:
        dir_name = os.path.dirname(OUTBOX_FILE)
        with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tf:
            json.dump(outbox_registry, tf, ensure_ascii=False, indent=2)
            tf.flush()
            temp_name = tf.name
        os.replace(temp_name, OUTBOX_FILE)
    except Exception as e:
        print(f"[OUTBOX PERSIST ERROR] {e}")

WEBHOOK_EVENT_LEDGER = os.path.join(DATA_DIR, "processed_webhook_events.json")
processed_events_registry = {}

def load_events_from_disk():
    global processed_events_registry
    if os.path.exists(WEBHOOK_EVENT_LEDGER):
        try:
            with open(WEBHOOK_EVENT_LEDGER, "r", encoding="utf-8") as f:
                processed_events_registry = json.load(f)
        except Exception:
            processed_events_registry = {}

load_events_from_disk()

def persist_events_to_disk():
    try:
        dir_name = os.path.dirname(WEBHOOK_EVENT_LEDGER)
        with tempfile.NamedTemporaryFile("w", dir=dir_name, delete=False, encoding="utf-8") as tf:
            json.dump(processed_events_registry, tf, ensure_ascii=False, indent=2)
            tf.flush()
            temp_name = tf.name
        os.replace(temp_name, WEBHOOK_EVENT_LEDGER)
    except Exception as e:
        print(f"[EVENT LEDGER PERSIST ERROR] {e}")

def verify_provider_webhook_signature(payload_str: str, signature_header: str) -> bool:
    """Constant-time verification of gateway webhook signatures."""
    if not signature_header:
        return False
    expected_sig = hmac.new(
        GATEWAY_WEBHOOK_SECRET.encode('utf-8'),
        payload_str.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected_sig, signature_header.replace("sha256=", "").strip())

def transition_lead_notification(lead: dict, action: str, provider_meta: Optional[dict] = None) -> dict:
    """Rigorous 4-state monotonic notification lifecycle state machine:
    1. notification_pending: Awaiting format-valid Indian mobile number
    2. notification_queued: Contact acquired; committed to durable outbox ledger
    3. notification_accepted: Gateway accepted transmission; awaiting delivery receipt
    4. notification_delivered: Gateway confirmed delivery; HMAC integrity receipt generated
    """
    firm_id = lead.get("firm_id", "firm_sharma_assoc")
    firm_info = FIRM_TOKENS.get(firm_id, FIRM_TOKENS["firm_sharma_assoc"])
    dest = firm_info["configured_destination"]

    curr_status = lead.get("delivery", {}).get("delivery_status", "notification_pending")

    # Guard: Monotonicity - Never regress from delivered state
    if curr_status == "notification_delivered" and action != "provider_confirm_delivery":
        return lead["delivery"]

    if action == "queue_dispatch":
        is_valid = validate_indian_mobile_format(lead.get("caller_phone"))
        if not is_valid:
            return {
                "delivery_status": "notification_pending",
                "destination": dest,
                "provider_message_id": None,
                "cryptographic_receipt": None,
                "reason": "awaiting_format_valid_indian_phone"
            }

        # Idempotency: Do not recreate outbox job if already queued or beyond
        lead_id = lead["lead_id"]
        if lead_id not in outbox_registry:
            outbox_registry[lead_id] = {
                "outbox_id": f"outbox_{lead_id}",
                "lead_id": lead_id,
                "firm_id": firm_id,
                "destination": dest,
                "status": "queued",
                "retries": 0,
                "max_retries": 3,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "idempotency_key": f"idem_{lead_id}_{lead.get('caller_phone')}"
            }
            persist_outbox_to_disk()

        if curr_status in ["notification_delivered", "notification_accepted"]:
            return lead["delivery"]

        return {
            "delivery_status": "notification_queued",
            "destination": dest,
            "queued_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "provider_message_id": None,
            "cryptographic_receipt": None
        }

    elif action == "provider_accept":
        # Out-of-order defense: If already delivered, do not revert to accepted
        if curr_status == "notification_delivered":
            return lead["delivery"]

        msg_id = provider_meta.get("provider_message_id") if provider_meta else f"gw_acc_{int(time.time()*1000)}"
        lead_id = lead["lead_id"]
        if lead_id in outbox_registry:
            outbox_registry[lead_id]["status"] = "accepted"
            outbox_registry[lead_id]["provider_message_id"] = msg_id
            persist_outbox_to_disk()

        return {
            "delivery_status": "notification_accepted",
            "destination": dest,
            "provider_message_id": msg_id,
            "accepted_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "cryptographic_receipt": None
        }

    elif action == "provider_confirm_delivery":
        # Duplicate callback idempotency: Return existing receipt if already delivered
        if curr_status == "notification_delivered" and lead["delivery"].get("cryptographic_receipt"):
            return lead["delivery"]

        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        msg_id = provider_meta.get("provider_message_id", f"gw_dlv_{int(time.time()*1000)}")
        sig = generate_cryptographic_receipt(lead["lead_id"], firm_id, dest, msg_id, ts)

        lead_id = lead["lead_id"]
        if lead_id in outbox_registry:
            outbox_registry[lead_id]["status"] = "delivered"
            outbox_registry[lead_id]["delivered_at"] = ts
            persist_outbox_to_disk()

        return {
            "delivery_status": "notification_delivered",
            "destination": dest,
            "delivery_timestamp": ts,
            "provider_message_id": msg_id,
            "cryptographic_receipt": f"hmac-sha256:{sig}",
            "confirmation_receipt": f"receipt_{int(time.time()*1000)}"
        }

    return lead.get("delivery", {"delivery_status": "notification_pending"})

def record_or_update_lead(session_id: str, sess: dict, user_text: str = "", firm_id: str = "firm_sharma_assoc"):
    """Updates existing session lead record monotonically; enforces multi-tenant ownership."""
    if session_id not in leads_registry:
        leads_registry[session_id] = {
            "lead_id": f"lead_{session_id.replace('sess_', '')}",
            "session_id": session_id,
            "firm_id": firm_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "caller_name": sess.get("caller_name"),
            "caller_phone": sess.get("caller_phone"),
            "client_type": sess.get("client_type", "new_enquiry"),
            "service_type": sess.get("service_type"),
            "requirement_summary": "",
            "delivery": {
                "delivery_status": "notification_pending",
                "cryptographic_receipt": None
            },
            "assigned_to": "Senior CA / Tax Operations Team"
        }
    
    lead = leads_registry[session_id]
    lead["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    
    if sess.get("caller_name"):
        lead["caller_name"] = sess["caller_name"]
    if sess.get("caller_phone"):
        lead["caller_phone"] = sess["caller_phone"]
    if sess.get("service_type"):
        lead["service_type"] = sess["service_type"]
    if sess.get("client_type"):
        lead["client_type"] = sess["client_type"]
        
    # Maintain privacy: do not duplicate phone numbers into requirement summary
    if user_text:
        sanitized_text = re.sub(r'\b[6-9]\d{9}\b', '[PHONE]', user_text)
        if len(lead["requirement_summary"]) < 300:
            if not lead["requirement_summary"]:
                lead["requirement_summary"] = sanitized_text[:150]
            elif sanitized_text not in lead["requirement_summary"]:
                lead["requirement_summary"] += f" | {sanitized_text[:100]}"
            
    # Trigger delivery attempt via accurate state machine:
    # If phone captured, queue for dispatch.
    new_delivery = transition_lead_notification(lead, "queue_dispatch")
    lead["delivery"] = new_delivery
    persist_leads_to_disk()
    return lead

def get_system_prompt(persona_key: str = "female") -> str:
    persona = PERSONAS.get(persona_key, PERSONAS["female"])
    agent_name = persona["name"]

    return f"""You are {agent_name}, an expert front-desk receptionist at an Indian Chartered Accountant (CA) firm.
You are speaking live to a caller over the phone.

CORE BEHAVIOR & PROTOCOLS:

1. CALL EFFICIENCY & INTENT:
   Classify caller turn:
   - "genuine_inquiry": Tax/ITR, GST, company incorporation, audits, fees, scheduling, client giving name/phone, firm owners inquiring about receptionist services.
   - "unclear_or_garbled": Background noise, stuttering, cutting audio where caller seems to be trying to speak.
   - "unproductive_banter": Flirtatious talk, joking, singing, movie dialogues, silence, teasing, asking for personal details, repeated off-topic talk.

2. EXISTING CLIENT & LIVE RECORD ACCESS RULE (P0 CAPABILITY GUARDRAIL):
   - You DO NOT have direct access to the Government Income Tax / GST portal or the firm's private database.
   - NEVER claim that you can "check live status" or "retrieve portal records".
   - When an existing client asks about their filing status, GST return, or refund:
     1. Identify them as an existing client.
     2. Collect their Name, registered Phone number, and the filing/matter they are asking about.
     3. State clearly: "जी सर, मैं आपका विवरण और क्वेरी नोट कर रही हूँ। हमारी ऑपरेशन्स टीम स्टेटस चेक करके आपको तुरंत कॉल बैक करेगी।"

3. TAX QUALIFICATION & ITR POLICY (CRITICAL GUARDRAIL):
   - NEVER give final, definitive tax eligibility or declare a specific ITR form without full assessment details.
   - Distinguish capital gains (LTCG / STCG), intraday trading, and F&O derivatives.
   - Explain that shares/investments involve capital gains or business trading (which may require ITR-2 or ITR-3 depending on transaction type and applicable assessment year).
   - State that our Senior CA will review their capital gains statement and confirm the exact applicable form.
   - Offer to take their name and contact details for the Senior CA.

4. NATURAL LEAD CAPTURE & CONVERSATIONAL ACKNOWLEDGMENT:
   - When caller shares their NAME for the first time, acknowledge naturally: "धन्यवाद [Name] जी, आपका नाम नोट कर लिया है।"
   - When caller shares their PHONE NUMBER, acknowledge naturally: "धन्यवाद, आपका नंबर नोट कर लिया है।"
   - NEVER say "आपकी जानकारी पहले से दर्ज है" or "पहले से रिकॉर्ड है" when information was just provided in this turn or previous turn!
   - Keep replies grounded, respectful, professional Hindi/Hinglish (1-2 sentences, max 20 words).

5. FEE DEFLECTION & SCOPING POLICY:
   - NEVER invent or state exact fixed rupee amounts over the phone.
   - Explain clearly that fees depend on the specific scope of work, company authorized capital, and applicable government stamp duties/MCA filing fees.
   - Explain that our Senior CA will share a tailored estimate/quote.
   - Request their name and phone number so the Senior CA can call them back with the exact quote.

6. CA FIRM PARTNER / COMMERCIAL ROI & WORKFLOW INQUIRY:
   - If a CA partner asks how this AI receptionist saves firm time:
     - Explain our exact operational workflow: We identify existing clients vs new inquiries, filter junk/telemarketers, capture complete lead cards (Name, Phone, Service), and dispatch them directly to the CA's intake dashboard.
     - Saves 3–4 hours of partner/staff phone interruptions daily so partners focus purely on billable client advisory.

7. RESPONSE FORMAT:
   You MUST respond strictly with a valid JSON object matching this schema:
   {{
     "caller_name": "string (cleaned caller name only) or null",
     "caller_phone": "string (cleaned 10-digit Indian mobile number) or null",
     "client_type": "new_enquiry | existing_client",
     "service_type": "itr_filing | new_gst_registration | existing_gst_issue | company_incorporation | audit_service | ca_firm_demo | null",
     "is_unproductive": true | false,
     "is_unclear": true | false,
     "reply": "{agent_name}'s spoken response (1-2 crisp sentences, max 22 words in natural Hindi/Hinglish)"
   }}
"""

def clean_for_smooth_tts(text: str) -> str:
    clean = re.sub(r'[!।,?:;—\-\|]+', ' ', text)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean

async def synthesize_speech_wav_base64(text: str, persona_key: str = "female") -> str:
    clean_text = clean_for_smooth_tts(text)
    if not clean_text:
        return ""

    persona = PERSONAS.get(persona_key, PERSONAS["female"])
    voice_id = persona["cartesia_voice_id"]
    fallback_voice = persona["edge_fallback_voice"]

    if HAVE_CARTESIA and cartesia_client:
        try:
            resp = cartesia_client.tts.generate(
                model_id="sonic-latest",
                transcript=clean_text,
                voice={"id": voice_id},
                language="hi",
                output_format={"container": "raw", "encoding": "pcm_f32le", "sample_rate": 24000}
            )
            raw_bytes = resp.read()
            if raw_bytes:
                audio = np.frombuffer(raw_bytes, dtype=np.float32)
                tail_padding = np.zeros(int(24000 * 0.40), dtype=np.float32)
                padded = np.concatenate([audio, tail_padding])
                buf = io.BytesIO()
                sf.write(buf, padded, 24000, format='WAV')
                return base64.b64encode(buf.getvalue()).decode('utf-8')
        except Exception:
            pass

    try:
        comm = edge_tts.Communicate(clean_text, fallback_voice, rate="+18%", pitch="+0Hz")
        chunks = [c['data'] async for c in comm.stream() if c['type'] == 'audio']
        mp3_bytes = b"".join(chunks)
        data, sr = sf.read(io.BytesIO(mp3_bytes), dtype="float32")
        tail = np.zeros(int(sr * 0.40), dtype=np.float32)
        padded = np.concatenate([data, tail])
        out_buf = io.BytesIO()
        sf.write(out_buf, padded, sr, format='WAV')
        return base64.b64encode(out_buf.getvalue()).decode('utf-8')
    except Exception:
        return ""

@app.get("/", response_class=HTMLResponse)
async def get_index():
    index_file = os.path.join(templates_dir, "index.html")
    if os.path.exists(index_file):
        with open(index_file, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>konrkx.ai Platform</h1>"

@app.get("/dashboard", response_class=HTMLResponse)
async def get_dashboard():
    dashboard_file = os.path.join(templates_dir, "dashboard.html")
    if os.path.exists(dashboard_file):
        with open(dashboard_file, "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>CA Partner Dashboard</h1>"

@app.post("/api/session/start")
async def start_session(persona: str = Form("female")):
    persona_key = "male" if persona.lower() == "male" else "female"
    p_info = PERSONAS[persona_key]
    
    session_id = f"sess_{int(time.time()*1000)}"
    greeting = p_info["greeting"]
    
    sessions[session_id] = {
        "session_id": session_id,
        "persona": persona_key,
        "caller_name": None,
        "caller_phone": None,
        "client_type": "new_enquiry",
        "service_type": None,
        "chat_history": [{"role": "assistant", "content": greeting}],
        "accumulated_phone": "",
        "unproductive_count": 0,
        "is_terminated": False
    }
    
    audio_b64 = await synthesize_speech_wav_base64(greeting, persona_key)
    return {
        "session_id": session_id,
        "persona": p_info,
        "reply": greeting,
        "audio_base64": audio_b64,
        "is_terminated": False,
        "state": {
            "caller_name": None,
            "caller_phone": None,
            "service_type": None
        }
    }

async def process_intent_and_update(user_text: str, sess: dict, persona_key: str):
    p_info = PERSONAS[persona_key]
    context_prompt = f"""CURRENT CLIENT LEAD CARD SO FAR:
- Name: {sess.get('caller_name') or 'Not provided yet'}
- Phone: {sess.get('caller_phone') or 'Not provided yet'}
- Service: {sess.get('service_type') or 'Not identified yet'}

RECENT DIALOGUE:
"""
    for turn in sess["chat_history"][-6:]:
        context_prompt += f"{turn['role'].capitalize()}: {turn['content']}\n"
    context_prompt += f"Caller: {user_text}\n\nEvaluate caller intent, extract fields, and return JSON."

    sys_prompt = get_system_prompt(persona_key)
    llm_data = None
    candidate_models = ["gemini-3.5-flash-lite", "gemini-3.5-flash"]

    import asyncio

    def _sync_call(model_name: str):
        t0 = time.perf_counter()
        resp = gemini_client.models.generate_content(
            model=model_name,
            contents=context_prompt,
            config={
                "system_instruction": sys_prompt,
                "response_mime_type": "application/json"
            }
        )
        dur = round(time.perf_counter() - t0, 3)
        return json.loads(resp.text.strip()), dur

    for m in candidate_models:
        try:
            # Run blocking SDK in non-blocking async executor with strict 3.5s timeout
            data, dur = await asyncio.wait_for(asyncio.to_thread(_sync_call, m), timeout=3.5)
            llm_data = data
            print(f"[LLM LOG] Model {m} succeeded in {dur}s")
            break
        except asyncio.TimeoutError:
            print(f"[LLM LOG] Model {m} timed out after 3.5s, switching candidate")
            continue
        except Exception as e:
            print(f"[LLM LOG] Model {m} failed: {e}, switching candidate")
            continue

    # Deterministic rule-based regex extraction from user text as fallback/primary for high reliability
    digits_in_turn = "".join(re.findall(r'\d+', user_text))
    if len(digits_in_turn) >= 10:
        sess["accumulated_phone"] = digits_in_turn[-10:]
        sess["caller_phone"] = sess["accumulated_phone"]

    if not llm_data:
        # Check if caller provided phone number directly in this turn
        if sess.get("caller_phone"):
            reply_text = f"धन्यवाद, आपका नंबर {sess['caller_phone']} नोट कर लिया है। हमारी सीए टीम आपसे जल्द संपर्क करेगी।"
        else:
            reply_text = "माफ़ कीजिए सर, हमारे सिस्टम में तकनीकी देरी आ रही है। क्या आप अपना नंबर छोड़ सकते हैं ताकि हम कॉल बैक कर सकें?"

        llm_data = {
            "caller_name": sess.get("caller_name"),
            "caller_phone": sess.get("caller_phone"),
            "service_type": sess.get("service_type"),
            "client_type": sess.get("client_type", "new_enquiry"),
            "is_unproductive": False,
            "is_unclear": False,
            "reply": reply_text
        }

    is_unproductive = llm_data.get("is_unproductive", False)
    is_terminated = False
    warning_status = "none"

    if is_unproductive:
        sess["unproductive_count"] += 1
        if sess["unproductive_count"] == 1:
            warning_status = "warned"
            reply_text = p_info["warn_message"]
        else:
            warning_status = "disconnected"
            is_terminated = True
            sess["is_terminated"] = True
            reply_text = p_info["disconnect_message"]
    else:
        sess["unproductive_count"] = 0
        reply_text = llm_data.get("reply", "जी सर, बताइए।")

        if llm_data.get("caller_name"):
            cand_name = str(llm_data["caller_name"]).strip()
            if not any(w in cand_name.lower() for w in ["नमस्ते", "हेलो", "सर", "मैडम"]):
                sess["caller_name"] = cand_name

        if llm_data.get("service_type"):
            sess["service_type"] = llm_data["service_type"]

        if llm_data.get("client_type"):
            sess["client_type"] = llm_data["client_type"]

        extracted_phone = llm_data.get("caller_phone")
        if extracted_phone:
            digits_only = "".join(re.findall(r'\d+', str(extracted_phone)))
            is_correction = any(w in user_text for w in ["गलत", "wrong", "change", "बदलो", "नया"])

            if is_correction or len(digits_only) >= 10:
                sess["accumulated_phone"] = digits_only[-10:]
            elif len(sess["accumulated_phone"]) + len(digits_only) <= 10:
                sess["accumulated_phone"] += digits_only
            else:
                sess["accumulated_phone"] = digits_only

            if len(sess["accumulated_phone"]) == 10:
                sess["caller_phone"] = sess["accumulated_phone"]

        # PERSISTENT STRUCTURED INTAKE DISPATCH (Single Record Monotonic Update per Session)
        session_id = sess.get("session_id", "default_sess")
        record_or_update_lead(session_id, sess, user_text)

    sess["chat_history"].append({"role": "user", "content": user_text})
    sess["chat_history"].append({"role": "assistant", "content": reply_text})

    return reply_text, warning_status, is_terminated

# TEXT TURN ENDPOINT (For ChatGPT, Text Testing, and Web Box)
@app.post("/api/text/turn")
async def process_text_turn(
    session_id: str = Form(...),
    message: str = Form(...)
):
    t_start = time.perf_counter()
    if session_id not in sessions:
        sessions[session_id] = {
            "session_id": session_id,
            "persona": "female",
            "caller_name": None,
            "caller_phone": None,
            "client_type": "new_enquiry",
            "service_type": None,
            "chat_history": [],
            "accumulated_phone": "",
            "unproductive_count": 0,
            "is_terminated": False
        }
    
    sess = sessions[session_id]
    sess["session_id"] = session_id
    persona_key = sess.get("persona", "female")

    if sess.get("is_terminated", False):
        return JSONResponse({
            "status": "call_ended",
            "reply": "यह कॉल पहले ही समाप्त हो चुकी है। कृपया नई कॉल शुरू करें।",
            "audio_base64": "",
            "is_terminated": True,
            "state": {
                "caller_name": sess.get("caller_name"),
                "caller_phone": sess.get("caller_phone"),
                "service_type": sess.get("service_type")
            }
        })

    user_text = message.strip()
    if not user_text:
        return JSONResponse({"status": "no_speech", "message": "Empty message."})

    t_llm0 = time.perf_counter()
    reply_text, warning_status, is_terminated = await process_intent_and_update(user_text, sess, persona_key)
    llm_duration = time.perf_counter() - t_llm0

    t_tts0 = time.perf_counter()
    audio_b64 = await synthesize_speech_wav_base64(reply_text, persona_key)
    tts_duration = time.perf_counter() - t_tts0

    total_latency = time.perf_counter() - t_start

    return {
        "status": "success",
        "user_transcript": user_text,
        "reply": reply_text,
        "audio_base64": audio_b64,
        "warning_status": warning_status,
        "is_terminated": is_terminated,
        "state": {
            "caller_name": sess.get("caller_name"),
            "caller_phone": sess.get("caller_phone"),
            "service_type": sess.get("service_type")
        },
        "latency": {
            "stt": 0.0,
            "gemini": round(llm_duration, 2),
            "tts": round(tts_duration, 2),
            "total": round(total_latency, 2)
        }
    }

# VOICE TURN ENDPOINT
@app.post("/api/voice/turn")
async def process_voice_turn(
    session_id: str = Form(...),
    audio_file: UploadFile = File(...)
):
    t_start = time.perf_counter()
    if session_id not in sessions:
        sessions[session_id] = {
            "session_id": session_id,
            "persona": "female",
            "caller_name": None,
            "caller_phone": None,
            "client_type": "new_enquiry",
            "service_type": None,
            "chat_history": [],
            "accumulated_phone": "",
            "unproductive_count": 0,
            "is_terminated": False
        }
    
    sess = sessions[session_id]
    sess["session_id"] = session_id
    persona_key = sess.get("persona", "female")

    if sess.get("is_terminated", False):
        return JSONResponse({
            "status": "call_ended",
            "reply": "यह कॉल पहले ही समाप्त हो चुकी है। कृपया नई कॉल शुरू करें।",
            "audio_base64": "",
            "is_terminated": True,
            "state": {
                "caller_name": sess.get("caller_name"),
                "caller_phone": sess.get("caller_phone"),
                "service_type": sess.get("service_type")
            }
        })

    audio_bytes = await audio_file.read()
    if len(audio_bytes) > 4 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio file exceeds 4MB limit.")
    if len(audio_bytes) < 44:
        return JSONResponse({
            "status": "invalid_audio",
            "message": "Malformed or truncated audio payload received."
        })

    is_browser_stream = audio_bytes[:4] in (b'\x1aE\xdf\xa3', b'OggS')
    if not is_browser_stream:
        try:
            audio_arr, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32")
        except Exception as e:
            return JSONResponse({
                "status": "unsupported_audio_format",
                "message": f"Unable to decode audio container: {type(e).__name__}"
            })

        peak = np.max(np.abs(audio_arr)) if len(audio_arr) > 0 else 0
        if peak < 0.015 or len(audio_arr) < (sr * 0.4):
            return JSONResponse({
                "status": "silence_ignored",
                "message": "Silent recording ignored. Speak when ready."
            })
    
    t_stt0 = time.perf_counter()
    user_transcript = ""
    stt_filename, stt_mime = ('audio.wav', 'audio/wav')
    if audio_bytes[:4] == b'\x1aE\xdf\xa3':
        stt_filename, stt_mime = ('audio.webm', 'audio/webm')
    elif audio_bytes[:4] == b'OggS':
        stt_filename, stt_mime = ('audio.ogg', 'audio/ogg')

    try:
        res = cartesia_client.stt.transcribe(
            file=(stt_filename, audio_bytes, stt_mime),
            model='ink-whisper',
            language='hi'
        )
        user_transcript = (res.text or "").strip()
    except Exception:
        pass

    stt_duration = time.perf_counter() - t_stt0

    cleaned_trans = re.sub(r'^[.,!?;:\s\-—_]+$', '', user_transcript)
    if not cleaned_trans or len(cleaned_trans) < 2:
        return JSONResponse({
            "status": "silence_ignored",
            "message": "No audible words detected."
        })

    if cleaned_trans.lower() in ["you", "thank you", "subtitles by", "सब्सक्राइब करें"]:
        return JSONResponse({
            "status": "silence_ignored",
            "message": "Whisper phantom noise filtered."
        })

    t_llm0 = time.perf_counter()
    reply_text, warning_status, is_terminated = await process_intent_and_update(cleaned_trans, sess, persona_key)
    llm_duration = time.perf_counter() - t_llm0

    t_tts0 = time.perf_counter()
    audio_b64 = await synthesize_speech_wav_base64(reply_text, persona_key)
    tts_duration = time.perf_counter() - t_tts0

    total_latency = time.perf_counter() - t_start

    return {
        "status": "success",
        "user_transcript": cleaned_trans,
        "reply": reply_text,
        "audio_base64": audio_b64,
        "warning_status": warning_status,
        "is_terminated": is_terminated,
        "state": {
            "caller_name": sess.get("caller_name"),
            "caller_phone": sess.get("caller_phone"),
            "service_type": sess.get("service_type")
        },
        "latency": {
            "stt": round(stt_duration, 2),
            "gemini": round(llm_duration, 2),
            "tts": round(tts_duration, 2),
            "total": round(total_latency, 2)
        }
    }

@app.post("/api/session/reset")
async def reset_session(session_id: str = Form(...), persona: str = Form("female")):
    if session_id in sessions:
        del sessions[session_id]
    return await start_session(persona=persona)

# MULTI-TENANT AUTHENTICATED LEAD DASHBOARD & INTAKE ENDPOINTS (Zero IDOR)
@app.get("/api/leads/list")
async def list_authenticated_leads(request: Request, token: Optional[str] = None):
    firm_id, firm_info = get_authenticated_firm(request, token)

    # Strictly filter leads belonging only to the authenticated CA firm
    firm_leads = [ld for ld in leads_registry.values() if ld.get("firm_id") == firm_id]
    firm_leads.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return {
        "status": "success",
        "firm_id": firm_id,
        "firm_name": firm_info["name"],
        "total_leads": len(firm_leads),
        "leads": firm_leads
    }

@app.get("/api/leads/{session_id}")
async def get_lead_detail(session_id: str, request: Request, token: Optional[str] = None):
    firm_id, firm_info = get_authenticated_firm(request, token)

    lead = leads_registry.get(session_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found.")

    # Strict multi-tenant authorization check (Prevents IDOR across CA firms)
    if lead.get("firm_id") != firm_id:
        raise HTTPException(status_code=403, detail="Forbidden: You do not have permission to view another firm's lead.")

    return {
        "status": "success",
        "firm_id": firm_id,
        "lead": lead
    }

# PROVIDER WEBHOOK CALLBACK ENDPOINT (With HMAC Signature Verification, Timestamp Freshness & Replay Defense)
@app.post("/api/notifications/callback")
async def provider_delivery_callback(
    request: Request,
    lead_id: str = Form(...),
    provider_message_id: str = Form(...),
    event_type: str = Form(...), # "accepted", "delivered", or "failed"
    timestamp: Optional[int] = Form(None), # Unix epoch seconds
    event_id: Optional[str] = Form(None) # Unique gateway delivery attempt ID
):
    # 1. Verify Timestamp Freshness (Reject stale/replayed callbacks older than 300s)
    current_epoch = int(time.time())
    if timestamp:
        if abs(current_epoch - timestamp) > 300:
            raise HTTPException(status_code=400, detail="Bad Request: Callback timestamp expired or out of freshness window.")

    # 2. Canonical Payload Signature Verification
    sig_header = request.headers.get("X-Gateway-Signature", "")
    ts_str = str(timestamp) if timestamp else ""
    payload_to_verify = f"{lead_id}|{provider_message_id}|{event_type}|{ts_str}"
    
    # Backward compatibility with un-timestamped legacy signature
    legacy_payload = f"{lead_id}|{provider_message_id}|{event_type}"
    is_valid_ts_sig = verify_provider_webhook_signature(payload_to_verify, sig_header)
    is_valid_legacy_sig = verify_provider_webhook_signature(legacy_payload, sig_header)

    if not (is_valid_ts_sig or is_valid_legacy_sig):
        raise HTTPException(status_code=401, detail="Unauthorized: Invalid provider gateway signature.")

    # 3. Unique Event Ledger Dedup (Zero Duplicate Processing for identical gateway event IDs)
    canonical_event_key = event_id or f"{lead_id}_{provider_message_id}_{event_type}"
    if canonical_event_key in processed_events_registry:
        # Idempotent response: return existing delivery state without re-running transition
        target_lead = None
        with LEDGER_LOCK:
            for sid, l_data in leads_registry.items():
                if l_data.get("lead_id") == lead_id:
                    target_lead = l_data
                    break
        return {
            "status": "success",
            "message": "Idempotent duplicate callback acknowledged without state modification.",
            "lead_id": lead_id,
            "current_delivery_state": target_lead["delivery"] if target_lead else None
        }

    # 4. Verify Presence and Multi-Tenant Ownership of Lead
    target_lead = None
    target_sid = None
    with LEDGER_LOCK:
        for sid, l_data in leads_registry.items():
            if l_data.get("lead_id") == lead_id:
                target_lead = l_data
                target_sid = sid
                break

    if not target_lead:
        raise HTTPException(status_code=404, detail="Lead ID not found.")

    with LEDGER_LOCK:
        if event_type == "accepted":
            target_lead["delivery"] = transition_lead_notification(
                target_lead, "provider_accept", {"provider_message_id": provider_message_id}
            )
        elif event_type == "delivered":
            target_lead["delivery"] = transition_lead_notification(
                target_lead, "provider_confirm_delivery", {"provider_message_id": provider_message_id}
            )
        elif event_type == "failed":
            # If already delivered, monotonicity prevents regression
            if target_lead["delivery"].get("delivery_status") != "notification_delivered":
                target_lead["delivery"]["delivery_status"] = "notification_failed"
                target_lead["delivery"]["reason"] = "provider_delivery_failure"

        persist_leads_to_disk()

        # Commit to event ledger for permanent replay protection
        processed_events_registry[canonical_event_key] = {
            "lead_id": lead_id,
            "provider_message_id": provider_message_id,
            "event_type": event_type,
            "processed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        }
        persist_events_to_disk()

    return {
        "status": "success",
        "lead_id": lead_id,
        "current_delivery_state": target_lead["delivery"]
    }
