import os
import time
import threading
import requests
from flask import Flask, request, jsonify
from ai import ask_ai, ask_ai_audio
from whatsapp import download_media, send_text_message

app = Flask(__name__)

VERIFY_TOKEN = os.environ["VERIFY_TOKEN"]
WHATSAPP_TOKEN = os.environ["WHATSAPP_TOKEN"]
PHONE_NUMBER_ID = os.environ["PHONE_NUMBER_ID"]

seen_ids = set()
seen_lock = threading.Lock()
welcomed_users = set()
welcome_lock = threading.Lock()

GREETING_TRIGGERS = {"hi", "hello", "hey", "namaste", "start", "menu"}


def send_nowtab_list_menu(to_number: str):
    url = f"https://graph.facebook.com/v21.0/{PHONE_NUMBER_ID}/messages"
    headers = {
        "Authorization": f"Bearer {WHATSAPP_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to_number,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": "Welcome to nowtab"},
            "body": {
                "text": (
                    "Smart WhatsApp Automation & AI Systems.\n"
                    "Tap below to explore our plans or book a demo."
                )
            },
            "footer": {"text": "nowtab • Select an option"},
            "action": {
                "button": "View Menu",
                "sections": [
                    {
                        "title": "Automation Plans",
                        "rows": [
                            {
                                "id": "plan_basic",
                                "title": "Basic Plan",
                                "description": "Instant welcome flow & FAQ replies",
                            },
                            {
                                "id": "plan_advance",
                                "title": "Advance Plan",
                                "description": "Lead capture & booking analytics",
                            },
                            {
                                "id": "plan_premium",
                                "title": "Premium Plan",
                                "description": "Voice AI, workflows & live insights",
                            },
                        ],
                    },
                    {
                        "title": "Next Step",
                        "rows": [
                            {
                                "id": "book_demo",
                                "title": "Book Live Demo",
                                "description": "See nowtab in action for your business",
                            },
                        ],
                    },
                ],
            },
        },
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=15)
    print("list menu status:", resp.status_code, resp.text, flush=True)


@app.route("/", methods=["GET"])
def home():
    return "nowtab WhatsApp Bot is running successfully!", 200


@app.route("/webhook", methods=["GET"])
def verify_webhook():
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if mode == "subscribe" and token == VERIFY_TOKEN:
        print("WEBHOOK_VERIFIED", flush=True)
        return challenge, 200
    return "Verification failed", 403


def process_message(msg):
    t0 = time.perf_counter()
    try:
        sender = msg["from"]
        msg_type = msg.get("type")

        if msg_type == "text":
            raw_text = msg["text"]["body"].strip()
            normalized = raw_text.lower()

            with welcome_lock:
                is_first_time = sender not in welcomed_users

            if is_first_time or normalized in GREETING_TRIGGERS:
                with welcome_lock:
                    welcomed_users.add(sender)
                t1 = time.perf_counter()
                send_nowtab_list_menu(sender)
                print(f"TIMING send_list_menu: {time.perf_counter() - t1:.2f}s", flush=True)
                print(f"TIMING total: {time.perf_counter() - t0:.2f}s", flush=True)
                return

            t1 = time.perf_counter()
            reply = ask_ai(sender, raw_text)
            print(f"TIMING ask_ai: {time.perf_counter() - t1:.2f}s", flush=True)

        elif msg_type == "interactive":
            interactive = msg.get("interactive", {})
            itype = interactive.get("type")

            if itype == "list_reply":
                row = interactive.get("list_reply", {})
                prompt = (
                    f"User selected '{row.get('title')}' ({row.get('id')}). "
                    "Explain this clearly with one-time setup range (₹10,000–₹20,000 if asked/relevant) "
                    "and give a clear next step to book a demo."
                )
            elif itype == "button_reply":
                btn = interactive.get("button_reply", {})
                prompt = (
                    f"User tapped '{btn.get('title')}' ({btn.get('id')}). "
                    "Explain this clearly and give a clear next step to book a demo."
                )
            else:
                prompt = "User interacted with menu. Show brief options."

            t1 = time.perf_counter()
            reply = ask_ai(sender, prompt)
            print(f"TIMING ask_ai_interactive: {time.perf_counter() - t1:.2f}s", flush=True)

        elif msg_type == "audio":
            t1 = time.perf_counter()
            audio_bytes, mime = download_media(msg["audio"]["id"])
            print(f"TIMING download_media: {time.perf_counter() - t1:.2f}s", flush=True)
            t2 = time.perf_counter()
            reply = ask_ai_audio(sender, audio_bytes, mime)
            print(f"TIMING ask_ai_audio: {time.perf_counter() - t2:.2f}s", flush=True)

        else:
            reply = "Please send a text message, voice note, or select an option from the menu."

        t3 = time.perf_counter()
        send_text_message(sender, reply)
        print(f"TIMING send_text_message: {time.perf_counter() - t3:.2f}s", flush=True)
        print(f"TIMING total: {time.perf_counter() - t0:.2f}s", flush=True)
    except Exception as e:
        print("error:", repr(e), flush=True)


@app.route("/webhook", methods=["POST"])
def handle_message():
    body = request.get_json(silent=True) or {}
    print("Incoming:", body, flush=True)

    try:
        value = body["entry"][0]["changes"][0]["value"]
        messages = value.get("messages")

        if messages:
            msg = messages[0]
            msg_id = msg.get("id")

            with seen_lock:
                if msg_id in seen_ids:
                    print("duplicate, skip", flush=True)
                    return jsonify({"status": "ok"}), 200
                seen_ids.add(msg_id)
                if len(seen_ids) > 1000:
                    seen_ids.clear()
                    seen_ids.add(msg_id)

            threading.Thread(target=process_message, args=(msg,), daemon=True).start()
    except Exception as e:
        print("error:", repr(e), flush=True)

    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
