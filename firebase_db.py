import os
import re
import time
from datetime import datetime
import requests

FIREBASE_DB_URL = os.environ.get(
    "FIREBASE_DB_URL",
    "https://whatsapp-booking-a97cd-default-rtdb.firebaseio.com",
).rstrip("/")
BOOKINGS_PATH = "/nowtab_whatsapp_bookings"
QUEUE_PATH = "/nowtab_queue_state"


def today_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _safe_key(raw: str) -> str:
    return re.sub(r"[.#$\[\]/]", "_", raw or "booking")


def _fetch_all_bookings() -> dict:
    res = requests.get(f"{FIREBASE_DB_URL}{BOOKINGS_PATH}.json", timeout=10)
    res.raise_for_status()
    data = res.json()
    return data if isinstance(data, dict) else {}


def create_booking(phone: str, name: str, preferred_time: str = "Anytime") -> dict:
    today = today_iso()
    existing = _fetch_all_bookings()

    used_tokens = set()
    for item in existing.values():
        if isinstance(item, dict) and item.get("date") == today:
            try:
                t = int(item.get("token", 0))
                if t >= 1:
                    used_tokens.add(t)
            except (TypeError, ValueError):
                pass

    next_token = 1
    while next_token in used_tokens:
        next_token += 1

    now_ms = int(time.time() * 1000)
    clean_phone = re.sub(r"\D", "", phone or "")
    booking_id = _safe_key(
        f"NT-{today.replace('-', '')}-{next_token}-{clean_phone[-4:] or 'WA'}"
    )

    payload = {
        "id": booking_id,
        "token": next_token,
        "name": (name or "Patient").strip(),
        "phone": clean_phone or (phone or "").strip(),
        "date": today,
        "time": (preferred_time or "Anytime").strip(),
        "status": "Pending",
        "createdAt": now_ms,
        "updatedAt": now_ms,
    }

    put_res = requests.put(
        f"{FIREBASE_DB_URL}{BOOKINGS_PATH}/{booking_id}.json",
        json=payload,
        timeout=10,
    )
    put_res.raise_for_status()
    return payload


def get_latest_booking_for_phone(phone: str):
    clean_phone = re.sub(r"\D", "", phone or "")
    existing = _fetch_all_bookings()
    matches = [
        item
        for item in existing.values()
        if isinstance(item, dict)
        and re.sub(r"\D", "", str(item.get("phone", ""))) == clean_phone
    ]
    if not matches:
        return None
    matches.sort(
        key=lambda x: int(x.get("createdAt") or x.get("updatedAt") or 0),
        reverse=True,
    )
    return matches[0]


def get_queue_state() -> dict:
    try:
        res = requests.get(f"{FIREBASE_DB_URL}{QUEUE_PATH}.json", timeout=10)
        res.raise_for_status()
        data = res.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_tokens_ahead(booking: dict, queue: dict) -> int:
    if not booking:
        return 0
    today = today_iso()
    if booking.get("date") != today:
        return 0
    if booking.get("status") not in {"Pending", "Confirmed"}:
        return 0

    try:
        my_token = int(booking.get("token", 0))
    except (TypeError, ValueError):
        return 0

    current_token = 0
    if queue.get("currentDate") == today and queue.get("currentBookingId"):
        try:
            current_token = int(queue.get("currentToken", 0))
        except (TypeError, ValueError):
            current_token = 0

    existing = _fetch_all_bookings()
    ahead = 0
    for item in existing.values():
        if not isinstance(item, dict) or item.get("date") != today:
            continue
        if item.get("id") == booking.get("id"):
            continue
        if item.get("status") != "Confirmed":
            continue
        try:
            t = int(item.get("token", 0))
        except (TypeError, ValueError):
            continue
        if t > current_token and t < my_token:
            ahead += 1
    return ahead
