import os
import json
import time
import threading
import requests
from flask import Flask, request, jsonify, Response
from ai import ask_ai, ask_ai_audio, NOWTAB_MENU
from whatsapp import download_media

app = Flask(__name__)

VERIFY_TOKEN = os.environ["VERIFY_TOKEN"]
ACCESS_TOKEN = os.environ["WHATSAPP_TOKEN"]
PHONE_NUMBER_ID = os.environ["PHONE_NUMBER_ID"]

seen_ids = set()
seen_lock = threading.Lock()
state_lock = threading.Lock()

DATA_FILE = "nowtab_data.json"


def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"users": [], "total_chats": 0, "leads": 0, "bookings": []}


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


@app.route("/", methods=["GET"])
def home():
    return "nowtab Bot is running!", 200


@app.route("/api/stats", methods=["GET"])
def api_stats():
    with state_lock:
        data = load_data()
    return jsonify({
        "total_chats": data["total_chats"],
        "leads": data["leads"],
        "bookings_count": len(data["bookings"]),
        "bookings": list(reversed(data["bookings"]))[:20],
    })


@app.route("/dashboard", methods=["GET"])
def dashboard():
    html = """<!doctype html>
<html><head><meta charset="utf-8"><title>nowtab Live Dashboard</title>
<style>
body{font-family:sans-serif;background:#0f172a;color:#f8fafc;padding:24px}
.grid{display:flex;gap:16px;margin-bottom:20px}
.card{background:#1e293b;padding:18px 24px;border-radius:10px;min-width:150px}
.num{font-size:32px;font-weight:700;color:#38bdf8}
table{width:100%;border-collapse:collapse;background:#1e293b}
th,td{padding:10px;border-bottom:1px solid #334155;text-align:left}
</style></head><body>
<h2>nowtab Live Bookings & Leads</h2>
<div class="grid">
  <div class="card"><div>Chats</div><div class="num" id="chats">0</div></div>
  <div class="card"><div>Leads</div><div class="num" id="leads">0</div></div>
  <div class="card"><div>Bookings</div><div class="num" id="bookings">0</div></div>
</div>
<table><thead><tr><th>Name</th><th>Plan</th><th>Phone</th></tr></thead><tbody id="rows"></tbody></table>
<script>
async function refresh(){
  const r = await fetch('/api/stats'); const d = await r.json();
  chats.textContent = d.total_chats; leads.textContent = d.leads; bookings.textContent = d.bookings_count;
  rows.innerHTML = d.bookings.map(b => `<tr><td>${b.client_name||'-'}</td><td>${b.plan||'-'}</td><td>${b.phone||'-'}</td></tr>`).join('');
}
refresh(); setInterval(refresh, 2500);
</script></body></html>"""
    return Response(html, mimetype="text/html")


@app.route("/webhook", methods=["GET"])
def verify_webhook():
    if request.args.get("hub.mode") == "subscribe" and request.args.get("hub.verify_token") == VERIFY_TOKEN:
        return request.args.get("hub.challenge"), 200
    return "Verification failed", 403


def process_message(msg):
    t0 = time.perf_counter()
    try:
        sender = msg["from"]
        msg_type = msg.get("type")

        with state_lock:
            data = load_data()
            is_new = sender not in data["users"]
            if is_new:
                data["users"].append(sender)
                data["leads"] += 1
            data["total_chats"] += 1
            save_data(data)

        if is_new and msg_type == "text" and msg["text"]["body"].strip().lower() in {"hi", "hello", "hey", "menu", "start"}:
            send_message(sender, NOWTAB_MENU)
            return

        booking = None
        if msg_type == "text":
            reply, booking = ask_ai(sender, msg["text"]["body"])
        elif msg_type == "audio":
            audio_bytes, mime = download_media(msg["audio"]["id"])
            reply, booking = ask_ai_audio(sender, audio_bytes, mime)
        else:
            reply = NOWTAB_MENU

        if booking:
            booking["phone"] = booking.get("phone") or sender
            with state_lock:
                data = load_data()
                data["bookings"].append(booking)
                save_data(data)

        send_message(sender, reply)
        print(f"TIMING total: {time.perf_counter()-t0:.2f}s", flush=True)
    except Exception as e:
        print("error:", repr(e), flush=True)


@app.route("/webhook", methods=["POST"])
def handle_message():
    body = request.get_json(silent=True) or {}
    try:
        messages = body["entry"][0]["changes"][0]["value"].get("messages")
        if messages:
            msg = messages[0]
            msg_id = msg.get("id")
            with seen_lock:
                if msg_id in seen_ids:
                    return jsonify({"status": "ok"}), 200
                seen_ids.add(msg_id)
                if len(seen_ids) > 1000:
                    seen_ids.clear()
                    seen_ids.add(msg_id)
            threading.Thread(target=process_message, args=(msg,), daemon=True).start()
    except Exception as e:
        print("error:", repr(e), flush=True)
    return jsonify({"status": "ok"}), 200


def send_message(to, text):
    url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
    headers = {"Authorization": f"Bearer {ACCESS_TOKEN}"}
    r = requests.post(url, headers=headers, json={
        "messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}
    }, timeout=15)
    print("send:", r.status_code, r.text, flush=True)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=3000)
