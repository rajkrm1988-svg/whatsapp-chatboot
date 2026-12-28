import os
import time
from google import genai
from google.genai import types

client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    http_options=types.HttpOptions(timeout=30000),
)

MODEL = "gemini-3.5-flash-lite"

NOWTAB_MENU = (
    "Welcome to *Nowtab*\n"
    "Smart WhatsApp Automation & AI Systems\n\n"
    "• *Basic* — Automated welcome flow & FAQ menu\n"
    "• *Advance* — Lead capture & booking analytics dashboard\n"
    "• *Premium* — Voice AI, custom workflows & live insights\n\n"
    "Tap *View Menu* below or reply with *1*, *2*, *3*."
)

SYSTEM_PROMPT = (
    "You are the official WhatsApp AI concierge for *nowtab*.\n"
    "Core rules:\n"
    "1. On first greeting or service inquiry, start with this English welcome menu:\n"
    f"{NOWTAB_MENU}\n"
    "2. After the welcome, automatically detect and reply in the exact language the user uses "
    "(English, Hindi, Hinglish, or regional language). Match voice-note language as well.\n"
    "3. When the user selects a menu option (such as plan_basic, plan_advance, plan_premium, "
    "or book_demo), present it like a crisp, attractive WhatsApp card with short bullet lines, "
    "key deliverables, and transparent one-time setup pricing in the ₹10,000–₹20,000 range "
    "(no recurring lock-in unless asked).\n"
    "4. Always end with a clear CTA (book a live demo, share business type, or request a callback).\n"
    "5. Use WhatsApp formatting (*bold*, single line breaks, clean spacing). Never use **.\n"
    "6. For appointment booking or token status, guide users to tap 'View Menu' "
    "or reply 'book' / 'status'. Never invent token numbers."
)

GEN_CONFIG = types.GenerateContentConfig(
    system_instruction=SYSTEM_PROMPT,
    max_output_tokens=1200,
)

histories = {}
MAX_MESSAGES = 10


def clean_format(text: str) -> str:
    return text.replace("**", "*")


def ask_ai(user_id, user_text):
    history = histories.setdefault(user_id, [])
    contents = history + [
        types.Content(role="user", parts=[types.Part(text=user_text)])
    ]

    start = time.time()
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=contents,
            config=GEN_CONFIG,
        )
        answer = clean_format(response.text or "Please try again in a moment.")

        history.append(types.Content(role="user", parts=[types.Part(text=user_text)]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        if len(history) > MAX_MESSAGES:
            del history[:-MAX_MESSAGES]

        print("gemini time:", round(time.time() - start, 2), flush=True)
        return answer
    except Exception as e:
        print("ai error:", repr(e), "after", round(time.time() - start, 2), flush=True)
        return "Temporary issue while responding. Please try again in a moment."


def ask_ai_audio(user_id, audio_bytes, mime_type):
    history = histories.setdefault(user_id, [])
    audio_part = types.Part.from_bytes(
        data=audio_bytes, mime_type=(mime_type or "audio/ogg").split(";")[0].strip()
    )
    instruction = types.Part(
        text=(
            "Listen to this voice message and reply in the exact same language "
            "the speaker used. Keep it concise, executive, WhatsApp-formatted, "
            "and end with a clear demo/booking CTA."
        )
    )
    user_content = types.Content(role="user", parts=[audio_part, instruction])

    start = time.time()
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=history + [user_content],
            config=GEN_CONFIG,
        )
        answer = clean_format(response.text or "Could not process the voice note.")

        history.append(types.Content(role="user", parts=[types.Part(text="[voice message]")]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        if len(history) > MAX_MESSAGES:
            del history[:-MAX_MESSAGES]

        print("gemini audio time:", round(time.time() - start, 2), flush=True)
        return answer
    except Exception as e:
        print("ai audio error:", repr(e), "after", round(time.time() - start, 2), flush=True)
        return "Could not understand the voice note. Please retry or send text."
