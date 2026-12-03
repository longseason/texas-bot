"""Connect the bot to the tournament server.

    python run_bot.py group-2 ws://SERVER:8000/ws --name "group-2"
"""

import argparse
import asyncio

from holdem_bot.client import run_bot


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("player_id")
    ap.add_argument("url", nargs="?", default="ws://localhost:8000/ws")
    ap.add_argument("--name", default=None, help="display name (defaults to player_id)")
    ap.add_argument("--quiet", action="store_true", help="don't print every decision")
    a = ap.parse_args()
    asyncio.run(run_bot(a.player_id, a.url, name=a.name, verbose=not a.quiet))


if __name__ == "__main__":
    main()
