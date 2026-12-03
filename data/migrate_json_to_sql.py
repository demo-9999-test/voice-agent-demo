import os
import json
import sys

# Ensure data directory in path
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

from database import get_db_connection, DB_LOCK

json_file = os.path.join(current_dir, "intake_leads.json")

def migrate():
    if not os.path.exists(json_file):
        print("No intake_leads.json file found to migrate.")
        return

    with open(json_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    print(f"Loaded {len(data)} session leads from JSON file.")

    with DB_LOCK:
        conn = get_db_connection()
        cursor = conn.cursor()
        migrated = 0
        skipped = 0

        for sid, lead in data.items():
            lead_id = lead.get("lead_id", f"lead_{sid.replace('sess_', '')}")
            firm_id = lead.get("firm_id", "firm_sharma_assoc")
            name = lead.get("caller_name")
            phone = lead.get("caller_phone")
            c_type = lead.get("client_type", "new_enquiry")
            s_type = lead.get("service_type")
            summary = lead.get("requirement_summary", "")
            d_info = lead.get("delivery", {})
            status = d_info.get("delivery_status", "notification_pending")
            receipt = d_info.get("cryptographic_receipt")
            dest = d_info.get("destination", "partner@sharma-ca.in")
            msg_id = d_info.get("provider_message_id")
            created_at = lead.get("created_at", lead.get("timestamp", "2026-11-10T00:00:00Z"))
            updated_at = lead.get("updated_at", created_at)

            try:
                cursor.execute("""
                INSERT OR REPLACE INTO leads (
                    lead_id, session_id, firm_id, caller_name, caller_phone, client_type,
                    service_type, requirement_summary, delivery_status, cryptographic_receipt,
                    destination, provider_message_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    lead_id, sid, firm_id, name, phone, c_type,
                    s_type, summary, status, receipt, dest, msg_id, created_at, updated_at
                ))
                migrated += 1
            except Exception as e:
                print(f"Error migrating {sid}: {e}")
                skipped += 1

        conn.commit()
        conn.close()

    print(f"Migration Complete: {migrated} leads successfully written to SQLite/Postgres DB schema ({skipped} errors).")

if __name__ == "__main__":
    migrate()
