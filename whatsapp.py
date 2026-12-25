import os
import requests

GRAPH_VERSION = "v21.0"


def _token() -> str:
    token = os.environ.get("WHATSAPP_TOKEN", "").strip()
    if not token:
        raise RuntimeError("WHATSAPP_TOKEN environment variable is missing")
    return token


def download_media(media_id: str):
    headers = {"Authorization": f"Bearer {_token()}"}

    info_res = requests.get(
        f"https://graph.facebook.com/{GRAPH_VERSION}/{media_id}",
        headers=headers,
        timeout=15,
    )
    info_res.raise_for_status()
    info = info_res.json()
    if "url" not in info:
        raise RuntimeError(f"media info error: {info}")

    file_res = requests.get(info["url"], headers=headers, timeout=30)
    file_res.raise_for_status()
    mime_type = info.get("mime_type", "audio/ogg")
    return file_res.content, mime_type


def send_text_message(to: str, text: str):
    phone_number_id = os.environ.get("PHONE_NUMBER_ID", "").strip()
    if not phone_number_id:
        raise RuntimeError("PHONE_NUMBER_ID environment variable is missing")

    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {_token()}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "text",
        "text": {"body": (text or "")[:4096]},
    }
    res = requests.post(url, headers=headers, json=payload, timeout=15)
    if not res.ok:
        print("WhatsApp send error:", res.status_code, res.text, flush=True)
    return res
