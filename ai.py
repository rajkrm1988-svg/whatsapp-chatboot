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
    "Tum nowtab ke official WhatsApp AI assistant ho. "
    "Jab koi client pehli baar message kare ya services puche, toh warm welcome ke saath yeh menu dikhao:\n"
    "1. *Basic* — Automated welcome reply + FAQ menu\n"
    "2. *Advance* — Lead capture + booking tracking dashboard\n"
    "3. *Premium* — Voice note AI + custom workflows + analytics\n"
    "Short, clear aur WhatsApp-friendly jawab do. Har point ke baad ek khali line rakho."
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
        answer = clean_format(response.text or "Abhi main iska jawab nahi bana paaya.")

        history.append(types.Content(role="user", parts=[types.Part(text=user_text)]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        if len(history) > MAX_MESSAGES:
            del history[:-MAX_MESSAGES]

        print("gemini time:", round(time.time() - start, 2), flush=True)
        return answer
    except Exception as e:
        print("ai error:", repr(e), "after", round(time.time() - start, 2), flush=True)
        return "Abhi jawab nahi de pa raha, thodi der baad try karo."


def ask_ai_audio(user_id, audio_bytes, mime_type):
    history = histories.setdefault(user_id, [])
    audio_part = types.Part.from_bytes(
        data=audio_bytes, mime_type=(mime_type or "audio/ogg").split(";")[0].strip()
    )
    instruction = types.Part(
        text="User ne yeh voice message bheja hai. Iska short aur helpful jawab do."
    )
    user_content = types.Content(role="user", parts=[audio_part, instruction])

    start = time.time()
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=history + [user_content],
            config=GEN_CONFIG,
        )
        answer = clean_format(response.text or "Main voice samajh nahi paaya.")

        history.append(types.Content(role="user", parts=[types.Part(text="[voice message bheja]")]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        if len(history) > MAX_MESSAGES:
            del history[:-MAX_MESSAGES]

        print("gemini audio time:", round(time.time() - start, 2), flush=True)
        return answer
    except Exception as e:
        print("ai audio error:", repr(e), "after", round(time.time() - start, 2), flush=True)
        return "Voice samajh nahi aayi, dobara bhejo ya text mein likho."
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
    "Tum nowtab ke official WhatsApp AI assistant ho. "
    "Jab koi client pehli baar message kare ya services puche, toh warm welcome ke saath yeh menu dikhao:\n"
    "1. *Basic* — Automated welcome reply + FAQ menu\n"
    "2. *Advance* — Lead capture + booking tracking dashboard\n"
    "3. *Premium* — Voice note AI + custom workflows + analytics\n"
    "Short, clear aur WhatsApp-friendly jawab do. Har point ke baad ek khali line rakho."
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
        answer = clean_format(response.text or "Abhi main iska jawab nahi bana paaya.")

        history.append(types.Content(role="user", parts=[types.Part(text=user_text)]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        if len(history) > MAX_MESSAGES:
            del history[:-MAX_MESSAGES]

        print("gemini time:", round(time.time() - start, 2), flush=True)
        return answer
    except Exception as e:
        print("ai error:", repr(e), "after", round(time.time() - start, 2), flush=True)
        return "Abhi jawab nahi de pa raha, thodi der baad try karo."


def ask_ai_audio(user_id, audio_bytes, mime_type):
    history = histories.setdefault(user_id, [])
    audio_part = types.Part.from_bytes(
        data=audio_bytes, mime_type=(mime_type or "audio/ogg").split(";")[0].strip()
    )
    instruction = types.Part(
        text="User ne yeh voice message bheja hai. Iska short aur helpful jawab do."
    )
    user_content = types.Content(role="user", parts=[audio_part, instruction])

    start = time.time()
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=history + [user_content],
            config=GEN_CONFIG,
        )
        answer = clean_format(response.text or "Main voice samajh nahi paaya.")

        history.append(types.Content(role="user", parts=[types.Part(text="[voice message bheja]")]))
        history.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        if len(history) > MAX_MESSAGES:
            del history[:-MAX_MESSAGES]

        print("gemini audio time:", round(time.time() - start, 2), flush=True)
        return answer
    except Exception as e:
        print("ai audio error:", repr(e), "after", round(time.time() - start, 2), flush=True)
        return "Voice samajh nahi aayi, dobara bhejo ya text mein likho."
