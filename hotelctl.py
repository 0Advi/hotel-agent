"""Hand controls, for use while the agent is running (or instead of it).

Talk to the hotel API directly:
    python hotelctl.py status | rooms | bookings | events [AFTER]
    python hotelctl.py assign BOOKING_ID ROOM
    python hotelctl.py clean ROOM
    python hotelctl.py repair ROOM
    python hotelctl.py reply MESSAGE_ID "text" --topics room_problem,safety --escalate

Steer the running agent (writes control.json; the agent picks it up within a second):
    python hotelctl.py block 203 204          python hotelctl.py unblock 203
    python hotelctl.py block-floor 2          python hotelctl.py unblock-floor 2
    python hotelctl.py cleaners 1             python hotelctl.py repair-people 0
    python hotelctl.py rate 2                 python hotelctl.py notice-mode ask|auto
    python hotelctl.py pause | resume         python hotelctl.py control   (show it)

See what the agent knows (from the newest run folder):
    python hotelctl.py show
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from agent import HERE, load_env
from api import ApiError, HotelApi
import rules as R

CONTROL = HERE / "control.json"


def api() -> HotelApi:
    load_env(HERE / ".env")
    key = os.getenv("HOTEL_API_KEY") or sys.exit("Set HOTEL_API_KEY in .env")
    return HotelApi(os.getenv("HOTEL_API_BASE", "https://ai-interview.azzurrohotels.com/api/hotel/v1"), key)


def control() -> dict:
    return json.loads(CONTROL.read_text()) if CONTROL.exists() else {}


def save_control(c: dict) -> None:
    CONTROL.write_text(json.dumps(c, indent=2))
    print("control.json ->", json.dumps(c))


def show() -> None:
    runs = sorted(p for p in (HERE / "runs").iterdir() if p.is_dir()) if (HERE / "runs").exists() else []
    if not runs:
        sys.exit("No runs yet.")
    s = json.loads((runs[-1] / "state.json").read_text())
    print(f"Run: {runs[-1].name}")
    waiting = [b for b in s["bookings"].values() if b.get("arrived") and not b.get("housed")
               and not b.get("checked_out") and not b.get("left_unhoused")]
    print("Guests waiting for a room:", [(b["booking_id"], b.get("guest")) for b in waiting] or "none")
    dirty = {rn: R.fmt(t) for rn, t in s["dirty_since"].items()}
    print("Dirty rooms (since):", dirty or "none")
    print("Cleaning now:", s["cleaning"] or "none")
    print("Repair queue:", s["repair_queue"] or "none", "| repairing:", s["repairing"] or "none")
    un = [(m["message_id"], m["text"][:60]) for m in s["messages"].values() if not m.get("replied")]
    print("Unanswered messages:", un or "none")
    print("Blocked by notice: rooms", s["notice_blocked_rooms"], "floors", s["notice_blocked_floors"])
    print("Cleaners:", s["cleaners"], "repair people:", s["repair_people"])
    for n in s["notices"]:
        print("NOTICE:", n["text"], "\n  reading:", n["plan"])
    print("Stats:", s["stats"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd")
    ap.add_argument("args", nargs="*")
    ap.add_argument("--topics", default="")
    ap.add_argument("--escalate", action="store_true")
    a = ap.parse_args()
    cmd, args = a.cmd, a.args
    try:
        if cmd in ("status", "rooms", "bookings"):
            h = api()
            ans = getattr(h, cmd)()
            if cmd == "rooms":
                for r in ans:
                    print(r)
            elif cmd == "bookings":
                for b in ans:
                    print(b)
            else:
                print(ans)
            print("hotel_time:", h.hotel_time)
        elif cmd == "events":
            events, nxt = api().events(args[0] if args else 0)
            for e in events:
                print(e)
            print("next:", nxt)
        elif cmd == "assign":
            print(api().assign(args[0], args[1]))
        elif cmd == "clean":
            print(api().clean(args[0]))
        elif cmd == "repair":
            print(api().repair(args[0]))
        elif cmd == "reply":
            topics = [t for t in a.topics.split(",") if t]
            print(api().reply(args[0], args[1], topics, a.escalate))
        elif cmd in ("block", "unblock"):
            c = control()
            rooms = set(map(str, c.get("blocked_rooms", [])))
            unrooms = set(map(str, c.get("unblocked_rooms", [])))
            if cmd == "block":
                rooms, unrooms = rooms | set(args), unrooms - set(args)
            else:  # also overrides a block that came from the notice
                rooms, unrooms = rooms - set(args), unrooms | set(args)
            c["blocked_rooms"], c["unblocked_rooms"] = sorted(rooms), sorted(unrooms)
            save_control(c)
        elif cmd in ("block-floor", "unblock-floor"):
            c = control()
            fl = set(map(int, c.get("blocked_floors", [])))
            unfl = set(map(int, c.get("unblocked_floors", [])))
            ns = set(map(int, args))
            if cmd == "block-floor":
                fl, unfl = fl | ns, unfl - ns
            else:
                fl, unfl = fl - ns, unfl | ns
            c["blocked_floors"], c["unblocked_floors"] = sorted(fl), sorted(unfl)
            save_control(c)
        elif cmd in ("cleaners", "repair-people", "rate"):
            c = control()
            c[{"cleaners": "cleaners", "repair-people": "repair_people", "rate": "rate"}[cmd]] = float(args[0]) if cmd == "rate" else int(args[0])
            save_control(c)
        elif cmd == "notice-mode":
            c = control()
            c["notice_mode"] = args[0]
            save_control(c)
        elif cmd in ("pause", "resume"):
            c = control()
            c["pause"] = cmd == "pause"
            save_control(c)
        elif cmd == "control":
            print(json.dumps(control(), indent=2))
        elif cmd == "show":
            show()
        else:
            sys.exit(__doc__)
    except ApiError as e:
        sys.exit(f"API error: {e}")
    except IndexError:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
