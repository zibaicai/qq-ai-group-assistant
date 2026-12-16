"""云上备份：SQLite 在线备份 + 配置文件 + files 目录，保留 14 天。"""
from __future__ import annotations

import os
import sqlite3
import tarfile
import time

APP = "/opt/qq-assistant"
DEST = "/var/backups/qq-assistant"
KEEP_DAYS = 14


def main() -> None:
    os.makedirs(DEST, exist_ok=True)
    os.chmod(DEST, 0o700)
    ts = time.strftime("%Y%m%d-%H%M")

    db = os.path.join(APP, "data", "agent.db")
    if os.path.exists(db):
        src = sqlite3.connect(db)
        dst = sqlite3.connect(os.path.join(DEST, f"agent-{ts}.db"))
        with dst:
            src.backup(dst)
        dst.close()
        src.close()
        os.chmod(os.path.join(DEST, f"agent-{ts}.db"), 0o600)

    env = os.path.join(APP, ".env")
    if os.path.exists(env):
        target = os.path.join(DEST, f"env-{ts}")
        with open(env, "rb") as fin, open(target, "wb") as fout:
            fout.write(fin.read())
        os.chmod(target, 0o600)

    tgz = os.path.join(DEST, f"files-{ts}.tgz")
    with tarfile.open(tgz, "w:gz") as tar:
        for name in ("files", "data/features.json", "data/tools.json", "data/stickers"):
            path = os.path.join(APP, name)
            if os.path.exists(path):
                tar.add(path, arcname=name)
    os.chmod(tgz, 0o600)

    cutoff = time.time() - KEEP_DAYS * 86400
    removed = 0
    for name in os.listdir(DEST):
        path = os.path.join(DEST, name)
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < cutoff:
                os.remove(path)
                removed += 1
        except OSError:
            pass

    total = sum(os.path.getsize(os.path.join(DEST, n)) for n in os.listdir(DEST)
                if os.path.isfile(os.path.join(DEST, n)))
    print(f"backup ok: {ts} 清理 {removed} 个旧文件，当前 {total/1024:.0f} KB")


if __name__ == "__main__":
    main()
