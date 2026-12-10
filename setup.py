#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成登录口令哈希，写入 .env（或打印到终端）。"""
import base64
import getpass
import hashlib
import os
import secrets
import sys

ITERS = 220000


def make(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERS)
    return "pbkdf2$%d$%s$%s" % (
        ITERS,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def main() -> None:
    if len(sys.argv) > 1:
        password = sys.argv[1]
    else:
        password = getpass.getpass("设置登录口令: ")
        if password != getpass.getpass("再输一次: "):
            print("两次输入不一致")
            sys.exit(1)
    if len(password) < 8:
        print("口令至少 8 位")
        sys.exit(1)

    hashed = make(password)
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    line = "CG_PASSWORD_HASH=%s\n" % hashed
    with open(env_path, "a", encoding="utf-8") as f:
        f.write(line)
    print("已写入 .env：")
    print(line.strip())


if __name__ == "__main__":
    main()
