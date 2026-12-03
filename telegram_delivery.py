"""Forward a reviewed plan of original RT Telegram posts to the verified chat."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = 147636
REPO = "davidguesa7/-rtnoticias"
BRANCH_REF = "refs/heads/prueba-reenvio-privado"
SOURCE = "rtnoticias"
BOT = "luisguesa7bot"
PLAN_FILE = "telegram-delivery/dispatch.json"
SKIPPABLE = {"ChatForwardsRestrictedError", "MessageIdInvalidError"}

def validate(p, today):
    keys = {"schema", "mode", "edition", "source", "after_id", "through_id", "groups"}
    if not isinstance(p, dict) or set(p) != keys or p["schema"] != 1 or p["source"] != SOURCE:
        raise ValueError("wrong manifest")
    try:
        mode = p["mode"]
        edition = p["edition"]
        after, through = p["after_id"], p["through_id"]
        groups = p["groups"]
        if mode not in {"dry_run", "live"}:
            raise ValueError("wrong mode")
        if edition != today or type(after) is not int or type(through) is not int or not BASE <= after <= through:
            raise ValueError("wrong date or bounds")
        if not isinstance(groups, list) or len(groups) > 500:
            raise ValueError("too many groups")
        used = set()
        for g in groups:
            if not isinstance(g, list) or not 1 <= len(g) <= 10:
                raise ValueError("bad group")
            if any(type(mid) is not int or not after < mid <= through or mid in used for mid in g):
                raise ValueError("out of range or duplicate source")
            if g != sorted(set(g)):
                raise ValueError("unsorted group")
            used.update(g)
        if groups != sorted(groups, key=lambda g: g[0]):
            raise ValueError("unsorted plan")
        return p
    except (KeyError, TypeError):
        raise ValueError("wrong manifest") from None

def delivery_key(token, cid, mid):
    v = hmac.new(token.encode(), f"rt-native-v1:{cid}:{mid}".encode(), hashlib.sha256).digest()
    return (int.from_bytes(v[:8], "big") & ((1 << 63) - 1)) or 1

def log(status, ids=()):
    print(status + (" " + ",".join(map(str, ids)) if ids else ""), flush=True)

async def worker(p):
    from telethon import TelegramClient, functions, types
    from telethon.errors import RPCError, FloodWaitError
    from telethon.sessions import MemorySession
    token, app_id, app_hash, private_id = (os.getenv(k, "") for k in ("RT_BOT_TOKEN", "TG_API_ID", "TG_API_HASH", "RT_PRIVATE_CHAT_ID"))
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not app_id.isdigit() or not app_hash or not re.fullmatch(r"[1-9][0-9]*", private_id):
        log("RT_BLOCKED_CREDENTIALS")
        return 2
    cid = int(private_id)
    client = TelegramClient(MemorySession(), int(app_id), app_hash, connection_retries=1, request_retries=2, flood_sleep_threshold=0, receive_updates=False, timeout=12)
    phase = "AUTH"
    try:
        await asyncio.wait_for(client.start(bot_token=token), 45)
        me = await client.get_me()
        if not me.bot or (me.username or "").lower() != BOT:
            log("RT_BLOCKED_BOT")
            return 2
        phase = "DESTINATION"
        users = await client(functions.users.GetUsersRequest([types.InputUser(cid, 0)]))
        user = next((u for u in users if isinstance(u, types.User) and u.id == cid and not u.bot and not u.deleted), None)
        if user is None:
            log("RT_BLOCKED_DESTINATION")
            return 2
        dest = types.InputPeerUser(cid, user.access_hash or 0)
        phase = "SOURCE"
        source_data = await client(functions.contacts.ResolveUsernameRequest(username=SOURCE))
        source = next((c for c in source_data.chats if isinstance(c, types.Channel) and (c.username or "").lower() == SOURCE), None)
        if source is None or source.noforwards or source.restricted:
            log("RT_BLOCKED_SOURCE")
            return 2
        channel = types.InputChannel(source.id, source.access_hash)
        peer = types.InputPeerChannel(source.id, source.access_hash)
        if p["mode"] == "dry_run":
            log("RT_DRY_RUN_VERIFIED")
            return 0
        for group in p["groups"]:
            phase = "READ"
            result = await asyncio.wait_for(client(functions.channels.GetMessagesRequest(channel, [types.InputMessageID(i) for i in group])), 40)
            found = {m.id: m for m in result.messages if isinstance(m, types.Message) and not m.noforwards and not getattr(m, "restriction_reason", None)}
            flags = {getattr(m, "grouped_id", None) for m in found.values()}
            if set(found) != set(group):
                log("RT_SKIP_UNAVAILABLE", group)
                continue
            if (len(group) == 1 and flags != {None}) or (len(group) > 1 and (len(flags) != 1 or None in flags)):
                log("RT_SKIP_ALBUM_MISMATCH", group)
                continue
            phase = "SEND"
            request = functions.messages.ForwardMessagesRequest(from_peer=peer, id=group, random_id=[delivery_key(token, cid, i) for i in group], to_peer=dest, drop_author=False, drop_media_captions=False)
            log("RT_ATTEMPT", group)
            try:
                out = await asyncio.wait_for(client(request), 45)
            except FloodWaitError as exc:
                if exc.seconds > 35:
                    log("RT_STOP_RATE_LIMIT", group)
                    return 3
                await asyncio.sleep(exc.seconds + 1)
                out = await asyncio.wait_for(client(request), 45)
            except RPCError as exc:
                if type(exc).__name__ in SKIPPABLE:
                    log("RT_SKIP_SERVER_REFUSAL", group)
                    continue
                raise
            verified = set()
            delivered_group_ids = set()
            for item in getattr(out, "updates", []):
                m = getattr(item, "message", None)
                f = getattr(m, "fwd_from", None)
                if isinstance(m, types.Message) and isinstance(m.peer_id, types.PeerUser) and m.peer_id.user_id == cid and isinstance(getattr(f, "from_id", None), types.PeerChannel) and f.from_id.channel_id == source.id and f.channel_post in group:
                    verified.add(f.channel_post)
                    delivered_group_ids.add(m.grouped_id)
            if verified != set(group) or (len(group) > 1 and (len(delivered_group_ids) != 1 or None in delivered_group_ids)):
                log("RT_STOP_UNCERTAIN_NO_RETRY", group)
                return 4
            log("RT_FORWARDED", group)
            await asyncio.sleep(1.2)
        log("RT_RUN_COMPLETE")
        return 0
    except Exception as exc:
        log("RT_ERROR_" + phase + "_" + type(exc).__name__)
        return 4 if phase == "SEND" else 2
    finally:
        await client.disconnect()

def selftest():
    date = "2026-12-04"
    p = dict(schema=1, mode="live", edition=date, source=SOURCE, after_id=BASE, through_id=BASE+8, groups=[[BASE+1], [BASE+2, BASE+3]])
    assert validate(p, date) == p
    for bad in ([[BASE]], [[BASE+1],[BASE+1]], [[BASE+10]], [[BASE+2,BASE+1]], [[True]], [[BASE+3],[BASE+1]]):
        try:
            validate({**p, "groups": bad}, date)
        except ValueError:
            pass
        else:
            raise AssertionError("invalid manifest accepted")
    assert delivery_key("mock", 121, BASE+1) == delivery_key("mock", 121, BASE+1)
    assert delivery_key("mock", 121, BASE+1) != delivery_key("mock", 121, BASE+2)
    log("RT_SELFTEST_PASSED")

if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        raise SystemExit(0)
    if (os.getenv("GITHUB_REPOSITORY") != REPO or os.getenv("GITHUB_REF") != BRANCH_REF or os.getenv("GITHUB_EVENT_NAME") != "push" or os.getenv("GITHUB_RUN_ATTEMPT") != "1"):
        log("RT_BLOCKED_CONTEXT")
        raise SystemExit(2)
    today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    try:
        p = validate(json.loads(Path(PLAN_FILE).read_text()), today)
    except (ValueError, OSError):
        log("RT_BLOCKED_MANIFEST")
        raise SystemExit(2)
    raise SystemExit(asyncio.run(worker(p)))
