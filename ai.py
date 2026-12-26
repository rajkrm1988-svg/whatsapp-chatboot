import os
import threading
import time
from collections import OrderedDict
from google import genai
from google.genai import types

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY environment variable is missing")

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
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
    "3. For *Appointment (1)*: ask for Patient Name, preferred date/time slot, and department/doctor.\n"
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
