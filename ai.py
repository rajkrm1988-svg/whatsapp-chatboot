import os
import json
import time
from google import genai
from google.genai import types

client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    http_options=types.HttpOptions(timeout=30000),
)

MODEL = "gemini-3.5-flash-lite"

NOWTAB_MENU = (
    "Welcome to *nowtab* Automation Services!\n\n"
    "1. *Basic* (₹7,500) — WhatsApp AI Bot + FAQ & Lead Replies\n"
    "2. *Advance* (₹15,500) — Bot + Live Bookings & Leads Dashboard\n"
    "3. *Premium* (₹23,500) — Bot + Live Dashboard + Branded Android APK\n\n"
    "Reply *1*, *2*, *3* ya plan ka naam likho. Booking ke liye *Naam* aur *Plan* bhejo."
)

SYSTEM_PROMPT = (
    "Tum nowtab ke sales & booking assistant ho. Client ko Basic (₹7,500), "
    "Advance (₹15,500), aur Premium (₹23,500) automation services ke features aur price batao.\n"
    "Jab client kisi plan ki booking confirm kare (naam + plan/slot mile), toh normal WhatsApp reply ke baad "
    "ek nayi line mein SIRF yeh JSON tag do:\n"
    'BOOKING_JSON: {"booked": true, "plan": "Advance", "client_name": "Rahul", "phone": ""}\n'
    "Agar booking confirm nahi hui hai toh JSON tag mat do. Hinglish/Hindi mein short aur clear likho."
)

GEN_CONFIG = types.GenerateContentConfig(
    system_instruction=SYSTEM_PROMPT,
    max_output_tokens=2000,
)

histories = {}
MAX_MESSAGES = 10


def clean_format(text):
    return text.replace("**", "*")


def parse_booking(text):
    marker = "BOOKING_JSON:"
    if marker not in text:
        return clean_format(text), None
    reply_part, raw_json = text.split(marker, 1)
    try:
        data = json.loads(raw_json.strip().splitlines()[0])
        if data.get("booked"):
            return clean_format(reply_part.strip()), data
    except Exception:
        pass
    return clean_format(reply_part.strip()), None


def ask_ai(user_id, user_text):
    history = histories.setdefault(user_id, [])
    contents = history + [types.Content(role="user", parts=[types.Part(text=user_text)])]

    start = time.time()
    try:
        response = client.models.generate_content(
            model=MODEL, contents=contents, config=GEN_CONFIG
        )
        raw = response.text or NOWTAB_MENU
        answer, booking = parse_booking(raw)

        history.append(types.Content(role="user", parts=[types.Part(text=user_text)]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        if len(history) > MAX_MESSAGES:
            del history[:-MAX_MESSAGES]

        print("gemini time:", round(time.time() - start, 2), flush=True)
        return answer, booking
    except Exception as e:
        print("ai error:", repr(e), "after", round(time.time() - start, 2), flush=True)
        return "Abhi reply nahi de pa raha, thodi der baad try karo.", None


def ask_ai_audio(user_id, audio_bytes, mime_type):
    history = histories.setdefault(user_id, [])
    audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type.split(";")[0].strip())
    instruction = types.Part(text="User ne voice message bheja hai. nowtab plans ke hisaab se jawab do.")

    start = time.time()
    try:
        response = client.models.generate_content(
            model=MODEL, contents=history + [types.Content(role="user", parts=[audio_part, instruction])], config=GEN_CONFIG
        )
        raw = response.text or NOWTAB_MENU
        answer, booking = parse_booking(raw)

        history.append(types.Content(role="user", parts=[types.Part(text="[voice message]")]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        if len(history) > MAX_MESSAGES:
            del history[:-MAX_MESSAGES]

        print("gemini audio time:", round(time.time() - start, 2), flush=True)
        return answer, booking
    except Exception as e:
        print("ai audio error:", repr(e), "after", round(time.time() - start, 2), flush=True)
        return "Voice samajh nahi aayi, please text mein bhejo.", None
