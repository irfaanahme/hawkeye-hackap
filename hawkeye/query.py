"""Interpret questions locally and answer from parameterized database queries."""

from contextlib import closing
from datetime import time
import json
import os
import re
import sqlite3
from urllib.error import URLError
from urllib.request import Request, urlopen

from .archive import clock as format_clock

SCHEMA = {
    "type": "object",
    "properties": {
        "mode": {"enum": ["timeline", "near_event", "unsupported"]},
        "zone": {"type": ["string", "null"]},
        "event": {"enum": ["entered", "exited", None]},
        "start": {"type": ["string", "null"]},
        "end": {"type": ["string", "null"]},
        "anchor_zone": {"type": ["string", "null"]},
        "anchor_event": {"enum": ["entered", "exited", None]},
        "seconds": {"type": ["integer", "null"], "minimum": 1, "maximum": 3600},
        "relation": {"enum": ["before", "after", "around", None]},
    },
    "required": ["mode", "zone", "event", "start", "end", "anchor_zone", "anchor_event", "seconds", "relation"],
    "additionalProperties": False,
}


def hms(seconds):
    total = int(seconds) % 86400
    return f"{total // 3600:02}:{total % 3600 // 60:02}:{total % 60:02}"


def timeline_time(result, seconds):
    return format_clock(seconds, relative=True).rsplit(".", 1)[0] if result.get("time_basis") == "relative" else hms(seconds)


def interpret(question, zones, example_time):
    model = os.getenv("HAWKEYE_MODEL", "llama3.2:3b")
    instructions = (
        "Convert a video archive question into the JSON selection schema. You only select data. "
        "Valid zones are " + ", ".join(zones) + ". Use the exact zone spelling, or null for all zones. "
        "Use 24-hour HH:MM:SS for times. The archive's first time is " + example_time + ". "
        "For 'what happened', use timeline mode and null for unknown filters. "
        "For 'within N seconds after/before/around the first entry or exit', use near_event, "
        "anchor_event entered or exited, the anchor_zone when specified, seconds N, and relation. "
        "The zone field filters returned events. Keep it null unless the question limits results to a zone. "
        "For questions about names, intentions, unrelated requests, or an explicitly unknown zone use unsupported. "
        "Do not infer unstated time bounds or zones. Respond with JSON only."
    )
    request = Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps({
            "model": model, "stream": False, "format": SCHEMA, "keep_alive": "3m",
            "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 210},
            "messages": [{"role": "system", "content": instructions}, {"role": "user", "content": question}],
        }).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=45) as response:
        completion = json.load(response)
    selection = json.loads(completion["message"]["content"])
    return selection, model


def parse_clock(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{2}:\d{2}(:\d{2})?", value):
        raise ValueError("Use a clock time such as 18:00:10.")
    parsed = time.fromisoformat(value)
    return parsed.hour * 3600 + parsed.minute * 60 + parsed.second


TIME_IN_QUESTION = re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)?(?!\d)", re.I)
DIRECTION = {
    "entered": re.compile(r"\b(?:entry|entries|enter(?:ed|ing|s)?|arriv(?:al|ed))\b"),
    "exited": re.compile(r"\b(?:exit(?:ed|s|ing)?|leave|left|depart(?:ure|ed))\b"),
}
RELATIVE = re.compile(r"\b(\d+|[a-z]+)\s+(seconds?|minutes?)\s+(before|after|around|of)\b")
SMALL_NUMBERS = dict(zip("one two three four five six seven eight nine ten fifteen twenty thirty sixty".split(),
                         (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 30, 60)))


def normalise(question, request, zones):
    """Keep database filters tied to phrases actually present in the question."""
    if request.get("mode") == "unsupported":
        return request
    text = question.casefold()
    if re.search(r"\b(?:names?|identit(?:y|ies)|ethnicity|motive|intent)\b", text):
        return {**request, "mode": "unsupported"}
    clocks = []
    for hours, minutes, seconds, period in TIME_IN_QUESTION.findall(text):
        hour = int(hours)
        if period:
            hour = hour % 12 + (12 if period == "pm" else 0)
        clocks.append(f"{hour:02}:{minutes}:{seconds or '00'}")
    scope = next((zone for zone in sorted(zones, key=len, reverse=True) if zone.casefold() in text), None)
    if not scope and request.get("zone") in zones:
        candidate = request["zone"]
        terms = [w for w in candidate.casefold().split() if len(w) >= 4 and w not in {"shared", "floor", "grid"}]
        if any(re.search(r"\b" + re.escape(w) + r"\b", text) for w in terms):
            scope = candidate
    proposed = request.get("zone")
    if proposed and not scope and (proposed not in zones or re.search(r"\b(?:at|inside|near) (?:the )?[a-z]", text)):
        return {**request, "mode": "unsupported"}
    relative = RELATIVE.search(text)
    if relative:
        amount, unit, relation = relative.groups()
        seconds = int(amount) if amount.isdigit() else SMALL_NUMBERS.get(amount)
        if seconds and unit.startswith("minute"):
            seconds *= 60
        before, after = text[:relative.start()], text[relative.end():]
        kind = next((key for key, pattern in DIRECTION.items() if pattern.search(after)), None)
        wanted = next((key for key, pattern in DIRECTION.items() if pattern.search(before)), None)
        return {**request, "mode": "near_event", "event": wanted, "seconds": seconds,
                "relation": "around" if relation == "of" else relation, "anchor_event": kind,
                "anchor_zone": scope if scope and scope.casefold() in after else None,
                "zone": scope if scope and scope.casefold() in before else None, "start": None, "end": None}
    directions = [kind for kind, pattern in DIRECTION.items() if pattern.search(text)]
    before = len(clocks) == 1 and re.search(r"\b(?:before|until)\b", text)
    return {**request, "mode": "timeline", "zone": scope,
            "event": directions[0] if len(directions) == 1 else None,
            "start": clocks[0] if clocks and not before else None,
            "end": clocks[1] if len(clocks) > 1 else clocks[0] if before else None}


DOOR_STATE = re.compile(
    r"\bdoor(?:s)?\s+(?:(?:is|was|were|has|had|been|being|swung|wide|first)\s+)*"
    r"(?:open(?:s|ed|ing)?|clos(?:e|ed|es|ing)|shut)\b|"
    r"\b(?:open(?:ed|ing|s)?|clos(?:e|ed|es|ing)|shut)\s+(?:(?:a|the|this|that|shared|lab|front|back)\s+)*doors?\b",
    re.I,
)


def busiest(result, scope, zones):
    if scope:
        candidates = [zone for zone in zones if scope == zone.casefold()]
        if not candidates:
            candidates = [zone for zone in zones if scope in zone.casefold().split()]
        if len(candidates) != 1:
            return {"text": "Choose a marked line: " + ", ".join(zones) + ".", "engine": "Evidence index", "events": []}
        scope = candidates[0]
    ordered = sorted((e for e in result["events"] if e["aligned"] is not None and e["event"] in ("entered", "exited") and (not scope or e["zone"] == scope)),
                     key=lambda e: (e["aligned"], e["id"]))
    crossings, seen = [], set()
    for event in ordered:
        key = event["group"] or event["id"]
        if key not in seen:
            crossings.append(event)
            seen.add(key)
    if not crossings:
        return {"text": "No crossings were indexed in this selection.", "engine": "Evidence index", "events": []}
    end = earliest = count = 0
    for start, e in enumerate(crossings):
        while end < len(crossings) and crossings[end]["aligned"] < e["aligned"] + 10:
            end += 1
        if end - start > count:
            earliest, count = start, end - start
    peak = crossings[earliest:earliest + count]
    t = peak[0]["aligned"]
    where = f" at {scope}" if scope else ""
    return {"text": f"The busiest observed 10-second window{where} began at {timeline_time(result, t)}. "
                    f"It contained {count} indexed crossings, counting matched camera views once. "
                    "The earliest window is shown when counts tie.",
            "engine": "Evidence index", "events": peak[:16], "count": count,
            "window": {"start": t, "end_exclusive": t + 10}}


def door_answer(question, result, sqlite_file):
    """Ground a relative presence question in a visible door transition and tracked sightings."""
    default = {"text": "Door position is unavailable for this selection. A doorway crossing alone cannot establish an opening.",
               "engine": "Evidence index", "events": []}
    if not any(e["event"] == "door_opened" for e in result.get("events", [])):
        return default
    clauses = re.split(r"(?<=[.!?])\s+", question.strip())
    prefix = None
    if len(clauses) == 2 and "timeline" in clauses[0].casefold():
        prefix, question = clauses
    text = question.casefold().strip().rstrip("?.!")
    match = re.fullmatch(r"(?:who was|who appeared|which (?:people|tracks) were) (?:seen )?in (?:the )?"
                         r"(.+?) within (\d+|[a-z]+) (seconds?|minutes?) (of|before|after) (?:the )?door (?:opening|opened)", text)
    if not match:
        return {"text": "Ask who was in a configured area within a time window of the door opening. The index cannot establish who operated the door.",
                "engine": "Evidence index", "events": []}
    label, amount, unit, relation = match.groups()
    amount = int(amount) if amount.isdigit() else SMALL_NUMBERS.get(amount, 0)
    seconds = amount * (60 if unit.startswith("minute") else 1)
    if not 1 <= seconds <= 3600:
        raise ValueError("Choose a window from one second to one hour.")
    zone = next((e["zone"] for e in result["events"] if e["event"] == "seen" and e["zone"].casefold() == label), None)
    if not zone:
        return {"text": f"No indexed presence observations are available for {label}.", "engine":"Evidence index", "events":[]}
    anchors = [e for e in result["events"] if e["event"] == "door_opened" and e["aligned"] is not None]
    scope_reply = None
    if prefix:
        zones = sorted({e["zone"] for e in result["events"]})
        limits = normalise(prefix, {"mode":"timeline"}, zones)
        start = parse_clock(limits["start"]) if limits.get("start") else None
        end = parse_clock(limits["end"]) if limits.get("end") else None
        if start is not None and end is not None and end < start:
            raise ValueError("Choose a time range within one recorder day.")
        anchors = [a for a in anchors if (not limits.get("zone") or a["zone"] == limits["zone"])
                   and (start is None or a["aligned"] >= start) and (end is None or a["aligned"] <= end)]
        scope_reply = answer(prefix, result, sqlite_file)
    if len(anchors) != 1:
        return {"text":"There are multiple possible openings or none in the requested range. Narrow the time range to one visible opening.",
                "engine":"Evidence index", "events":anchors[:16]}
    anchor = anchors[0]
    t = anchor["aligned"]
    low = t if relation == "after" else t-seconds
    high = t if relation == "before" else t+seconds
    with closing(sqlite3.connect(sqlite_file)) as db:
        sightings = db.execute("SELECT payload FROM events WHERE event='seen' AND zone=? AND aligned BETWEEN ? AND ? ORDER BY ABS(aligned-?), id",
                               (zone,low,high,t))
        by_track = {}
        for row in sightings:
            event = json.loads(row[0])
            by_track.setdefault(event["track"],event)
    chosen = sorted(by_track.values(),key=lambda e:e["aligned"])
    text = (f"Camera {anchor['camera']} shows the door open at {hms(t)} on the reference clock. "
            f"From {hms(low)} to {hms(high)}, {len(chosen)} anonymous camera tracks were observed in {zone}. "
            "The count covers recorded footage only.")
    coverage = result.get("coverage", {}).get("recorder_intervals", {})
    cameras = sorted({e["camera"] for e in result["events"] if e["event"] == "seen" and e["zone"] == zone})
    for camera in cameras:
        if camera in coverage:
            shift = 0 if camera == result["reference"] else result["alignment"]["offset"]
            recorded = sum(max(0, min(high, b + shift) - max(low, a + shift)) for a, b in coverage[camera])
            text += f" Camera {camera} recorded {recorded:g} of the {high-low:g} requested seconds."
    if chosen:
        text += " " + ", ".join(f"{e['track']} at {hms(e['aligned'])}" for e in chosen[:12]) + "."
    events = {e["id"]:e for e in (scope_reply or {}).get("events", [])}
    events.update((e["id"],e) for e in chosen[:12])
    events.pop(anchor["id"],None)
    return {"text": ((scope_reply["text"] + " ") if scope_reply else "") + text, "anchor":anchor,
            "engine": (scope_reply["engine"] + " / evidence index") if scope_reply else "Evidence index",
            "events":list(events.values()), "window":{"start":low,"end":high},"track_count":len(chosen)}


def answer(question, result, sqlite_file):
    if result["alignment"]["status"] != "aligned":
        view = "Clip time" if result.get("time_basis") == "relative" else "Recorder"
        return {"text": f"The camera alignment is unresolved. Open {view} to inspect each source.",
                "engine": "Evidence index", "events": []}
    if not isinstance(question, str) or not question.strip() or len(question) > 450:
        raise ValueError("Enter a question of 1–450 characters.")
    relative = result.get("time_basis") == "relative"
    if relative and re.search(r"(?<!\d)[−-]\d{1,2}:\d{2}", question):
        return {"text": "Use the Aligned timeline to inspect events before Camera A's first frame.",
                "engine": "Evidence index", "events": []}
    if DOOR_STATE.search(question):
        return door_answer(question, result, sqlite_file)
    zones = sorted({event["zone"] for event in result["events"]})
    peak = re.fullmatch(r"when (?:was|is) (?:the )?([\w -]+?) busiest[?!. ]*", question.strip().casefold())
    if peak and peak[1] not in {"it", "traffic"}:
        return busiest(result, peak[1], zones)
    if question.strip().casefold().rstrip("?!.") in {"when was it busiest", "when was traffic busiest"}:
        return busiest(result, None, zones)
    first = min(event["aligned"] for event in result["events"] if event["aligned"] is not None)
    try:
        request, model = interpret(question, zones, timeline_time(result, first))
        if not isinstance(request, dict):
            raise ValueError("Unexpected model output")
        request = normalise(question, request, zones)
        if request.get("mode") == "unsupported" and question.strip().casefold().rstrip("!?.") == "show all crossings":
            request, model = {"mode":"timeline"}, "Evidence index"
    except (URLError, TimeoutError, KeyError, ValueError) as error:
        text = question.strip().casefold().rstrip("?!.").strip()
        known = {"what happened", "show the timeline", "show all crossings"}
        known.update(f"what happened at {article}{zone.casefold()}" for zone in zones for article in ("", "the "))
        supported_range = ("timeline" in text and len(TIME_IN_QUESTION.findall(text)) == 2
                           and any(zone.casefold() in text for zone in zones)
                           and text.startswith(("show ", "reconstruct ")))
        if text not in known and not supported_range:
            raise RuntimeError("Local Llama is unavailable. Use 'Show all crossings' or ask when a marked line was busiest.") from error
        request = normalise(question, {"mode": "timeline"}, zones)
        model = "Evidence index"

    def response(text, events=(), anchor=None):
        return {"text": text, "engine": model, "events": list(events), "anchor": anchor}

    allowed = [None, *zones]
    mode = request.get("mode")
    if mode not in {"timeline", "near_event"} or request.get("zone") not in allowed or request.get("anchor_zone") not in allowed:
        return response("Ask for a timeline by location and time, or for observations around an entry or exit.")
    event_type = request.get("event")
    if event_type not in {None, "entered", "exited"}:
        return response("Use an entry or exit as the event type.")
    conditions = ["aligned IS NOT NULL"]
    if re.search(r"\bcrossings?\b", question, re.I):
        conditions.append("event IN ('entered','exited')")
    bindings = []
    zone = request.get("zone")
    if zone:
        conditions.append("zone = ?")
        bindings.append(zone)
    if event_type:
        conditions.append("event = ?")
        bindings.append(event_type)
    try:
        start = parse_clock(request["start"]) if request.get("start") else None
        end = parse_clock(request["end"]) if request.get("end") else None
    except ValueError:
        return response("I could not read the time window. Try times such as 18:00:10 and 18:00:30.")
    anchor = None
    with closing(sqlite3.connect(sqlite_file)) as connection:
        if mode == "near_event":
            event = request.get("anchor_event")
            seconds = request.get("seconds")
            relation = request.get("relation")
            if event not in {"entered", "exited"} or type(seconds) is not int or not 1 <= seconds <= 3600 or relation not in {"before", "after", "around"}:
                return response("Name an entry or exit and a window in seconds.")
            anchor_query = "SELECT payload FROM events WHERE aligned IS NOT NULL AND event = ?"
            anchor_values = [event]
            if request.get("anchor_zone"):
                anchor_query += " AND zone = ?"
                anchor_values.append(request["anchor_zone"])
            if start is not None:
                anchor_query += " AND aligned >= ?"
                anchor_values.append(start)
            if end is not None:
                anchor_query += " AND aligned <= ?"
                anchor_values.append(end)
            row = connection.execute(anchor_query + " ORDER BY aligned, id LIMIT 1", anchor_values).fetchone()
            if not row:
                return response("The recordings contain no matching anchor event.")
            anchor = json.loads(row[0])
            t = anchor["aligned"]
            low = t if relation == "after" else t - seconds
            high = t if relation == "before" else t + seconds
            start = low if start is None else max(start, low)
            end = high if end is None else min(end, high)
            conditions.append("id <> ?")
            bindings.append(anchor["id"])
            if anchor["group"]:
                conditions.append("(group_id IS NULL OR group_id <> ?)")
                bindings.append(anchor["group"])
        if start is not None:
            conditions.append("aligned >= ?")
            bindings.append(start)
        if end is not None:
            conditions.append("aligned <= ?")
            bindings.append(end)
        where = " FROM events WHERE " + " AND ".join(conditions)
        count, first_time, last_time = connection.execute(
            "SELECT COUNT(*), MIN(aligned), MAX(aligned)" + where, bindings
        ).fetchone()
        sql = "SELECT payload" + where + " ORDER BY aligned, id LIMIT 16"
        found = [json.loads(row[0]) for row in connection.execute(sql, bindings)]
    if not found:
        return response("The indexed footage contains no matching events in that selection.", anchor=anchor)
    first, last = timeline_time(result, first_time), timeline_time(result, last_time)
    scope = f" at {zone}" if zone else ""
    meaning = " Times are relative to Camera A's first frame." if relative else ""
    heading = f"Found {count} camera observation{'s' if count != 1 else ''}{scope}, from {first} to {last}.{meaning}"
    sentences = []
    seen = set()
    for observation in found:
        identifier = observation["group"] or observation["id"]
        if identifier in seen:
            continue
        seen.add(identifier)
        stamp = timeline_time(result, observation["aligned"])
        kind = observation["event"]
        action = {"seen":"a person was observed", "door_opened":"the door opened"}.get(kind, f"a person {kind}")
        sentences.append(f"At {stamp}, {action} at {observation['zone']}.")
        if len(sentences) == 3:
            break
    if anchor is not None:
        anchor_time = timeline_time(result, anchor["aligned"])
        heading = f"The reference crossing is at {anchor_time}. {heading}"
    if count > 16:
        heading += " The first 16 evidence links are shown."
    return response(" ".join([heading, *sentences]), found[:16], anchor)


def live_answer(question, directory):
    """Query one webcam session on its own recorded clock, including stopped sessions."""
    if not isinstance(question,str) or not question.strip() or len(question)>450:
        raise ValueError("Enter a question of 1–450 characters.")
    zone = "Live center line"
    all_crossings = question.casefold().strip().rstrip("?.") in {"show all crossings", "show the timeline", "what happened"}
    path = directory / "events.sqlite"
    reply = {"engine":"Evidence index", "events":[], "text":"This live session has no indexed crossings."}
    if not path.is_file():
        return reply
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        example = db.execute("SELECT strftime('%H:%M:%S', MIN(recorded), 'unixepoch', 'localtime') FROM events").fetchone()[0]
        try:
            intent, model = interpret(question,[zone],example or "00:00:00")
            if not isinstance(intent,dict):
                raise ValueError("Invalid query selection")
            intent = normalise(question,intent,[zone])
        except (URLError,TimeoutError,KeyError,ValueError):
            if not all_crossings:
                raise RuntimeError("Local Llama is unavailable. Use 'Show all crossings' for this live session.")
            model, intent = "Evidence index", {"mode":"timeline"}
        if all_crossings and intent.get("mode") != "timeline":
            model, intent = "Evidence index", {"mode":"timeline"}
        if intent.get("mode") != "timeline" or DOOR_STATE.search(question):
            return {**reply,"text":"Ask for webcam entries or exits, optionally within a clock-time range."}
        conditions, args = ["1=1"], []
        if intent.get("event") in DIRECTION:
            conditions.append("event=?")
            args.append(intent["event"])
        for key, op in (("start",">="),("end","<=")):
            if intent.get(key):
                conditions.append(f"strftime('%H:%M:%S', recorded, 'unixepoch', 'localtime') {op} ?")
                args.append(hms(parse_clock(intent[key])))
        where = " FROM events WHERE " + " AND ".join(conditions)
        n = db.execute("SELECT COUNT(*)"+where,args).fetchone()[0]
        events = [json.loads(row[0]) for row in db.execute("SELECT payload"+where+" ORDER BY recorded,id LIMIT 16",args)]
    for event in events:
        event["crop_url"] = f"/api/live/{directory.name}/evidence/{event['id']}-crop.jpg"
    return {"engine":model,"text":f"{n} matching webcam observations. Showing {len(events)} evidence records.",
            "events":events}
