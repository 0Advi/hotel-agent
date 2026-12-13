# Hotel agent

A program that runs a 20-room hotel by itself through the hotel system's API. It assigns rooms to arriving guests, follows booking comments, keeps two cleaners and one repair person busy on the right rooms, answers every guest message with the right topics and `escalate` flag, and handles the mid-day notice.

It needs only Python 3.9+ and the standard library: there is nothing to install. An AI provider is optional. Without one, keyword rules make every decision.

## Run it

```bash
cp .env.example .env        # put your HOTEL_API_KEY in .env (never commit it)
# 1. start a practice day on the website
# 2. then:
python3 agent.py
```

- If no day is running yet, the program waits and starts as soon as you start one on the page.
- When the day ends it prints a summary and then **waits for your next practice day, starting it with a completely fresh state** (a new `runs/` folder). It never carries guests or event positions over from one day to the next. Use `--once` to exit after one day.
- Each run gets a folder `runs/<time>/` with `decisions.log` (every decision with the hotel time and the reason), `agent.log`, `ALERTS.txt`, `state.json` and `summary.txt`. **`decisions.log` is what to read to explain your run.**
- If you stop it (Ctrl+C) or change the code mid-day, restart with `python3 agent.py --resume`. It picks up from the saved state without repeating actions.
- `--dry-run` decides everything but sends nothing.

## How it works

One loop, about twice a second (`agent.py`, `Hotel.tick`):

1. **Read new events** from `/events?after=…`, skipping any event seen before, because the old system can repeat itself.
2. **Refresh `/rooms`** every 2 seconds. It is the truth about clean, occupied and cleaner-inside. The `/bookings` report only fills gaps once per hotel hour, because it can be stale. Events are fresher.
3. **Act, most urgent first.** Each step is isolated, so one failing call can't block the others:
   - **Arrivals:** every arrived guest without a valid room gets one immediately.
   - **Messages:** classify, send the repair person or move the guest if needed, then reply once.
   - **Planning:** every guest arriving in the next 3 hours gets a planned room, which steers the cleaners. About 25 hotel minutes before arrival, the room is assigned for real if it is free and clean, so the guest gets it the moment they arrive.
   - **Cleaning:** up to 2 cleaners at once. Rooms needed for an arrival go first, then the oldest dirty room, against its 4-hour limit. A cleaner is never sent into a room where a guest is staying.
   - **Repairs:** one repair person. Safety jobs go first, then each job by its 2-hour deadline.
4. **Save state** to disk.

### Choosing a room (`pick_room`, `score`)
*Hard rules:* the room must be free, clean, without a cleaner inside, not blocked, of the booked size or bigger, on floor 1 for `step_free` guests, and meet any hard need from the comment (exact floor, floor range, bigger room, rooms or floors to avoid).
*If nothing fits:* relax the comment needs in steps (keep only step-free and size, then booking rules only). Even then, pick the room *closest* to what the comment asked, for example floor 3 when floor 2 is closed and "low floor" was requested.
*Among rooms that fit,* lowest score wins:
- no upgrade unless needed, so bigger rooms stay available
- floor 1 kept free for step-free guests still to come
- rooms with an open fault are avoided
- a room planned for another guest is avoided
- the comment's preferences: a named room, near another guest, quiet

### Lessons from the first real practice day
- **One day per state.** The first version kept running from one practice day into the next and reused yesterday's guests and event position, so it missed today's bookings. Now a day that ends (410 "day is over", 409 "no day running", or a hotel clock that jumps back) ends the run, and the next day starts from scratch.
- **`/rooms` is the truth for who is in a room.** The program's own records only fill in when the room list is stale.
- **An unknown guest arrives:** pull the booking report at once. If their booking is still unknown, give them a bigger room, because bigger is allowed and smaller is not.
- **Guests write in other languages** (e.g. Spanish). Common Spanish, French, German and Hindi phrases are recognised, and the AI, when on, reads any language.
- **`question` only means a request for information.** "Can someone talk to them?" is a noise complaint, not a question.
- **Two guests wanting the same room:** a guest who needs floor 1 wins a floor-1 room from a guest who doesn't. The other guest is planned into a different room before arriving, which is not a move. Otherwise whoever planned the room first keeps it.
- **The booking report comes in pages** (`"page": 1, "pages": 3`). Every page is read (`/bookings?page=N`). Reading only page 1 hid every guest booked before the day.
- **A guest whose booking we don't know never takes a room already set aside for a known guest.** If they are refused a small room, the next try is one size up. Only a refused family room upstairs suggests they need floor 1.
- **The booking report is read in full, whatever lists it uses.** It may split bookings into separate lists (e.g. guests staying vs arriving), so the program collects every booking from every list. It also saves each raw report as `runs/<time>/bookings_report_HHMM.json`.
- **Check that the hotel really checked the guest in.** If the room list still doesn't show the guest a few minutes after we gave them a room, the hotel refused, so the program picks another room. While a check-in is pending, that room is never given to anyone else.
- **Learning from a refusal.** If a clean, empty upstairs room was refused for a guest whose booking we don't know, the program assumes they need floor 1 and sticks to that.
- **"We need a bigger bed than I booked"** means at least one size up. **Times like "6:20pm"** are read correctly.
- **Notices like "rooms 302 and 402 must be empty and clean at 16:55 and stay that way for one hour"** are handled in full. The guests are moved, the rooms are cleaned in time for the deadline, nobody new is put in them, and they are freed again an hour later.

### Floor 1 and family rooms (the scarce rooms)
Floor 1 has only 5 rooms, and most days bring 3 or 4 guests who can't use stairs. There are only 4 family rooms. Most lost guests in practice came from one of these running out, so the rules are:
- **Step-free guests** (booking field *or* a comment like "bad knee, cannot manage stairs") are planned as soon as their booking is known, not 3 hours ahead. Their floor-1 rooms are held all day.
- A guest who can use stairs takes a floor-1 room only if nothing else fits. **The last free floor-1 room is kept** for a step-free guest who may book later in the day, unless this guest's own comment can only be met there.
- **Family rooms** are not handed to guests who don't need one while a guest who does is due within 6 hours.
- **A step-free need is never relaxed while planning.** As a last resort, a guest who is already waiting and whose stairs problem is only in the comment gets an upstairs room, because that is better than losing them.
- **The room list is trusted for who has arrived**, even if the "guest arrived" event is late.
- **No same-room re-assigns.** A guest is never assigned again to the room they are already in, because that would count as a move.
- **After a notice that empties rooms**, the closed rooms are re-checked every loop until nobody is left inside.
- **Repairs go to the room the guest was in when they wrote**, including after the program has moved them.

### Stress test
`./stress_test.sh 1 2 3 4 5` plays random days against the mock: random guests (about a quarter step-free), varied comments, bookings made before and during the day, cancellations, messages from whoever is staying, and five kinds of notice (burst pipe, inspector, cleaner off sick, lift broken, power cut). For each guest who left, it reports whether a suitable room was actually free, so you can tell an avoidable loss from an impossible day.

### Reading text (`understand.py`)
- **Booking comments** become needs such as `{step_free, floor, min_floor, max_floor, avoid_floors, min_type, prefer_rooms, quiet, near_guest}`. Comments that don't affect the room ("birthday", "vegetarian") become nothing.
- **Messages:**
  - `topics` is every topic that applies.
  - `escalate` is true only when the guest wants money back or someone could get hurt.
  - `repair` sends the repair person, even if the guest has since left, because the fault is in the room.
  - `move` moves the guest only for a good reason: a real hazard (gas, fire, sparks, flooding, ceiling), or the guest asks to change rooms and there is a problem behind it.
- **Replies** are built from fixed sentences per topic. They never promise money: a refund request "has gone to the manager, who decides". Safety replies say to keep away from the danger and call 112 if anyone is hurt.
- **AI (optional):** if a key is set, the AI reads the comment or message first. Its JSON answer is checked against a fixed list of allowed values, strong safety keywords can never be overruled by the AI, and any AI-written reply is checked for money promises before it is used. If the AI is slow or wrong, the keyword rules are used. The log shows both readings.

### The notice (`on_notice`, `apply_notice`)
When a `notice` event arrives, the program:
1. **Alerts you:** a loud banner in the terminal, a beep, and an entry in `ALERTS.txt`.
2. **Reads the notice** into actions:
   - rooms or floors out of use (no new guests there; move staying guests out; re-plan future guests)
   - fewer cleaners or repair people
   - a new rate limit
   - "lift broken" (make sure every step-free guest is on floor 1)
   - the deadline (a second alert 20 minutes before it)
3. **Acts at once** (`notice_mode: auto`), then keeps retrying any move that wasn't possible yet.

Notices this program doesn't understand are flagged as *"a person may need to act"*. **Read every notice yourself** and correct the program if needed.

### Steering it live (`hotelctl.py`)
While the agent runs, in a second terminal:

```bash
python3 hotelctl.py show                 # what the agent knows: waiting guests, dirty rooms, queues, unanswered messages
python3 hotelctl.py block 203 204        # take rooms out of use (guests are moved out)
python3 hotelctl.py block-floor 2
python3 hotelctl.py unblock 203          # also overrides a block that came from the notice
python3 hotelctl.py cleaners 1           # staff changes
python3 hotelctl.py repair-people 0
python3 hotelctl.py rate 2               # slow down if the API complains
python3 hotelctl.py notice-mode ask      # don't act on notices automatically
python3 hotelctl.py pause | resume
python3 hotelctl.py rooms | bookings | events 0 | status
python3 hotelctl.py assign B12 304       # call the API by hand
python3 hotelctl.py clean 304
python3 hotelctl.py repair 304
python3 hotelctl.py reply M7 "text" --topics room_problem,safety --escalate
```

These commands write `control.json`. The agent reloads it within a second, with no restart.

### Treating the old system with care (`api.py`)
- At most 4 requests a second (the limit is 5).
- Timeouts, connection errors, 429, 5xx and unreadable bodies are retried a few times, with short waits that honour `Retry-After`. Anything still failing is retried on the next loop, so one bad call never freezes the hotel.
- A 4xx is not retried; a "reply already sent" answer counts as done.
- Events are de-duplicated by `event_id`.

## Testing without using a practice day

`mock_server.py` is a local imitation of the API. It runs a full day with:
- in-house guests, arrivals with meaningful and meaningless comments, a cancellation and a booking change
- 10 messages with known right answers
- a burst-pipe notice around 13:40
- random 500s, broken answers, slow answers, repeated events and a 5 requests/second limit

```bash
python3 mock_server.py --speed 8          # 8 hotel minutes per second: a day in 2 minutes
HOTEL_API_BASE=http://127.0.0.1:8765/api/hotel/v1 HOTEL_API_KEY=test python3 agent.py
curl http://127.0.0.1:8765/score          # approximate score, with what went wrong
```

Last mock runs (rules only, no AI, speed 8):
- every arriving guest housed
- every message answered with the expected topics and escalate flag
- all repairs within 2 hours, no cleaning over 4 hours
- nobody left in the closed rooms at the notice deadline

The mock's scoring is only an approximation of the real one.

## Files

| File | What |
|---|---|
| `agent.py` | The loop and every decision (`Hotel` class) |
| `rules.py` | Hotel facts: room types and floors, time parsing, `suitable()` |
| `understand.py` | Reading comments, messages and notices (rules + optional AI) |
| `llm.py` | Optional AI client (Anthropic or any OpenAI-compatible API), short timeout, JSON only |
| `api.py` | Rate-limited, retrying API client |
| `hotelctl.py` | Hand controls and live steering |
| `mock_server.py` | Local imitation of the hotel API for testing |
