"""Careful client for the hotel API.

The hotel system is "old", so every call goes through one place that:
- keeps under the rate limit (default 4 requests a second, the limit is 5),
- retries timeouts, connection errors, 429 and 5xx with growing waits,
- honours Retry-After,
- copes with answers that are not valid JSON,
- remembers the latest hotel_time it saw.
Only the standard library is used, so there is nothing to install.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Optional

log = logging.getLogger("api")


class ApiError(Exception):
    """A request that failed for good (after retries, or a 4xx that won't change)."""

    def __init__(self, status: Optional[int], body: Any, path: str):
        super().__init__(f"{path} -> {status}: {str(body)[:300]}")
        self.status = status
        self.body = body
        self.path = path


class DayOver(ApiError):
    """The hotel day has ended (410), or no day is running (409)."""


class RateLimiter:
    """At most `rate` requests a second, shared by every thread."""

    def __init__(self, rate: float):
        self.min_gap = 1.0 / rate
        self.lock = threading.Lock()
        self.next_free = 0.0

    def set_rate(self, rate: float) -> None:
        with self.lock:
            self.min_gap = 1.0 / max(rate, 0.1)

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_free)
            self.next_free = start + self.min_gap
        delay = start - time.monotonic()
        if delay > 0:
            time.sleep(delay)


class HotelApi:
    def __init__(self, base_url: str, key: str, rate: float = 4.0, timeout: float = 8.0,
                 max_attempts: int = 3):
        self.base = base_url.rstrip("/")
        self.key = key
        self.limiter = RateLimiter(rate)
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.hotel_time: Optional[str] = None
        self.calls = 0
        self.failures = 0
        # "running" | "over" (410: the day ended) | "none" (409: no day running)
        self.day_state = "unknown"

    # ------------------------------------------------------------------ core
    def request(self, method: str, path: str, body: Optional[dict] = None,
                attempts: Optional[int] = None) -> Any:
        attempts = attempts or self.max_attempts
        url = self.base + path
        data = json.dumps(body).encode() if body is not None else None
        last: Optional[ApiError] = None
        for attempt in range(1, attempts + 1):
            self.limiter.wait()
            self.calls += 1
            req = urllib.request.Request(url, data=data, method=method)
            req.add_header("Authorization", f"Bearer {self.key}")
            req.add_header("Accept", "application/json")
            if data is not None:
                req.add_header("Content-Type", "application/json")
            status: Optional[int] = None
            retry_after: Optional[float] = None
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    status = resp.status
                    raw = resp.read()
                parsed = self._parse(raw)
                if parsed is _BAD_JSON:
                    # A 200 with a broken body: treat it like a server hiccup.
                    last = ApiError(status, raw[:200], path)
                    log.warning("%s %s: unreadable answer (attempt %d)", method, path, attempt)
                else:
                    self._note_time(parsed)
                    self.day_state = "running"
                    return parsed
            except urllib.error.HTTPError as e:
                status = e.code
                raw = e.read() if hasattr(e, "read") else b""
                parsed = self._parse(raw)
                body_out = raw[:300] if parsed is _BAD_JSON else parsed
                if not isinstance(body_out, (bytes, bytearray)):
                    self._note_time(body_out)
                last = ApiError(status, body_out, path)
                ra = e.headers.get("Retry-After") if e.headers else None
                if ra:
                    try:
                        retry_after = float(ra)
                    except ValueError:
                        retry_after = None
                text = str(body_out).lower()
                if status == 410 or "day is over" in text:
                    self.day_state = "over"
                    raise DayOver(status, body_out, path)
                if status == 409 and "no hotel day" in text:
                    self.day_state = "none"
                    raise DayOver(status, body_out, path)
                if status not in (408, 425, 429) and status < 500:
                    # 4xx: our request is wrong (or already done). Retrying won't help.
                    self.failures += 1
                    raise last
                log.warning("%s %s -> %s (attempt %d)", method, path, status, attempt)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                last = ApiError(None, repr(e), path)
                log.warning("%s %s: %r (attempt %d)", method, path, e, attempt)
            if attempt < attempts:
                # Short waits: the main loop tries again on its next tick anyway, and a long
                # wait here would freeze arrivals for many hotel minutes.
                wait = min(retry_after, 3.0) if retry_after is not None else min(0.3 * 2 ** (attempt - 1), 1.5)
                if method == "POST" and (status in (502, 504) or status is None):
                    # The old system may still be working on the first try (a gateway timeout is not
                    # a "no"). Give it time to finish before asking again, so we don't race it.
                    wait = max(wait, 2.5)
                time.sleep(wait)
        self.failures += 1
        raise last or ApiError(None, "unknown", path)

    @staticmethod
    def _parse(raw: bytes) -> Any:
        if not raw or not raw.strip():
            return {}
        try:
            return json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return _BAD_JSON

    def _note_time(self, parsed: Any) -> None:
        if isinstance(parsed, dict) and parsed.get("hotel_time"):
            self.hotel_time = parsed["hotel_time"]

    # --------------------------------------------------------- endpoints
    def status(self) -> dict:
        return self.request("GET", "/status")

    def rooms(self) -> list[dict]:
        return _list_of(self.request("GET", "/rooms"), "rooms")

    def bookings(self) -> list[dict]:
        """The report comes in pages ({"page": 1, "pages": 3, "bookings": [...]}): read them all."""
        first = self.request("GET", "/bookings")
        raw = [first]
        pages = 1
        if isinstance(first, dict):
            try:
                pages = int(first.get("pages") or first.get("total_pages") or 1)
            except (TypeError, ValueError):
                pages = 1
        for n in range(2, min(pages, 50) + 1):
            raw.append(self.request("GET", f"/bookings?page={n}"))
        self.last_bookings_raw = raw
        found = all_bookings(raw)
        first_ids = {b["booking_id"] for b in all_bookings(first)}
        if pages > 1 and len(found) == len(first_ids):
            log.warning("Booking report: pages 2..%d added nothing new; the page parameter may be different", pages)
        return found

    def events(self, after: Any) -> tuple[list[dict], Any]:
        ans = self.request("GET", f"/events?after={after}")
        events = _list_of(ans, "events")
        nxt = ans.get("next") if isinstance(ans, dict) else None
        if nxt is None and events:
            nxt = events[-1].get("event_id", after)
        return events, (after if nxt is None else nxt)

    def assign(self, booking_id: Any, room: Any) -> Any:
        return self.request("POST", "/assign", {"booking_id": booking_id, "room": room})

    def clean(self, room: Any) -> Any:
        return self.request("POST", "/clean", {"room": room})

    def repair(self, room: Any) -> Any:
        return self.request("POST", "/repair", {"room": room})

    def reply(self, message_id: Any, text: str, topics: list[str], escalate: bool) -> Any:
        return self.request("POST", "/reply", {"message_id": message_id, "text": text,
                                               "topics": topics, "escalate": bool(escalate)})


_BAD_JSON = object()


def all_bookings(ans: Any) -> list[dict]:
    """Every booking anywhere in the report, whatever lists it is split into
    (e.g. {"in_house": [...], "arrivals": [...]}). A list's name is kept as a hint."""
    found: dict[str, dict] = {}

    def walk(x: Any, section: str) -> None:
        if isinstance(x, list):
            for item in x:
                walk(item, section)
        elif isinstance(x, dict):
            bid = x.get("booking_id", x.get("id") if ("guest" in x or "room_type" in x) else None)
            if bid is not None and ("guest" in x or "room_type" in x or "status" in x):
                b = dict(x)
                b["booking_id"] = bid
                if section and "status" not in b:
                    b["status"] = section
                found[str(bid)] = {**found.get(str(bid), {}), **b}
            for k, v in x.items():
                if isinstance(v, (list, dict)):
                    walk(v, k)
    walk(ans, "")
    return list(found.values())


def _list_of(ans: Any, key: str) -> list[dict]:
    """The answer may be a bare list or an object holding the list under some key."""
    if isinstance(ans, list):
        return [x for x in ans if isinstance(x, dict)]
    if isinstance(ans, dict):
        for k in (key, "data", "items", "results"):
            v = ans.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []
