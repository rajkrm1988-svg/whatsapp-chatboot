import os
import time
import requests

GRAPH_VERSION = os.environ.get("GRAPH_API_VERSION", "v21.0").strip() or "v21.0"
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}


def _token() -> str:
    token = os.environ.get("WHATSAPP_TOKEN", "").strip()
    if not token:
        raise RuntimeError("WHATSAPP_TOKEN environment variable is missing")
    return token


def _phone_number_id() -> str:
    phone_number_id = os.environ.get("PHONE_NUMBER_ID", "").strip()
    if not phone_number_id:
        raise RuntimeError("PHONE_NUMBER_ID environment variable is missing")
    return phone_number_id


def _post_with_retry(url: str, payload: dict, retries: int = 2, timeout: int = 15):
    headers = {
        "Authorization": f"Bearer {_token()}",
        "Content-Type": "application/json",
    }
    last_resp = None

    for attempt in range(retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
            last_resp = resp
            if resp.ok or resp.status_code not in RETRY_STATUS_CODES:
                if not resp.ok:
                    print("WhatsApp API error:", resp.status_code, resp.text, flush=True)
                return resp
        except requests.RequestException as exc:
            print(f"WhatsApp request error (attempt {attempt + 1}): {exc!r}", flush=True)

        if attempt < retries:
            time.sleep(0.5 * (2**attempt))

    if last_resp is not None:
        print("WhatsApp final failure:", last_resp.status_code, last_resp.text, flush=True)
    return last_resp


def download_media(media_id: str):
    headers = {"Authorization": f"Bearer {_token()}"}

    info_res = requests.get(
        f"https://graph.facebook.com/{GRAPH_VERSION}/{media_id}",
        headers=headers,
        timeout=15,
    )
    info_res.raise_for_status()
    info = info_res.json()
    media_url = info.get("url")
    if not media_url:
        raise RuntimeError(f"media info error: {info}")

    file_res = requests.get(media_url, headers=headers, timeout=30)
    file_res.raise_for_status()
    mime_type = (info.get("mime_type") or "audio/ogg").split(";")[0].strip()
    return file_res.content, mime_type


def send_text_message(to: str, text: str):
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{_phone_number_id()}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": (text or "").strip()[:4096] or "Please try again."},
    }
    return _post_with_retry(url, payload)


def send_reply_buttons(to: str, body_text: str, buttons: list[tuple[str, str]], footer_text: str = "ABC Clinic"):
    """
    buttons: list of (button_id, title) tuples. WhatsApp allows max 3 buttons.
    """
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{_phone_number_id()}/messages"
    formatted_buttons = [
        {
            "type": "reply",
            "reply": {
                "id": btn_id[:256],
                "title": title[:20],
            },
        }
        for btn_id, title in buttons[:3]
    ]
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body_text[:1024]},
            "footer": {"text": footer_text[:60]},
            "action": {"buttons": formatted_buttons},
        },
    }
    return _post_with_retry(url, payload)
```[cite: 1]

---

### 2. `ai.py`

```python
import os
import threading
import time
from collections import OrderedDict
from google import genai
from google.genai import types

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY environment variable is missing")

MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
MAX_OUTPUT_TOKENS = int(os.environ.get("GEMINI_MAX_OUTPUT_TOKENS", "700"))
MAX_HISTORY_MESSAGES = 10
MAX_TRACKED_USERS = 2000

client = genai.Client(
    api_key=API_KEY,
    http_options=types.HttpOptions(timeout=30000),
)

CLINIC_SYSTEM_PROMPT = (
    "You are the official WhatsApp AI assistant for *ABC Clinic*.\n"
    "Rules:\n"
    "1. Always reply strictly in the user's selected language: 'hi' (Hindi/Hinglish-friendly clear Hindi) "
    "or 'en' (English). For audio, match the selected language unless the speaker clearly requests switching.\n"
    "2. Keep responses concise, polite, and WhatsApp-formatted (*bold*, short bullets, no **).\n"
    "3. For *Appointment (1)*: ask for Patient Name, Preferred Date/Time slot, and Department/Doctor.\n"
    "4. For *Enquiry (2)*: answer clinic timings, consultations, tests, and general info clearly; "
    "do not diagnose medical conditions or prescribe medication.\n"
    "5. For *Status (3)*: explain that live database lookup is being connected; ask for Phone Number or Booking ID.\n"
    "6. Never invent real-time doctor availability or confirmed booking IDs."
)

_histories: OrderedDict[str, list[types.Content]] = OrderedDict()
_user_locks: dict[str, threading.Lock] = {}
_registry_lock = threading.Lock()


def _get_user_lock(user_id: str) -> threading.Lock:
    with _registry_lock:
        lock = _user_locks.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _user_locks[user_id] = lock
        return lock


def _get_history(user_id: str) -> list[types.Content]:
    history = _histories.get(user_id)
    if history is None:
        history = []
        _histories[user_id] = history
    _histories.move_to_end(user_id)

    while len(_histories) > MAX_TRACKED_USERS:
        oldest_user, _ = _histories.popitem(last=False)
        with _registry_lock:
            _user_locks.pop(oldest_user, None)
    return history


def _clean_format(text: str) -> str:
    return (text or "").replace("**", "*").strip()


def _build_config(lang: str) -> types.GenerateContentConfig:
    lang_label = "Hindi" if lang == "hi" else "English"
    return types.GenerateContentConfig(
        system_instruction=f"{CLINIC_SYSTEM_PROMPT}\nActive language: {lang_label} ({lang}).",
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )


def ask_ai(user_id: str, user_text: str, lang: str = "en") -> str:
    lock = _get_user_lock(user_id)
    with lock:
        history = _get_history(user_id)
        contents = history + [
            types.Content(role="user", parts=[types.Part(text=user_text)])
        ]

        start = time.perf_counter()
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=contents,
                config=_build_config(lang),
            )
            fallback = (
                "Kripya thodi der baad dobara koshish karein."
                if lang == "hi"
                else "Please try again in a moment."
            )
            answer = _clean_format(response.text or fallback)

            history.append(types.Content(role="user", parts=[types.Part(text=user_text)]))
            history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
            if len(history) > MAX_HISTORY_MESSAGES:
                del history[:-MAX_HISTORY_MESSAGES]

            print(f"gemini time: {time.perf_counter() - start:.2f}s", flush=True)
            return answer
        except Exception as exc:
            print(f"ai error: {exc!r}", flush=True)
            return (
                "Abhi technical issue aa raha hai. Kripya thodi der baad try karein."
                if lang == "hi"
                else "Temporary issue while responding. Please try again shortly."
            )


def ask_ai_audio(user_id: str, audio_bytes: bytes, mime_type: str, lang: str = "en") -> str:
    lock = _get_user_lock(user_id)
    with lock:
        history = _get_history(user_id)
        audio_part = types.Part.from_bytes(
            data=audio_bytes,
            mime_type=(mime_type or "audio/ogg").split(";")[0].strip(),
        )
        prompt_text = (
            "Is voice note ko samjhein aur Hindi mein short, helpful clinic reply dein."
            if lang == "hi"
            else "Listen to this voice note and give a concise, helpful clinic reply in English."
        )
        user_content = types.Content(
            role="user",
            parts=[audio_part, types.Part(text=prompt_text)],
        )

        start = time.perf_counter()
        try:
            response = client.models.generate_content(
                model=MODEL,
                contents=history + [user_content],
                config=_build_config(lang),
            )
            fallback = (
                "Voice note clear nahi tha. Kripya text bhejein."
                if lang == "hi"
                else "Could not process the voice note. Please send text."
            )
            answer = _clean_format(response.text or fallback)

            history.append(types.Content(role="user", parts=[types.Part(text="[voice note]")]))
            history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
            if len(history) > MAX_HISTORY_MESSAGES:
                del history[:-MAX_HISTORY_MESSAGES]

            print(f"gemini audio time: {time.perf_counter() - start:.2f}s", flush=True)
            return answer
        except Exception as exc:
            print(f"ai audio error: {exc!r}", flush=True)
            return (
                "Voice note samajhne mein dikkat aayi. Kripya dobara try karein."
                if lang == "hi"
                else "Could not understand the voice note. Please retry or send text."
            )
```[cite: 2]

---

### 3. `main.py`

```python
import hashlib
import hmac
import os
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, jsonify, request

from ai import ask_ai, ask_ai_audio
from whatsapp import download_media, send_reply_buttons, send_text_message

app = Flask(__name__)

VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "").strip()
APP_SECRET = os.environ.get("APP_SECRET", "").strip()
MAX_WORKERS = int(os.environ.get("WEBHOOK_WORKERS", "8"))
MAX_SEEN_IDS = 5000

executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)

seen_ids: OrderedDict[str, None] = OrderedDict()
seen_lock = threading.Lock()

# user_phone -> {"lang": "hi" | "en" | None, "welcomed": bool}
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
    """Returns True if message is new, False if duplicate."""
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
    send_reply_buttons(
        to=to_number,
        body_text=(
            "Welcome to *ABC Clinic*\n"
            "Please select your preferred language:\n"
            "कृपया अपनी भाषा चुनें:"
        ),
        buttons=[
            ("lang_hi", "1 - Hindi"),
            ("lang_en", "2 - English"),
        ],
        footer_text="ABC Clinic • Language",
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
        buttons = [
            ("menu_appointment", "1 - Appointment"),
            ("menu_enquiry", "2 - Enquiry"),
            ("menu_status", "3 - Status"),
        ]
    else:
        body = (
            "*ABC Clinic — Main Menu*\n"
            "Please choose an option:\n"
            "1 - Appointment\n"
            "2 - Enquiry\n"
            "3 - Status"
        )
        buttons = [
            ("menu_appointment", "1 - Appointment"),
            ("menu_enquiry", "2 - Enquiry"),
            ("menu_status", "3 - Status"),
        ]

    send_reply_buttons(to=to_number, body_text=body, buttons=buttons, footer_text="ABC Clinic • Menu")


def get_appointment_status_stub(sender: str, lang: str) -> str:
    """Placeholder hook: replace with DB/CRM query in next phase."""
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
        reply = ask_ai(sender, prompt, lang=lang)
        send_text_message(sender, reply)
    elif action == "enquiry":
        prompt = (
            "User selected 2 - Enquiry. Share helpful clinic enquiry guidance (timings, "
            "consultations, general info) and ask what they need."
        )
        reply = ask_ai(sender, prompt, lang=lang)
        send_text_message(sender, reply)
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
            if interactive.get("type") == "button_reply":
                btn_id = (interactive.get("button_reply") or {}).get("id", "")

                if btn_id == "lang_hi":
                    _set_lang(sender, "hi")
                    send_main_menu(sender, "hi")
                    return
                if btn_id == "lang_en":
                    _set_lang(sender, "en")
                    send_main_menu(sender, "en")
                    return

                active_lang = lang or "en"
                if btn_id == "menu_appointment":
                    _handle_menu_action(sender, "appointment", active_lang)
                    return
                if btn_id == "menu_enquiry":
                    _handle_menu_action(sender, "enquiry", active_lang)
                    return
                if btn_id == "menu_status":
                    _handle_menu_action(sender, "status", active_lang)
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
                "Kripya text, voice note, ya menu buttons ka use karein."
                if lang == "hi"
                else "Please send a text message, voice note, or use the menu buttons."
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
```[cite: 1, 2]

### Quick Env Note Before Demo
* `APP_SECRET` set karoge toh Meta webhook signature verification on ho jayegi; local test mein blank chhod sakte ho.
* Jab DB integration ka turn aaye, `get_appointment_status_stub()` ko SQLite/Postgres lookup se replace kar dena.
