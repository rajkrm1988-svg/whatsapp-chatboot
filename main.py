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
                print(f
