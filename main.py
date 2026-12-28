import os
import time
import threading
from datetime import datetime, timedelta
from flask import Flask, request, jsonify
from ai import ask_ai, ask_ai_audio
from whatsapp import download_media, send_text_message, send_interactive_payload
from firebase_db import (
    create_booking,
    get_latest_booking_for_phone,
    cancel_latest_booking_for_phone,
    get_queue_state,
    get_tokens_ahead,
    today_iso,
)

app = Flask(__name__)

VERIFY_TOKEN = os.environ["VERIFY_TOKEN"]

seen_ids = set()
seen_lock = threading.Lock()

# user_lang: {sender: "hi" | "en"}
user_lang = {}
# user_state: {sender: {"step": "lang"|"menu"|"name"|"slot"|"enquiry", "name": str}}
user_state = {}
state_lock = threading.Lock()

GREETING_TRIGGERS = {"hi", "hello", "hey", "namaste", "start", "menu", "0"}

MORNING_SLOT = "9:00 AM - 1:00 PM"
EVENING_SLOT = "5:00 PM - 9:00 PM"


def send_language_menu(to: str):
    interactive = {
        "type": "button",
        "body": {
            "text": (
                "*Welcome to ABC CLINIC* 🏥\n\n"
                "कृपया अपनी भाषा चुनें / Please choose your language:\n"
                "1️⃣ हिंदी\n"
                "2️⃣ English"
            )
        },
        "action": {
            "buttons": [
                {"type": "reply", "reply": {"id": "lang_hi", "title": "1. हिंदी"}},
                {"type": "reply", "reply": {"id": "lang_en", "title": "2. English"}},
            ]
        },
    }
    send_interactive_payload(to, interactive)


def send_main_menu(to: str, lang: str):
    if lang == "hi":
        interactive = {
            "type": "list",
            "header": {"type": "text", "text": "ABC CLINIC — मुख्य मेनू"},
            "body": {"text": "कृपया नीचे से अपनी सेवा चुनें (या 1, 2, 3, 4 लिखें):"},
            "footer": {"text": "ABC CLINIC"},
            "action": {
                "button": "मेनू देखें",
                "sections": [
                    {
                        "title": "सेवाएँ",
                        "rows": [
                            {"id": "opt_appointment", "title": "1. अपॉइंटमेंट", "description": "नया टोकन बुक करें"},
                            {"id": "opt_enquiry", "title": "2. पूछताछ", "description": "समय, डॉक्टर या अन्य जानकारी"},
                            {"id": "opt_status", "title": "3. टोकन स्थिति", "description": "अपना टोकन और लाइव लाइन देखें"},
                            {"id": "opt_cancel", "title": "4. रद्द करें", "description": "अपनी बुकिंग कैंसिल करें"},
                        ],
                    }
                ],
            },
        }
    else:
        interactive = {
            "type": "list",
            "header": {"type": "text", "text": "ABC CLINIC — Main Menu"},
            "body": {"text": "Please choose a service below (or reply 1, 2, 3, 4):"},
            "footer": {"text": "ABC CLINIC"},
            "action": {
                "button": "View Menu",
                "sections": [
                    {
                        "title": "Services",
                        "rows": [
                            {"id": "opt_appointment", "title": "1. Appointment", "description": "Book your token instantly"},
                            {"id": "opt_enquiry", "title": "2. Enquiry", "description": "Timings, fees or clinic info"},
                            {"id": "opt_status", "title": "3. Status", "description": "Check token & live queue"},
                            {"id": "opt_cancel", "title": "4. Cancel", "description": "Cancel your latest booking"},
                        ],
                    }
                ],
            },
        }
    send_interactive_payload(to, interactive)


def send_slot_menu(to: str, lang: str, patient_name: str):
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    tomorrow_dt = now + timedelta(days=1)
    tomorrow_str = tomorrow_dt.strftime("%Y-%m-%d")

    t_label = now.strftime("%d %b")
    tm_label = tomorrow_dt.strftime("%d %b")

    if lang == "hi":
        interactive = {
            "type": "list",
            "header": {"type": "text", "text": "तारीख और समय चुनें"},
            "body": {"text": f"धन्यवाद *{patient_name}*। नीचे से आज या कल का समय चुनें:"},
            "footer": {"text": "टाइप करने की ज़रूरत नहीं"},
            "action": {
                "button": "समय चुनें",
                "sections": [
                    {
                        "title": f"आज ({t_label})"[:24],
                        "rows": [
                            {
                                "id": f"slot|{today_str}|{MORNING_SLOT}",
                                "title": "आज 9AM-1PM",
                                "description": f"{t_label} • सुबह {MORNING_SLOT}",
                            },
                            {
                                "id": f"slot|{today_str}|{EVENING_SLOT}",
                                "title": "आज 5PM-9PM",
                                "description": f"{t_label} • शाम {EVENING_SLOT}",
                            },
                        ],
                    },
                    {
                        "title": f"कल ({tm_label})"[:24],
                        "rows": [
                            {
                                "id": f"slot|{tomorrow_str}|{MORNING_SLOT}",
                                "title": "कल 9AM-1PM",
                                "description": f"{tm_label} • सुबह {MORNING_SLOT}",
                            },
                            {
                                "id": f"slot|{tomorrow_str}|{EVENING_SLOT}",
                                "title": "कल 5PM-9PM",
                                "description": f"{tm_label} • शाम {EVENING_SLOT}",
                            },
                        ],
                    },
                ],
            },
        }
    else:
        interactive = {
            "type": "list",
            "header": {"type": "text", "text": "Choose Date & Time"},
            "body": {"text": f"Thanks *{patient_name}*. Select Today or Tomorrow slot:"},
            "footer": {"text": "Tap to confirm — no typing needed"},
            "action": {
                "button": "Select Slot",
                "sections": [
                    {
                        "title": f"Today ({t_label})"[:24],
                        "rows": [
                            {
                                "id": f"slot|{today_str}|{MORNING_SLOT}",
                                "title": "Today 9AM-1PM",
                                "description": f"{t_label} • {MORNING_SLOT}",
                            },
                            {
                                "id": f"slot|{today_str}|{EVENING_SLOT}",
                                "title": "Today 5PM-9PM",
                                "description": f"{t_label} • {EVENING_SLOT}",
                            },
                        ],
                    },
                    {
                        "title": f"Tmrw ({tm_label})"[:24],
                        "rows": [
                            {
                                "id": f"slot|{tomorrow_str}|{MORNING_SLOT}",
                                "title": "Tmrw 9AM-1PM",
                                "description": f"{tm_label} • {MORNING_SLOT}",
                            },
                            {
                                "id": f"slot|{tomorrow_str}|{EVENING_SLOT}",
                                "title": "Tmrw 5PM-9PM",
                                "description": f"{tm_label} • {EVENING_SLOT}",
                            },
                        ],
                    },
                ],
            },
        }
    send_interactive_payload(to, interactive)


def format_status_reply(sender: str, lang: str) -> str:
    booking = get_latest_booking_for_phone(sender)
    queue = get_queue_state()
    today = today_iso()

    has_live = queue.get("currentDate") == today and bool(queue.get("currentBookingId"))
    if lang == "hi":
        q_state = "रोकी गई है" if queue.get("paused") else "चल रही है"
        lines = ["*ABC CLINIC — लाइव टोकन स्थिति*"]
        lines.append(
            f"अभी चल रहा टोकन: *#{queue.get('currentToken', 1)}* ({q_state})"
            if has_live
            else "अभी चल रहा टोकन: *शुरू नहीं हुआ*"
        )
        if booking:
            st_map = {
                "Pending": "प्रतीक्षा में (Pending)",
                "Confirmed": "पुष्ट (Confirmed)",
                "Completed": "पूर्ण (Completed)",
                "Cancelled": "रद्द (Cancelled)",
            }
            status = booking.get("status", "Pending")
            lines.append(
                f"\nआपका टोकन: *#{booking.get('token', 1)}* — {booking.get('name', 'Patient')}\n"
                f"तारीख: {booking.get('date', today)} | समय: {booking.get('time', MORNING_SLOT)}\n"
                f"स्थिति: *{st_map.get(status, status)}*"
            )
            if status in {"Pending", "Confirmed"}:
                ahead = get_tokens_ahead(booking, queue)
                if status == "Pending":
                    lines.append("नोट: रिसेप्शन से पुष्टि होते ही आपका नंबर लाइन में दिखेगा।")
                else:
                    lines.append(f"आपसे आगे टोकन: *{ahead}*")
        else:
            lines.append("\nइस नंबर से कोई बुकिंग नहीं मिली। नया टोकन लेने के लिए *1* भेजें।")
        lines.append("\nमेनू के लिए *menu* लिखें।")
        return "\n".join(lines)

    q_state = "Paused" if queue.get("paused") else "Serving"
    lines = ["*ABC CLINIC — Live Token Status*"]
    lines.append(
        f"Now Serving: *Token #{queue.get('currentToken', 1)}* ({q_state})"
        if has_live
        else "Now Serving: *Idle*"
    )
    if booking:
        status = booking.get("status", "Pending")
        lines.append(
            f"\nYour Booking: *Token #{booking.get('token', 1)}* — {booking.get('name', 'Patient')}\n"
            f"Date: {booking.get('date', today)} | Time: {booking.get('time', MORNING_SLOT)}\n"
            f"Status: *{status}*"
        )
        if status in {"Pending", "Confirmed"}:
            ahead = get_tokens_ahead(booking, queue)
            if status == "Pending":
                lines.append("Note: Awaiting reception confirmation.")
            else:
                lines.append(f"Tokens Ahead: *{ahead}*")
    else:
        lines.append("\nNo booking found for this number. Reply *1* to book an appointment.")
    lines.append("\nReply *menu* for main menu.")
    return "\n".join(lines)


def handle_option(sender: str, option: str, lang: str):
    if option == "opt_appointment":
        with state_lock:
            user_state[sender] = {"step": "name", "name": ""}
        msg = "कृपया मरीज़ का *पूरा नाम* लिखें:" if lang == "hi" else "Please enter the patient's *full name*:"
        send_text_message(sender, msg)
        return

    if option == "opt_enquiry":
        with state_lock:
            user_state[sender] = {"step": "enquiry", "name": ""}
        msg = "कृपया अपना सवाल लिखें या वॉइस नोट भेजें:" if lang == "hi" else "Please type your enquiry or send a voice note:"
        send_text_message(sender, msg)
        return

    if option == "opt_status":
        send_text_message(sender, format_status_reply(sender, lang))
        return

    if option == "opt_cancel":
        cancelled = cancel_latest_booking_for_phone(sender)
        if not cancelled:
            msg = "रद्द करने के लिए कोई बुकिंग नहीं मिली।" if lang == "hi" else "No booking found to cancel."
        elif cancelled.get("status") == "Completed":
            msg = "आपकी पिछली बुकिंग पूरी हो चुकी है, रद्द नहीं की जा सकती।" if lang == "hi" else "Your last booking is already completed."
        else:
            msg = (
                f"✅ आपका *टोकन #{cancelled.get('token')}* ({cancelled.get('date')}) रद्द कर दिया गया है।"
                if lang == "hi"
                else f"✅ Your *Token #{cancelled.get('token')}* ({cancelled.get('date')}) has been cancelled."
            )
        send_text_message(sender, msg)


@app.route("/", methods=["GET"])
def home():
    return "ABC CLINIC WhatsApp Bot is running!", 200


@app.route("/webhook", methods=["GET"])
def verify_webhook():
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if mode == "subscribe" and token == VERIFY_TOKEN:
        return challenge, 200
    return "Verification failed", 403


def process_message(msg):
    t0 = time.perf_counter()
    try:
        sender = msg["from"]
        msg_type = msg.get("type")

        with state_lock:
            lang = user_lang.get(sender)
            state = user_state.get(sender, {"step": "lang"})

        # Interactive button / list replies
        if msg_type == "interactive":
            interactive = msg.get("interactive", {})
            itype = interactive.get("type")

            if itype == "button_reply":
                btn_id = interactive.get("button_reply", {}).get("id", "")
                if btn_id in {"lang_hi", "lang_en"}:
                    chosen = "hi" if btn_id == "lang_hi" else "en"
                    with state_lock:
                        user_lang[sender] = chosen
                        user_state[sender] = {"step": "menu"}
                    send_main_menu(sender, chosen)
                    return

            if itype == "list_reply":
                row_id = interactive.get("list_reply", {}).get("id", "")
                active_lang = lang or "en"

                if row_id.startswith("slot|"):
                    _, target_date, slot_time = row_id.split("|", 2)
                    patient_name = state.get("name") or "Patient"
                    with state_lock:
                        user_state[sender] = {"step": "menu"}

                    booking = create_booking(sender, patient_name, target_date, slot_time)
                    if active_lang == "hi":
                        reply = (
                            "✅ *अपॉइंटमेंट बुक हो गया है!*\n"
                            f"टोकन नंबर: *#{booking['token']}*\n"
                            f"नाम: {booking['name']}\n"
                            f"तारीख: {booking['date']}\n"
                            f"समय: {booking['time']}\n\n"
                            "स्थिति देखने के लिए *3* या *status* भेजें।"
                        )
                    else:
                        reply = (
                            "✅ *Appointment Booked Successfully!*\n"
                            f"Token No.: *#{booking['token']}*\n"
                            f"Name: {booking['name']}\n"
                            f"Date: {booking['date']}\n"
                            f"Time: {booking['time']}\n\n"
                            "Reply *3* or *status* anytime to check live queue."
                        )
                    send_text_message(sender, reply)
                    return

                if row_id in {"opt_appointment", "opt_enquiry", "opt_status", "opt_cancel"}:
                    handle_option(sender, row_id, active_lang)
                    return

            return

        # Text messages
        if msg_type == "text":
            raw_text = msg["text"]["body"].strip()
            normalized = raw_text.lower()

            if normalized in GREETING_TRIGGERS:
                with state_lock:
                    user_state[sender] = {"step": "lang"}
                send_language_menu(sender)
                return

            # Step: Choose language by typing 1 or 2
            if not lang or state.get("step") == "lang":
                if normalized in {"1", "hindi", "हिंदी"}:
                    with state_lock:
                        user_lang[sender] = "hi"
                        user_state[sender] = {"step": "menu"}
                    send_main_menu(sender, "hi")
                    return
                if normalized in {"2", "english", "eng"}:
                    with state_lock:
                        user_lang[sender] = "en"
                        user_state[sender] = {"step": "menu"}
                    send_main_menu(sender, "en")
                    return
                send_language_menu(sender)
                return

            # Step: Patient Name -> show 2-day AM/PM slot list menu
            if state.get("step") == "name":
                with state_lock:
                    user_state[sender] = {"step": "slot", "name": raw_text}
                send_slot_menu(sender, lang, raw_text)
                return

            # Direct shortcuts from menu or anywhere
            if normalized in {"1", "appointment", "book", "token"}:
                handle_option(sender, "opt_appointment", lang)
                return
            if normalized in {"2", "enquiry", "enquery", "query"}:
                handle_option(sender, "opt_enquiry", lang)
                return
            if normalized in {"3", "status", "my token", "queue"}:
                handle_option(sender, "opt_status", lang)
                return
            if normalized in {"4", "cancel", "cancle"}:
                handle_option(sender, "opt_cancel", lang)
                return

            # AI Enquiry answer in user's selected language
            reply = ask_ai(sender, raw_text, lang=lang)
            send_text_message(sender, reply)
            return

        # Voice notes
        if msg_type == "audio":
            audio_bytes, mime = download_media(msg["audio"]["id"])
            reply = ask_ai_audio(sender, audio_bytes, mime, lang=lang or "hi")
            send_text_message(sender, reply)
            return

        print(f"TIMING total: {time.perf_counter() - t0:.2f}s", flush=True)
    except Exception as e:
        print("error:", repr(e), flush=True)


@app.route("/webhook", methods=["POST"])
def handle_message():
    body = request.get_json(silent=True) or {}
    try:
        value = body["entry"][0]["changes"][0]["value"]
        messages = value.get("messages")
        if messages:
            msg = messages[0]
            msg_id = msg.get("id")
            with seen_lock:
                if msg_id in seen_ids:
                    return jsonify({"status": "ok"}), 200
                seen_ids.add(msg_id)
                if len(seen_ids) > 2000:
                    seen_ids.clear()
                    seen_ids.add(msg_id)
            threading.Thread(target=process_message, args=(msg,), daemon=True).start()
    except Exception as e:
        print("error:", repr(e), flush=True)

    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
