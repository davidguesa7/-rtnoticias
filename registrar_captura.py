"""Advance the cursor only after GitHub confirms upload of the encrypted artifact."""
import json
import os
import re
import sys
from pathlib import Path


def register(metadata_path, cursor_path, index_path, env):
    meta = json.loads(metadata_path.read_text(encoding="utf-8"))
    keys = {"schema", "channel", "collected_at", "after_id", "last_id", "count", "media_only", "has_more"}
    if set(meta) != keys or meta["schema"] != 1 or meta["channel"] != "rtnoticias":
        raise ValueError("Unexpected capture metadata")
    current = int(cursor_path.read_text(encoding="utf-8").strip())
    if meta["after_id"] != current or not (0 <= meta["media_only"] <= meta["count"] <= 500):
        raise ValueError("Capture does not match the current cursor")
    if (meta["count"] == 0 and meta["last_id"] != current) or (meta["count"] > 0 and meta["last_id"] <= current):
        raise ValueError("Unexpected ending cursor")
    digest = env["ARTIFACT_DIGEST"].removeprefix("sha256:")
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Missing or invalid uploaded artifact digest")
    artifact_id, run_id, run_attempt = (int(env[key]) for key in ("ARTIFACT_ID", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT"))
    if min(artifact_id, run_id, run_attempt) < 1:
        raise ValueError("Missing upload receipt")
    meta.update(artifact_id=artifact_id, run_id=run_id, run_attempt=run_attempt, artifact_sha256=digest)
    existing = index_path.read_text(encoding="utf-8") if index_path.exists() else ""
    if existing and not existing.endswith("\n"):
        raise ValueError("Capture index is incomplete")
    if any(row["artifact_id"] == artifact_id for row in map(json.loads, existing.splitlines())):
        raise ValueError("Capture already registered")
    with index_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(meta, ensure_ascii=False, separators=(",", ":")) + "\n")
    cursor_path.write_text(str(meta["last_id"]) + "\n", encoding="utf-8")


if __name__ == "__main__":
    register(Path(sys.argv[1]), Path("ultimo_id.txt"), Path("capturas_lag.jsonl"), os.environ)
