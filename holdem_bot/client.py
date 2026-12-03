"""WebSocket client.  The only module that talks JSON to the server."""

import asyncio
import json
import time

import websockets

from .state import parse_state
from .strategy import Brain, Config, Decision
from .tracker import Tracker


def action_message(decision):
    out = {"type": "action", "action": decision.action}
    if decision.action == "raise":
        out["amount"] = int(decision.amount)
    return out


class Bot:
    """Protocol-independent core: feed payloads, get actions back.

    Keeping this separate from the socket loop lets the simulator and the
    tests drive exactly the same code that runs in the tournament.
    """

    def __init__(self, player_id, config=None, verbose=False, log=print):
        self.player_id = player_id
        self.tracker = Tracker(player_id)
        self.brain = Brain(config or Config())
        self.verbose = verbose
        self.log = log
        self._acted_sig = None

    def turn_signature(self, raw):
        me = next((p for p in raw.get("players", []) if p["id"] == self.player_id), {})
        return (raw.get("hand_number"), raw.get("phase"), raw.get("current_bet"),
                raw.get("pot"), me.get("bet"), me.get("stack"))

    def on_state(self, raw):
        """Returns a Decision if we should act on this payload, else None."""
        self.tracker.observe(raw)
        if raw.get("current_turn") != self.player_id:
            return None
        sig = self.turn_signature(raw)
        if sig == self._acted_sig:          # duplicate broadcast of a turn we answered
            return None
        st = parse_state(raw, self.player_id)
        if st is None or st.me_folded or st.me_all_in or st.hole is None:
            return None

        t0 = time.monotonic()
        try:
            d = self.brain.decide(st, self.tracker)
        except Exception as e:              # never time out because of a bug
            d = Decision("check" if st.to_call == 0 else "fold", 0, None, f"error {e!r}")
        self._acted_sig = sig
        if self.verbose:
            eq = "  -  " if d.equity is None else f"{d.equity:.3f}"
            self.log(f"[{self.player_id}] H{st.hand_number} {st.phase:<7} eq={eq} "
                     f"call={st.to_call} pot={st.pot} stack={st.me_stack} "
                     f"-> {d.action} {d.amount or ''} | {d.note} "
                     f"({time.monotonic() - t0:.2f}s)")
        return d

    def on_rejected(self, raw_state):
        """Server refused our action: allow a retry with a guaranteed-legal move."""
        self._acted_sig = None
        st = parse_state(raw_state, self.player_id) if raw_state else None
        if st is None:
            return None
        self._acted_sig = self.turn_signature(raw_state)
        return Decision("check" if st.to_call == 0 else "fold", 0, None, "fallback after reject")


async def run_bot(player_id, url, name=None, verbose=True, config=None, reconnect=True):
    bot = Bot(player_id, config=config, verbose=verbose)
    backoff = 1.0
    while True:
        try:
            async with websockets.connect(url, ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"type": "join", "player_id": player_id,
                                          "name": name or player_id}))
                backoff = 1.0
                last_state = None
                async for raw in ws:
                    msg = json.loads(raw)
                    mtype = msg.get("type")
                    if mtype == "state":
                        last_state = msg["payload"]
                        # Strategy work is CPU-bound; run it off the event loop so
                        # pings keep flowing while we think.
                        d = await asyncio.to_thread(bot.on_state, last_state)
                        if d is not None:
                            await ws.send(json.dumps(action_message(d)))
                        if last_state.get("match_complete") and verbose:
                            me = next((p for p in last_state["players"]
                                       if p["id"] == player_id), {})
                            print(f"[{player_id}] match complete, stack={me.get('stack')}",
                                  flush=True)
                    elif mtype == "action_result":
                        if not msg.get("payload", {}).get("ok", True):
                            print(f"[{player_id}] rejected: {msg['payload'].get('error')}",
                                  flush=True)
                            d = bot.on_rejected(last_state)
                            if d is not None and last_state.get("current_turn") == player_id:
                                await ws.send(json.dumps(action_message(d)))
                    elif mtype == "error":
                        print(f"[{player_id}] server error: {msg.get('message')}", flush=True)
        except (OSError, websockets.ConnectionClosed) as e:
            if not reconnect:
                raise
            print(f"[{player_id}] connection lost ({e!r}); retrying in {backoff:.0f}s",
                  flush=True)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 15)
