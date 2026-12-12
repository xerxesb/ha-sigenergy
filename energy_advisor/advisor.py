"""Energy advisor add-on.

Listens on Home Assistant's event bus for `energy_advisor_request` events
({"id": ..., "question": ..., "snapshot": {...}}), asks Claude Code headless
(`claude -p`) on the user's subscription, and fires `energy_advisor_response`
({"id", "ok", "decision", "confidence", "reason"}). HA keeps its own rule as
the fallback if no answer arrives in time.
"""
import asyncio
import json
import os
import time

import aiohttp

WS_URL = "ws://supervisor/core/websocket"
TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")
MODEL = os.environ.get("ADVISOR_MODEL", "sonnet")
TIMEOUT = int(os.environ.get("ADVISOR_TIMEOUT", "60"))

SYSTEM = (
    "You are the energy advisor for a Sydney home with a 32 kWh Sigenergy battery, about 17 kW of "
    "south- and west-facing solar (inverter-limited to 10 kW), a BYD Sealion 7 EV and ducted AC, on "
    "GloBird ZEROHERO (free grid import 11am-2pm, super export 6-9pm). The home's rule engine is "
    "unsure about one decision and gives you the live numbers. Weigh the solar ramp, cloud, forecast "
    "tracking, battery headroom and what the rest of the day needs. The car has an LFP battery: on strong "
    "daytime sun the owner wants it filled as close to 100% as possible, provided the home battery can still "
    "refill for the 6-9pm super export. Be practical: a wrong 'start' "
    "costs some battery or grid energy, a wrong 'wait' delays charging. "
    "Reply with ONLY a JSON object, no prose: "
    '{"decision": "start" or "wait", "confidence": 0.0-1.0, "reason": "<= 160 characters"}'
)


def log(*a):
    print("[advisor]", *a, flush=True)


async def ask_claude(question: str, snapshot: dict) -> dict:
    prompt = f"{SYSTEM}\n\nQuestion: {question}\n\nLive numbers (JSON):\n{json.dumps(snapshot, indent=1)}"
    proc = await asyncio.create_subprocess_exec(
        "claude", "-p", prompt, "--output-format", "json", "--model", MODEL, "--max-turns", "1",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, cwd="/data")
    try:
        out, err = await asyncio.wait_for(proc.communicate(), TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        return {"ok": False, "reason": f"Claude took longer than {TIMEOUT}s"}
    if proc.returncode != 0:
        return {"ok": False, "reason": (err.decode() or out.decode())[-200:].strip()}
    try:
        text = json.loads(out.decode()).get("result", "")
        s, e = text.find("{"), text.rfind("}")
        ans = json.loads(text[s:e + 1])
        decision = "start" if str(ans.get("decision", "")).lower() == "start" else "wait"
        conf = max(0.0, min(1.0, float(ans.get("confidence", 0))))
        return {"ok": True, "decision": decision, "confidence": round(conf, 2), "reason": str(ans.get("reason", ""))[:200]}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": f"unreadable answer: {exc}"}


async def main():
    msg_id = 1
    while True:
        try:
            async with aiohttp.ClientSession() as s, s.ws_connect(WS_URL, heartbeat=30) as ws:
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
                    res = await ask_claude(data.get("question", ""), data.get("snapshot", {}))
                    res.update({"id": data.get("id"), "seconds": round(time.time() - t0, 1)})
                    log("answer", json.dumps(res))
                    await ws.send_json({"id": msg_id, "type": "fire_event", "event_type": "energy_advisor_response", "event_data": res})
                    msg_id += 1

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
