import os
import time
import threading
import requests
from flask import Flask, request, jsonify
from ai import ask_ai, ask_ai_audio
from whatsapp import download_media, send_text_message
from firebase_db import (
    create_booking,
    get_latest_booking_for_phone,
    get_queue_state,
    get_tokens_ahead,
    today_iso,
)

app = Flask(__name__)

VERIFY_TOKEN = os.environ["VERIFY_TOKEN"]
WHATSAPP_TOKEN = os.environ["WHATSAPP_TOKEN"]
PHONE_NUMBER_ID = os.environ["PHONE_NUMBER_ID"]

seen_ids = set()
seen_lock = threading.Lock()
welcomed_users = set()
welcome_lock = threading.Lock()

# Per-user booking draft state: {sender: {"step": "name" | "time", "name": str}}
booking_sessions = {}
session_lock = threading.Lock()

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
                    "Smart WhatsApp Booking & AI Queue System.\n"
                    "Tap below to book a token, check status, or explore plans."
                )
            },
            "footer": {"text": "nowtab • Select an option"},
            "action": {
                "button": "View Menu",
                "sections": [
                    {
                        "title": "Clinic Queue",
                        "rows": [
                            {
                                "id": "book_token",
                                "title": "Book Appointment",
                                "description": "Get your daily token number instantly",
                            },
                            {
                                "id": "check_status",
                                "title": "Check Token Status",
                                "description": "See your token & live queue",
                            },
                        ],
                    },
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
                ],
            },
        },
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=15)
    print("list menu status:", resp.status_code, resp.text, flush=True)


def format_status_reply(sender: str) -> str:
    booking = get_latest_booking_for_phone(sender)
    queue = get_queue_state()
    today = today_iso()

    lines = ["*Nowtab Live Status*"]
    if queue.get("currentDate") == today and queue.get("currentBookingId"):
        q_state = "Paused" if queue.get("paused") else "Serving"
        lines.append(f"Now Serving: *Token #{queue.get('currentToken', 1)}* ({q_state})")
    else:
        lines.append("Now Serving: *Idle*")

    if booking:
        status = booking.get("status", "Pending")
        lines.append(
            f"\nYour Booking: *Token #{booking.get('token', 1)}* — {booking.get('name', 'Patient')}\n"
            f"Date: {booking.get('date', today)} | Time: {booking.get('time', 'Anytime')}\n"
            f"Status: *{status}*"
        )
        if booking.get("date") == today and status in {"Pending", "Confirmed"}:
            ahead = get_tokens_ahead(booking, queue)
            if status == "Pending":
                lines.append("Note: Reception confirmation pending.")
            else:
                lines.append(f"Tokens Ahead: *{ahead}*")
    else:
        lines.append("\nNo booking found for this number yet. Reply *book* to get a token.")
    return "\n".join(lines)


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

            with session_lock:
                session = booking_sessions.get(sender)

            if session:
                if normalized in {"cancel", "exit"}:
                    with session_lock:
                        booking_sessions.pop(sender, None)
                    send_text_message(sender, "Booking cancelled. Send *menu* anytime.")
                    return

                if session["step"] == "name":
                    with session_lock:
                        booking_sessions[sender] = {"step": "time", "name": raw_text}
                    send_text_message(
                        sender,
                        f"Thanks *{raw_text}*. Preferred time kya hai? (e.g. *10:30 AM* or *Evening*)",
                    )
                    return

                if session["step"] == "time":
                    patient_name = session["name"]
                    with session_lock:
                        booking_sessions.pop(sender, None)

                    booking = create_booking(sender, patient_name, raw_text)
                    reply = (
                        f"Booking Confirmed (Pending Approval)\n"
                        f"*Token No.: #{booking['token']}*\n"
                        f"Name: {booking['name']}\n"
                        f"Date: {booking['date']}\n"
                        f"Time: {booking['time']}\n\n"
                        "Reception se confirm hote hi queue mein aa jayega. Status ke liye *status* bhejein."
                    )
                    send_text_message(sender, reply)
                    return

            if normalized in {"book", "appointment", "token"}:
                with session_lock:
                    booking_sessions[sender] = {"step": "name", "name": ""}
                send_text_message(sender, "Appointment booking ke liye apna *poora naam* bhejein:")
                return

            if normalized in {"status", "my token", "queue"}:
                send_text_message(sender, format_status_reply(sender))
                return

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
                row_id = row.get("id", "")
                if row_id == "book_token":
                    with session_lock:
                        booking_sessions[sender] = {"step": "name", "name": ""}
                    send_text_message(sender, "Appointment booking ke liye apna *poora naam* bhejein:")
                    return
                if row_id == "check_status":
                    send_text_message(sender, format_status_reply(sender))
                    return

                prompt = (
                    f"User selected '{row.get('title')}' ({row_id}). "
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
