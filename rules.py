"""Hotel facts and the rules that decide whether a room suits a guest."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

TYPE_RANK = {"single": 1, "double": 2, "family": 3}
RANK_TYPE = {v: k for k, v in TYPE_RANK.items()}
DAY_START = 6 * 60   # 06:00
DAY_END = 22 * 60    # 22:00
CLEAN_MINUTES = 30
CLEAN_DEADLINE = 4 * 60
REPAIR_MINUTES = 45
REPAIR_DEADLINE = 2 * 60
WAIT_LIMIT = 30


def room_floor(room: Any) -> int:
    """Room 304 is on floor 3."""
    return int(str(room)[0])


def room_type_of(room: Any) -> str:
    """Rooms ending in 1-2 are single, 3-4 double, 5 family."""
    last = int(str(room)[-1])
    return "single" if last in (1, 2) else "double" if last in (3, 4) else "family"


def type_rank(t: Any) -> int:
    if t is None:
        return 1
    s = str(t).strip().lower()
    for name, rank in TYPE_RANK.items():
        if name in s:
            return rank
    if s in ("twin", "king", "queen", "suite"):
        return 2 if s != "suite" else 3
    return 1


def to_minutes(t: Any) -> Optional[float]:
    """Hotel time as minutes after midnight. Accepts '09:30', '09:30:15',
    ISO datetimes, or a number of minutes."""
    if t is None or t == "":
        return None
    if isinstance(t, (int, float)):
        return float(t)
    s = str(t).strip()
    m = re.search(r"(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*([ap])\.?\s*m\b", s, re.I)
    if m:  # "6:20pm", "6 PM", "11:05 a.m."
        h, mi = int(m.group(1)) % 12, int(m.group(2) or 0)
        if m.group(4).lower() == "p":
            h += 12
        return h * 60 + mi + int(m.group(3) or 0) / 60
    m = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", s)
    if m:
        h, mi, sec = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
        return h * 60 + mi + sec / 60
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d.hour * 60 + d.minute + d.second / 60
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return None


def fmt(minutes: Optional[float]) -> str:
    if minutes is None:
        return "--:--"
    m = int(minutes)
    return f"{m // 60:02d}:{m % 60:02d}"


def suitable(room: dict, booking: dict, needs: dict) -> bool:
    """Hard rules: big enough, floor 1 for step_free, and any hard need from the comment."""
    rn = room["room"]
    if type_rank(room.get("type") or room_type_of(rn)) < type_rank(booking.get("room_type")):
        return False
    floor = int(room.get("floor") or room_floor(rn))
    if booking.get("step_free") or needs.get("step_free"):
        if floor != 1:
            return False
    if needs.get("min_type") and type_rank(room.get("type") or room_type_of(rn)) < type_rank(needs["min_type"]):
        return False
    if needs.get("bigger") and booking.get("room_type") and \
            type_rank(room.get("type") or room_type_of(rn)) <= min(type_rank(booking["room_type"]), 2):
        return False  # "we need a bigger bed than I booked": at least one size up
    if needs.get("floor") and floor != int(needs["floor"]):
        return False
    if needs.get("min_floor") and floor < int(needs["min_floor"]):
        return False
    if needs.get("max_floor") and floor > int(needs["max_floor"]):
        return False
    if str(rn) in {str(r) for r in needs.get("avoid_rooms") or []}:
        return False
    if needs.get("avoid_floors") and floor in {int(f) for f in needs["avoid_floors"]}:
        return False
    return True
