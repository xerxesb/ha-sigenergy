"""Energy advisor add-on (v0.2).

Listens on Home Assistant's event bus for `energy_advisor_request` events and asks
Claude Code headless (`claude -p`) on the owner's Claude subscription.

Request event data:
  id        unique id (HA uses the request's context id)
  kind      what is being asked, e.g. "plan_check", "morning_review", "revalidate",
            "gate:export", "gate:car_night", "gate:precool", "early_solar"
  question  plain-English question
  choices   allowed decisions, e.g. ["go", "skip"] or ["ok", "adjust"] (default ["start", "wait"])
  snapshot  dict of live numbers from HA

Response event `energy_advisor_response`:
  {id, kind, ok, decision, confidence, reason, actions, seconds, session_id, model, cost_usd}

Every exchange (full prompt + raw answer) is appended to
/share/energy_advisor/log.jsonl and the latest one is published as
sensor.energy_advisor_last (attributes hold the prompt and answer), with a rolling
list of the last 20 in sensor.energy_advisor_log, so they can be inspected in HA.
HA always keeps its own rule as the fallback.
"""
import asyncio
import json
import os
import time
from datetime import datetime, timezone

import aiohttp

WS_URL = "ws://supervisor/core/websocket"
API = "http://supervisor/core/api"
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
MODEL = os.environ.get("ADVISOR_MODEL", "sonnet")
TIMEOUT = int(os.environ.get("ADVISOR_TIMEOUT", "60"))
LOG_DIR = "/share/energy_advisor"
HISTORY: list = []
KEYS = ("time", "kind", "decision", "confidence", "reason", "seconds", "session_id")

HOUSE = (
    "You are the energy advisor for a family home in Sydney, Australia. Hardware: 32 kWh Sigenergy battery, "
    "about 17 kW of south- and west-facing solar (inverter-limited to 10 kW, slow morning ramp, afternoon peak), "
    "BYD Sealion 7 EV (82.5 kWh LFP) on a slow trickle charger (about 1.4-2.5 kW), iZone ducted AC (zones: "
    "Kids+Hall, Master Bed upstairs; Living Room, Offices downstairs; upstairs only from 10pm). Tariff GloBird "
    "ZEROHERO: free grid import 11am-2pm, super export credit 6-9pm (first 15 kWh), $1/day credit if import stays "
    "under 0.03 kWh/h 6-9pm.\n"
    "Owner's rules, in priority order: (1) Overnight bedroom comfort: never let the bedrooms go above 24 C "
    "(24.6 woke him); a little paid grid import is better than a warm bedroom. (2) Otherwise effectively ZERO paid "
    "grid import: the home battery must reach morning solar; export only what is truly spare; shed the car before "
    "comfort. (3) If the owner turns the AC on himself it is never overridden. (4) On hot days keep the house "
    "comfortable, the kids get unhappy above about 25. (5) On strong sun fill the car towards 100%. (6) Never "
    "suggest voice announcements other than the single 8:30pm one. You can only advise or veto actions that "
    "spend energy; you never control safety actions. "
    "Plans must be physically achievable (charger rate x hours, battery kWh, AC kW x hours).\n"
)

FORMAT = (
    "Reply with ONLY a JSON object, no prose before or after: "
    '{"decision": <one of %s>, "confidence": 0.0-1.0, "reason": "<= 200 characters, plain English", '
    '"actions": ["<= 3 short concrete suggestions, may be empty"]}'
)


def log(*a):
    print("[advisor]", *a, flush=True)


async def ask_claude(req: dict):
    choices = req.get("choices") or ["start", "wait"]
    prompt = (f"{HOUSE}\nTask ({req.get('kind', 'decision')}): {req.get('question', '')}\n\n"
              f"Live numbers from Home Assistant (JSON):\n{json.dumps(req.get('snapshot', {}), indent=1)}\n\n"
              + FORMAT % json.dumps(choices))
    proc = await asyncio.create_subprocess_exec(
        "claude", "-p", prompt, "--output-format", "json", "--model", MODEL, "--max-turns", "1", "--tools", "",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, cwd="/data")
    try:
        out, err = await asyncio.wait_for(proc.communicate(), TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        return {"ok": False, "reason": f"Claude took longer than {TIMEOUT}s"}, prompt, ""
    raw = out.decode()
    if proc.returncode != 0:
        return {"ok": False, "reason": (err.decode() or raw)[-200:].strip()}, prompt, raw
    try:
        meta = json.loads(raw)
        text = meta.get("result", "")
        s, e = text.find("{"), text.rfind("}")
        ans = json.loads(text[s:e + 1])
        decision = str(ans.get("decision", "")).lower()
        if decision not in choices:
            decision = choices[-1]
        conf = max(0.0, min(1.0, float(ans.get("confidence", 0))))
        res = {"ok": True, "decision": decision, "confidence": round(conf, 2),
               "reason": str(ans.get("reason", ""))[:240],
               "actions": [str(a)[:160] for a in (ans.get("actions") or [])][:3],
               "session_id": meta.get("session_id"), "cost_usd": meta.get("total_cost_usd"),
               "model": ",".join((meta.get("modelUsage") or {}).keys()) or MODEL}
        return res, prompt, text
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"unreadable answer: {exc}"}, prompt, raw


async def publish(http, req: dict, res: dict, prompt: str, answer: str):
    entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": req.get("kind"),
             "question": req.get("question"), **res}
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(f"{LOG_DIR}/log.jsonl", "a") as f:
            f.write(json.dumps({**entry, "prompt": prompt, "answer": answer}) + "\n")
    except OSError as exc:
        log("log file:", exc)
    HISTORY.insert(0, {k: entry.get(k) for k in KEYS})
    del HISTORY[20:]
    h = {"Authorization": f"Bearer {TOKEN}"}
    state = f"{req.get('kind')}: {res.get('decision', 'error')}"[:250]
    attrs = {**entry, "prompt": prompt[-6000:], "answer": answer[:3000],
             "friendly_name": "Energy advisor last answer", "icon": "mdi:robot"}
    try:
        await http.post(f"{API}/states/sensor.energy_advisor_last", json={"state": state, "attributes": attrs}, headers=h)
        await http.post(f"{API}/states/sensor.energy_advisor_log", headers=h, json={
            "state": len(HISTORY), "attributes": {"entries": HISTORY, "friendly_name": "Energy advisor log", "icon": "mdi:history"}})
    except Exception as exc:  # noqa: BLE001
        log("publish:", repr(exc))


async def main():
    msg_id = 1
    try:
        with open(f"{LOG_DIR}/log.jsonl") as f:
            for line in f.readlines()[-20:][::-1]:
                e = json.loads(line)
                HISTORY.append({k: e.get(k) for k in KEYS})
    except (OSError, ValueError):
        pass
    while True:
        try:
            async with aiohttp.ClientSession() as http, http.ws_connect(WS_URL, heartbeat=30) as ws:
                await ws.receive_json()
                await ws.send_json({"type": "auth", "access_token": TOKEN})
                auth = await ws.receive_json()
                if auth.get("type") != "auth_ok":
                    raise RuntimeError(f"auth failed: {auth}")
                await ws.send_json({"id": msg_id, "type": "subscribe_events", "event_type": "energy_advisor_request"})
                msg_id += 1
                log("connected; waiting for energy_advisor_request events")

                async def handle(data):
                    nonlocal msg_id
                    t0 = time.time()
                    res, prompt, answer = await ask_claude(data)
                    res.update({"id": data.get("id"), "kind": data.get("kind"), "seconds": round(time.time() - t0, 1)})
                    log("answer", json.dumps(res))
                    await ws.send_json({"id": msg_id, "type": "fire_event", "event_type": "energy_advisor_response", "event_data": res})
                    msg_id += 1
                    await publish(http, data, res, prompt, answer)

                async for m in ws:
                    if m.type != aiohttp.WSMsgType.TEXT:
                        break
                    d = json.loads(m.data)
                    if d.get("type") == "event" and d["event"]["event_type"] == "energy_advisor_request":
                        asyncio.create_task(handle(d["event"]["data"]))
        except Exception as exc:  # noqa: BLE001
            log("connection problem:", repr(exc))
        await asyncio.sleep(10)


if __name__ == "__main__":
    asyncio.run(main())
