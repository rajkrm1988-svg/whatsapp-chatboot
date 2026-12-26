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


def send_list_menu(
    to: str,
    header_text: str,
    body_text: str,
    button_text: str,
    sections: list[dict],
    footer_text: str = "ABC Clinic",
):
    """
    Sends a WhatsApp Interactive List Message with Meta length guards.
    """
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{_phone_number_id()}/messages"
    safe_sections = []
    for sec in (sections or [])[:10]:
        safe_rows = []
        for row in (sec.get("rows") or [])[:10]:
            item = {
                "id": str(row.get("id", ""))[:200],
                "title": str(row.get("title", ""))[:24],
            }
            desc = row.get("description")
            if desc:
                item["description"] = str(desc)[:72]
            safe_rows.append(item)

        safe_sec = {"rows": safe_rows}
        sec_title = str(sec.get("title", "") or "")[:24].strip()
        if sec_title:
            safe_sec["title"] = sec_title
        safe_sections.append(safe_sec)

    payload = {
        "messaging_product": "whatsapp",
        "to": to,
        "type": "interactive",
        "interactive": {
            "type": "list",
            "header": {"type": "text", "text": header_text[:60]},
            "body": {"text": body_text[:1024]},
            "footer": {"text": footer_text[:60]},
            "action": {
                "button": button_text[:20],
                "sections": safe_sections,
            },
        },
    }
    return _post_with_retry(url, payload)
