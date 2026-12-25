import os
import time
from google import genai
from google.genai import types

client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    http_options=types.HttpOptions(timeout=30000),
)

MODEL = "gemini-3.5-flash-lite"

NOWTAB_WELCOME_EN = (
    "Welcome to *nowtab*\n"
    "Smart WhatsApp Automation & AI Systems\n\n"
    "Choose a plan to explore:\n"
    "• *Basic* — Instant welcome flow & FAQ automation\n"
    "• *Advance* — Lead capture & booking analytics dashboard\n"
    "• *Premium* — Voice AI, custom workflows & live insights\n\n"
    "Reply with *1*, *2*, *3*, or tap a button below."
)

SYSTEM_PROMPT = (
    "You are the official WhatsApp AI concierge for *nowtab*.\n"
    "Rules:\n"
    "1. For a first greeting or general service inquiry, open with this exact English welcome:\n"
    f"{NOWTAB_WELCOME_EN}\n"
    "2. After the welcome, automatically detect and reply in the exact language the user uses "
    "(English, Hindi, Hinglish, etc.).\n"
    "3. Keep replies sharp, executive, and WhatsApp-formatted using *bold* and short bullet lines. "
    "Never use ** markdown.\n"
    "4. Highlight one-time setup pricing transparently in the ₹10,000–₹20,000 range when asked "
    "about pricing, and end with a clear next step (demo or booking)."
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
    if not history and user_text.strip().lower() in {"hi", "hello", "hey", "namaste", "start", "menu"}:
        answer = NOWTAB_WELCOME_EN
        history.append(types.Content(role="user", parts=[types.Part(text=user_text)]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        return answer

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
            "the speaker used. Keep it concise, executive, and WhatsApp-friendly."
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
