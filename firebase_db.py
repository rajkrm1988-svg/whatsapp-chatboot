import os
import re
import time
import threading
from datetime import datetime
import requests

FIREBASE_DB_URL = os.environ.get(
    "FIREBASE_DB_URL",
    "https://whatsapp-booking-a97cd-default-rtdb.firebaseio.com",
).rstrip("/")
BOOKINGS_PATH = "/nowtab_whatsapp_bookings"
QUEUE_PATH = "/nowtab_queue_state"
COUNTERS_PATH = "/nowtab_token_counters"

_session = requests.Session()
_token_lock = threading.Lock()


def today_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _safe_key(raw: str) -> str:
    return re.sub(r"[.#$\[\]/]", "_", raw or "booking")


def _fetch_all_bookings() -> dict:
    res = _session.get(f"{FIREBASE_DB_URL}{BOOKINGS_PATH}.json", timeout=10)
    res.raise_for_status()
    data = res.json()
    return data if isinstance(data, dict) else {}


def _get_next_token(target_date: str) -> int:
    """Atomic-style daily token: always max(counter, existing_bookings) + 1."""
    counter_url = f"{FIREBASE_DB_URL}{COUNTERS_PATH}/{target_date}.json"
    with _token_lock:
        c_res = _session.get(counter_url, timeout=8)
        c_res.raise_for_status()
        current = c_res.json()
        try:
            counter_num = int(current) if current is not None else 0
        except (TypeError, ValueError):
            counter_num = 0

        existing = _fetch_all_bookings()
        max_booking_token = 0
        for item in existing.values():
            if isinstance(item, dict) and item.get("date") == target_date:
                try:
                    t = int(item.get("token", 0))
                    if t > max_booking_token:
                        max_booking_token = t
                except (TypeError, ValueError):
                    pass

        next_token = max(counter_num, max_booking_token) + 1

        put_res = _session.put(counter_url, json=next_token, timeout=8)
        put_res.raise_for_status()
        return next_token


def create_booking(phone: str, name: str, target_date: str, preferred_time: str) -> dict:
    date_str = (target_date or today_iso()).strip()
    next_token = _get_next_token(date_str)

    now_ms = int(time.time() * 1000)
    clean_phone = re.sub(r"\D", "", phone or "")
    booking_id = _safe_key(
        f"NT-{date_str.replace('-', '')}-{next_token}-{clean_phone[-4:] or 'WA'}"
    )

    payload = {
        "id": booking_id,
        "token": next_token,
        "name": (name or "Patient").strip(),
        "phone": clean_phone or (phone or "").strip(),
        "date": date_str,
        "time": (preferred_time or "Morning").strip(),
        "status": "Pending",
        "createdAt": now_ms,
        "updatedAt": now_ms,
    }

    put_res = _session.put(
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


def cancel_latest_booking_for_phone(phone: str):
    latest = get_latest_booking_for_phone(phone)
    if not latest:
        return None
    if latest.get("status") in {"Cancelled", "Completed"}:
        return latest

    booking_id = latest.get("id")
    now_ms = int(time.time() * 1000)
    patch_res = _session.patch(
        f"{FIREBASE_DB_URL}{BOOKINGS_PATH}/{booking_id}.json",
        json={"status": "Cancelled", "updatedAt": now_ms},
        timeout=10,
    )
    patch_res.raise_for_status()
    latest["status"] = "Cancelled"
    latest["updatedAt"] = now_ms
    return latest


def get_queue_state() -> dict:
    try:
        res = _session.get(f"{FIREBASE_DB_URL}{QUEUE_PATH}.json", timeout=8)
        res.raise_for_status()
        data = res.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def get_tokens_ahead(booking: dict, queue: dict) -> int:
    if not booking:
        return 0
    b_date = booking.get("date")
    if booking.get("status") not in {"Pending", "Confirmed"}:
        return 0

    try:
        my_token = int(booking.get("token", 0))
    except (TypeError, ValueError):
        return 0

    current_token = 0
    if queue.get("currentDate") == b_date and queue.get("currentBookingId"):
        try:
            current_token = int(queue.get("currentToken", 0))
        except (TypeError, ValueError):
            current_token = 0

    existing = _fetch_all_bookings()
    ahead = 0
    for item in existing.values():
        if not isinstance(item, dict) or item.get("date") != b_date:
            continue
        if item.get("id") == booking.get("id"):
            continue
        if item.get("status") != "Confirmed":
            continue
        try:
            t = int(item.get("token", 0))
        except (TypeError, ValueError):
            continue
        if current_token < t < my_token:
            ahead += 1
    return ahead
