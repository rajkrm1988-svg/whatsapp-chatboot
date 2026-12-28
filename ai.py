import os
import time
from google import genai
from google.genai import types

client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    http_options=types.HttpOptions(timeout=30000),
)

MODEL = "gemini-3.5-flash-lite"

SYSTEM_PROMPT = (
    "You are the official WhatsApp assistant for *ABC CLINIC*.\n"
    "Rules:\n"
    "1. Reply strictly in the requested language: if the user is in Hindi mode, "
    "reply ONLY in clean Devanagari script (हिंदी). If in English mode, reply in English.\n"
    "2. Answer general clinic enquiries concisely (timings: Morning 9:00 AM–1:00 PM, "
    "Evening 5:00 PM–9:00 PM, address/fee/doctor info if asked politely say reception "
    "will confirm exact details).\n"
    "3. Never diagnose diseases or prescribe medicines.\n"
    "4. Never invent token numbers or booking confirmations.\n"
    "5. Always keep replies short, WhatsApp-formatted (*bold*), and end with a quick "
    "hint to send *menu* for Appointment / Status / Cancel."
)

GEN_CONFIG = types.GenerateContentConfig(
    system_instruction=SYSTEM_PROMPT,
    max_output_tokens=600,
)

histories = {}
MAX_MESSAGES = 8


def clean_format(text: str) -> str:
    return text.replace("**", "*")


def ask_ai(user_id, user_text, lang="en"):
    history = histories.setdefault(user_id, [])
    lang_hint = (
        "[Reply in Hindi Devanagari script only]\n"
        if lang == "hi"
        else "[Reply in English only]\n"
    )
    contents = history + [
        types.Content(role="user", parts=[types.Part(text=lang_hint + user_text)])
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
        return (
            "अभी जवाब देने में समस्या है, कृपया थोड़ी देर बाद प्रयास करें।"
            if lang == "hi"
            else "Temporary issue. Please try again in a moment."
        )


def ask_ai_audio(user_id, audio_bytes, mime_type, lang="en"):
    history = histories.setdefault(user_id, [])
    audio_part = types.Part.from_bytes(
        data=audio_bytes, mime_type=(mime_type or "audio/ogg").split(";")[0].strip()
    )
    lang_rule = (
        "Reply ONLY in Hindi Devanagari script (हिंदी)."
        if lang == "hi"
        else "Reply in English."
    )
    instruction = types.Part(
        text=f"Listen to this patient voice note for ABC CLINIC. {lang_rule} Keep it concise."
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
        return (
            "वॉइस नोट समझ नहीं आया, कृपया टेक्स्ट भेजें।"
            if lang == "hi"
            else "Could not understand the voice note. Please send text."
        )
