import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

CHANNEL = "rtnoticias"


def serialize(message):
    # Do not normalize or truncate text: the editor deduplicates later.
    return {
        "id": message.id,
        "published_at": message.date.astimezone(timezone.utc).isoformat(),
        "edited_at": message.edit_date.astimezone(timezone.utc).isoformat() if message.edit_date else None,
        "text": message.raw_text or "",
        "url": f"https://t.me/{CHANNEL}/{message.id}",
        "media_type": type(message.media).__name__ if message.media else None,
        "grouped_id": str(message.grouped_id) if message.grouped_id else None,
        "embedded_urls": [
            {"url": entity.url, "offset_utf16": entity.offset, "length_utf16": entity.length}
            for entity in (message.entities or []) if getattr(entity, "url", None)
        ],
    }


async def collect(after_id, limit):
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    api_id, api_hash, session = (os.environ.get(key) for key in ("TG_API_ID", "TG_API_HASH", "TG_SESSION"))
    if not (api_id and api_hash and session):
        raise RuntimeError("Missing configured Telegram credentials")
    client = TelegramClient(StringSession(session), int(api_id), api_hash, flood_sleep_threshold=20)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise RuntimeError("Configured Telegram session is not authorized")
        entity = await client.get_entity(CHANNEL)
        batch = [
            serialize(message)
            async for message in client.iter_messages(entity, min_id=after_id, limit=limit + 1, reverse=True)
        ]
    finally:
        await client.disconnect()
    return batch


def make_export(records, after_id, limit):
    unique = {record["id"]: record for record in records if record["id"] > after_id}
    selected = sorted(unique.values(), key=lambda record: record["id"])
    return {
        "schema": 1, "channel": CHANNEL,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "after_id": after_id,
        "has_more": len(selected) > limit,
        "posts": selected[:limit],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--after-id", required=True, type=int)
    parser.add_argument("--limit", default=500, type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--metadata", type=Path)
    args = parser.parse_args()
    if args.after_id < 1 or not (1 <= args.limit <= 500):
        parser.error("Use a positive cursor and a limit from 1 to 500")
    try:
        records = asyncio.run(collect(args.after_id, args.limit))
    except Exception as error:
        print(f"Telegram export failed: {type(error).__name__}", file=sys.stderr)
        raise SystemExit(1)
    result = make_export(records, args.after_id, args.limit)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, ensure_ascii=False, separators=(",", ":"))
    if args.metadata:
        posts = result["posts"]
        metadata = {
            "schema": result["schema"],
            "channel": result["channel"],
            "collected_at": result["collected_at"],
            "after_id": result["after_id"],
            "last_id": posts[-1]["id"] if posts else result["after_id"],
            "count": len(posts),
            "media_only": sum(not post["text"] for post in posts),
            "has_more": result["has_more"],
        }
        with args.metadata.open("x", encoding="utf-8") as output:
            json.dump(metadata, output, ensure_ascii=False, separators=(",", ":"))
    print(f"Exported {len(result['posts'])} post records; more pending: {result['has_more']}. Cursor untouched.")


if __name__ == "__main__":
    main()
