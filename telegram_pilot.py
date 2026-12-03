"""Pilot: forward one pre-reviewed source message to a verified private chat."""
import json
import os
import re
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

CHANNEL = "@rtnoticias"
EXPECTED_BOT = "luisguesa7bot"
SAMPLE_ID = 147526

class BotError(Exception):
    pass

def call(token, method, body=None):
    try:
        req = Request("https://api.telegram.org/bot" + token + "/" + method,
                      json.dumps(body or {}).encode(),
                      {"Content-Type": "application/json"}, method="POST")
        with urlopen(req, timeout=20) as response:
            data = json.load(response)
    except HTTPError as error:
        try:
            reply = json.load(error)
        except (OSError, ValueError):
            reply = {}
        desc = str(reply.get("description", "")).lower()
        if method == "forwardMessage" and error.code == 400 and any(
            item in desc for item in ("can't be forwarded", "cannot be forwarded", "message to forward not found")
        ):
            return None
        raise BotError(f"Telegram returned HTTP {error.code}; no automatic retry.") from None
    except (OSError, ValueError):
        raise BotError("Telegram result uncertain; check chat before retrying.") from None
    if not isinstance(data, dict) or data.get("ok") is not True:
        raise BotError("Unexpected Telegram response.")
    return data.get("result")

def run(token, chat, api=None):
    call_api = api or (lambda method, data=None: call(token, method, data))
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"[1-9][0-9]*", chat):
        raise BotError("Missing bot credential or verified private chat ID.")
    bot = call_api("getMe")
    if bot.get("is_bot") is not True or bot.get("username", "").lower() != EXPECTED_BOT:
        raise BotError("The credential belongs to a different bot.")
    dest = call_api("getChat", {"chat_id": int(chat)})
    if dest.get("type") != "private" or dest.get("id") != int(chat):
        raise BotError("Destination is not the authorized private chat.")
    msg = call_api("forwardMessage", {"chat_id": int(chat), "from_chat_id": CHANNEL, "message_id": SAMPLE_ID})
    if msg is None:
        return "skipped"
    o = msg.get("forward_origin", {})
    if (msg.get("chat", {}).get("id") != int(chat) or o.get("type") != "channel" or
        o.get("message_id") != SAMPLE_ID or o.get("chat", {}).get("username", "").lower() != CHANNEL[1:] or
        type(msg.get("message_id")) is not int):
        raise BotError("Forward receipt could not be verified; check destination before retrying.")
    return "confirmed"

if __name__ == "__main__":
    try:
        outcome = run(os.environ.get("RT_BOT_TOKEN", ""), os.environ.get("RT_PRIVATE_CHAT_ID", ""))
    except (BotError, KeyError, AttributeError, TypeError) as error:
        print(str(error) if isinstance(error, BotError) else "Unexpected Telegram response.", file=sys.stderr)
        raise SystemExit(1)
    print("Native forward confirmed." if outcome == "confirmed" else "Source unavailable for forwarding; skipped.")
    raise SystemExit(0 if outcome == "confirmed" else 2)
