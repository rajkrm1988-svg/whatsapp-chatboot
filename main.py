import hashlib
import hmac
import os
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, jsonify, request

from ai import ask_ai, ask_ai_audio
from whatsapp import download_media, send_list_menu, send_text_message

app = Flask(__name__)

VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "").strip()
APP_SECRET = os.environ.get("APP_SECRET", "").strip()
MAX_WORKERS = int(os.environ.get("WEBHOOK_WORKERS", "8"))
MAX_SEEN_IDS = 5000

executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)

seen_ids: OrderedDict[str, None] = OrderedDict()
seen_lock = threading.Lock()

user_state: dict[str, dict] = {}
state_lock = threading.Lock()

GREETING_TRIGGERS = {"hi", "hello", "hey", "namaste", "start", "menu", "language", "lang"}


def _verify_signature(raw_body: bytes, signature_header: str) -> bool:
    if not APP_SECRET:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(
        APP_SECRET.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    provided = signature_header.split("=", 1)[1].strip()
    return hmac.compare_digest(expected, provided)


def _mark_seen(msg_id: str | None) -> bool:
    if not msg_id:
        return True
    with seen_lock:
        if msg_id in seen_ids:
            return False
        seen_ids[msg_id] = None
        seen_ids.move_to_end(msg_id)
        while len(seen_ids) > MAX_SEEN_IDS:
            seen_ids.popitem(last=False)
        return True


def _get_state(sender: str) -> dict:
    with state_lock:
        st = user_state.get(sender)
        if st is None:
            st = {"lang": None, "welcomed": False}
            user_state[sender] = st
        return st


def _set_lang(sender: str, lang: str):
    with state_lock:
        st = user_state.setdefault(sender, {"lang": None, "welcomed": False})
        st["lang"] = lang
        st["welcomed"] = True


def send_language_welcome(to_number: str):
    sections = [
        {
            "title": "Select Language / भाषा चुनें",
            "rows": [
                {
                    "id": "lang_hi",
                    "title": "1 - Hindi",
                    "description": "हिंदी / Hinglish mein baat karein",
                },
                {
                    "id": "lang_en",
                    "title": "2 - English",
                    "description": "Continue in English",
                },
            ],
        }
    ]
    send_list_menu(
        to=to_number,
        header_text="Welcome to ABC Clinic",
        body_text=(
            "Welcome to *ABC Clinic*.\n"
            "Please choose your preferred language from the menu below.\n"
            "कृपया नीचे दिए गए मेनू से अपनी भाषा चुनें।"
        ),
        button_text="Choose Language",
        sections=sections,
        footer_text="ABC Clinic • Language Selection",
    )


def send_main_menu(to_number: str, lang: str):
    if lang == "hi":
        body = (
            "*ABC Clinic — Main Menu*\n"
            "Kripya option chunein:\n"
            "1 - Appointment\n"
            "2 - Enquiry\n"
            "3 - Status"
        )
        rows = [
            {
                "id": "menu_appointment",
                "title": "1 - Appointment",
                "description": "Doctor slot book karein",
            },
            {
                "id": "menu_enquiry",
                "title": "2 - Enquiry",
                "description": "Timings, fees aur services",
            },
            {
                "id": "menu_status",
                "title": "3 - Status",
                "description": "Appointment status check (DB soon)",
            },
        ]
        button_text = "Open Menu"
    else:
        body = (
            "*ABC Clinic — Main Menu*\n"
            "Please select an option:\n"
            "1 - Appointment\n"
            "2 - Enquiry\n"
            "3 - Status"
        )
        rows = [
            {
                "id": "menu_appointment",
                "title": "1 - Appointment",
                "description": "Book a doctor consultation",
            },
            {
                "id": "menu_enquiry",
                "title": "2 - Enquiry",
                "description": "Timings, doctors & services",
            },
            {
                "id": "menu_status",
                "title": "3 - Status",
                "description": "Booking status (DB soon)",
            },
        ]
        button_text = "View Menu"

    send_list_menu(
        to=to_number,
        header_text="ABC Clinic Services",
        body_text=body,
        button_text=button_text,
        sections=[{"title": "Main Menu", "rows": rows}],
        footer_text="ABC Clinic • Select 1, 2, or 3",
    )


def get_appointment_status_stub(sender: str, lang: str) -> str:
    if lang == "hi":
        return (
            "*3 - Appointment Status*\n"
            "Live database integration abhi pending hai.\n"
            "Kripya apna *Booking ID* ya *Registered Mobile Number* bhejein, "
            "humari team check karke update degi."
        )
    return (
        "*3 - Appointment Status*\n"
        "Live database integration is scheduled for the next phase.\n"
        "Please share your *Booking ID* or *Registered Phone Number* so our desk can assist."
    )


def _handle_menu_action(sender: str, action: str, lang: str):
    if action == "appointment":
        prompt = (
            "User selected 1 - Appointment. Ask clearly for Patient Name, preferred date/time, "
            "and department/doctor to book an appointment."
        )
        send_text_message(sender, ask_ai(sender, prompt, lang=lang))
    elif action == "enquiry":
        prompt = (
            "User selected 2 - Enquiry. Share helpful clinic enquiry guidance (timings, "
            "consultations, general info) and ask what they need."
        )
        send_text_message(sender, ask_ai(sender, prompt, lang=lang))
    elif action == "status":
        send_text_message(sender, get_appointment_status_stub(sender, lang))


def process_message(msg: dict):
    t0 = time.perf_counter()
    try:
        sender = msg.get("from")
        if not sender:
            return

        msg_type = msg.get("type")
        state = _get_state(sender)
        lang = state.get("lang")

        if msg_type == "interactive":
            interactive = msg.get("interactive", {})
            itype = interactive.get("type")

            if itype == "list_reply":
                row_id = (interactive.get("list_reply") or {}).get("id", "")
                if row_id == "lang_hi":
                    _set_lang(sender, "hi")
                    send_main_menu(sender, "hi")
                    return
                if row_id == "lang_en":
                    _set_lang(sender, "en")
                    send_main_menu(sender, "en")
                    return

                active_lang = lang or "en"
                if row_id == "menu_appointment":
                    _handle_menu_action(sender, "appointment", active_lang)
                    return
                if row_id == "menu_enquiry":
                    _handle_menu_action(sender, "enquiry", active_lang)
                    return
                if row_id == "menu_status":
                    _handle_menu_action(sender, "status", active_lang)
                    return

            elif itype == "button_reply":
                btn_id = (interactive.get("button_reply") or {}).get("id", "")
                if btn_id == "lang_hi":
                    _set_lang(sender, "hi")
                    send_main_menu(sender, "hi")
                    return
                if btn_id == "lang_en":
                    _set_lang(sender, "en")
                    send_main_menu(sender, "en")
                    return

        if msg_type == "text":
            raw_text = ((msg.get("text") or {}).get("body") or "").strip()
            normalized = raw_text.lower()

            if not state.get("welcomed") or normalized in GREETING_TRIGGERS:
                with state_lock:
                    user_state[sender]["welcomed"] = True
                send_language_welcome(sender)
                return

            if not lang:
                if normalized in {"1", "hindi", "hi"}:
                    _set_lang(sender, "hi")
                    send_main_menu(sender, "hi")
                    return
                if normalized in {"2", "english", "en"}:
                    _set_lang(sender, "en")
                    send_main_menu(sender, "en")
                    return
                send_language_welcome(sender)
                return

            if normalized in {"1", "appointment"}:
                _handle_menu_action(sender, "appointment", lang)
                return
            if normalized in {"2", "enquiry", "inquiry"}:
                _handle_menu_action(sender, "enquiry", lang)
                return
            if normalized in {"3", "status"}:
                _handle_menu_action(sender, "status", lang)
                return

            reply = ask_ai(sender, raw_text, lang=lang)
            send_text_message(sender, reply)

        elif msg_type == "audio":
            if not lang:
                send_language_welcome(sender)
                return
            audio_id = (msg.get("audio") or {}).get("id")
            if not audio_id:
                send_text_message(sender, "Could not read audio attachment.")
                return
            audio_bytes, mime = download_media(audio_id)
            reply = ask_ai_audio(sender, audio_bytes, mime, lang=lang)
            send_text_message(sender, reply)

        else:
            msg_text = (
                "Kripya text, voice note, ya menu ka use karein."
                if lang == "hi"
                else "Please send a text message, voice note, or select from the menu."
            )
            send_text_message(sender, msg_text)

        print(f"TIMING total ({sender}): {time.perf_counter() - t0:.2f}s", flush=True)
    except Exception as exc:
        print(f"process_message error: {exc!r}", flush=True)


@app.route("/", methods=["GET"])
def home():
    return "ABC Clinic WhatsApp Bot is running.", 200


@app.route("/webhook", methods=["GET"])
def verify_webhook():
    mode = request.args.get("hub.mode")
    token = request.args.get("hub.verify_token")
    challenge = request.args.get("hub.challenge")

    if mode == "subscribe" and VERIFY_TOKEN and token == VERIFY_TOKEN:
        return challenge, 200
    return "Verification failed", 403


@app.route("/webhook", methods=["POST"])
def handle_message():
    raw_body = request.get_data()
    sig = request.headers.get("X-Hub-Signature-256", "")
    if not _verify_signature(raw_body, sig):
        return jsonify({"status": "invalid signature"}), 403

    body = request.get_json(silent=True) or {}
    try:
        for entry in body.get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                messages = value.get("messages") or []
                for msg in messages:
                    if not _mark_seen(msg.get("id")):
                        continue
                    executor.submit(process_message, msg)
    except Exception as exc:
        print(f"webhook parse error: {exc!r}", flush=True)

    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="0.0.0.0", port=port)
