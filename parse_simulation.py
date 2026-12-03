import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

# Read the file and parse without audio payload clutter
with open(r"C:\Users\Lotus Group\.gemini\antigravity\brain\5acb813e-2dbd-46b4-80c3-8229fc0c34c3\.system_generated\steps\2896\output.txt", "r", encoding="utf-8", errors="ignore") as f:
    text = f.read()

# Let's inspect where Turn 1, Turn 2, Turn 3, Turn 4 responses are
markers = ["TEST 1 FULL JSON RESPONSE:", "TEST 2 FULL JSON RESPONSE:", "TEST 3 FULL JSON RESPONSE:", "TEST 4 FULL JSON RESPONSE:"]

for i, m in enumerate(markers):
    if m in text:
        sub = text.split(m)[1]
        if i < len(markers) - 1:
            sub = sub.split(markers[i+1])[0]
        # parse json
        try:
            # find first { and last }
            start = sub.find("{")
            end = sub.rfind("}") + 1
            data = json.loads(sub[start:end])
            data.pop("audio_base64", None)
            print(f"=== {m} ===")
            print(json.dumps(data, ensure_ascii=False, indent=2))
        except Exception as e:
            print(f"Error parsing {m}: {e}")
