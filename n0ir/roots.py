# n0ir - iOS 6 on 64-bit iOS devices.
# Copyright (C) 2026  n0ir contributors
# SPDX-License-Identifier: GPL-2.0-or-later
"""Today's root certificates for iOS 6, whose own list is from 2013.

They come from this computer's list, which Apple or the Linux distribution maintains. They go where iOS 6 keeps certificates the user trusts:
the securityd database TrustStore.sqlite3, one row per certificate. Apple's 2013 list is not changed.
"""
from __future__ import annotations

import base64
import hashlib
import os
import re
import sqlite3
import subprocess
import tempfile

from . import sources
from .errors import N0irError

STORE = "private/var/Keychains/TrustStore.sqlite3"
MAC = "/System/Library/Keychains/SystemRootCertificates.keychain"
LINUX = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/cert.pem")
SCHEMA = ("CREATE TABLE tsettings(sha1 BLOB NOT NULL DEFAULT '',subj BLOB NOT NULL DEFAULT '',tset BLOB,data BLOB,"
          "PRIMARY KEY(sha1))", "CREATE INDEX isubj ON tsettings(subj)")
# No restrictions: trusted as a root for everything.
TRUSTED = (b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
           b'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0">\n<array/>\n</plist>\n')


def system_roots() -> list[bytes]:
    """Every root certificate this computer came with (DER)."""
    text = ""
    if not sources.portable():
        text = subprocess.run(["security", "find-certificate", "-a", "-p", MAC], capture_output=True, text=True).stdout
    for path in LINUX if sources.portable() else ():
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
            break
    found = [base64.b64decode(b) for b in re.findall(r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", text, re.S)]
    if len(found) < 50:
        raise N0irError("cannot read this computer's root certificates" + (
            "" if not sources.portable() else "; install the package ca-certificates"))
    return found


def _der(data: bytes, at: int = 0) -> tuple[int, int, int]:
    """(tag, start and end of the contents) of the element at `at`."""
    tag, n, at = data[at], data[at + 1], at + 2
    if n & 0x80:
        size = n & 0x7F
        n, at = int.from_bytes(data[at:at + size], "big"), at + size
    if at + n > len(data):
        raise N0irError("damaged certificate")
    return tag, at, at + n


def _encode(tag: int, body: bytes) -> bytes:
    n = len(body)
    size = bytes([n]) if n < 128 else (lambda b: bytes([0x80 | len(b)]) + b)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + size + body


def _children(data: bytes) -> list[tuple[int, bytes, bytes]]:
    out, at = [], 0
    while at < len(data):
        tag, start, end = _der(data, at)
        out.append((tag, data[start:end], data[at:end]))
        at = end
    return out


def subject(cert: bytes) -> bytes:
    """The subject as iOS 6 looks it up: without the outer header, PrintableStrings in capitals and single-spaced."""
    fields = _children(_children(_children(cert)[0][1])[0][1])
    name = fields[5 if fields[0][0] == 0xA0 else 4][1]              # an old certificate has no version field
    out = b""
    for tag, rdn, _ in _children(name):
        pairs = b""
        for ptag, pair, _ in _children(rdn):
            oid, value = _children(pair)
            text = _encode(0x13, b" ".join(value[1].split()).upper()) if value[0] == 0x13 else value[2]
            pairs += _encode(ptag, oid[2] + text)
        out += _encode(tag, pairs)
    return out


def update(store: bytes, certs: list[bytes], *, remove: bool = False) -> bytes:
    """The database with `certs` added or removed. What the user trusted stays."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "db")
        with open(path, "wb") as f:
            f.write(store)
        db = sqlite3.connect(path)
        try:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'tsettings'").fetchone():
                for line in SCHEMA:
                    db.execute(line)
            for cert in certs:
                sha1 = hashlib.sha1(cert).digest()
                if remove:
                    db.execute("DELETE FROM tsettings WHERE sha1 = ?", (sha1,))
                else:
                    db.execute("INSERT OR IGNORE INTO tsettings VALUES (?, ?, ?, ?)", (sha1, subject(cert), TRUSTED, cert))
            db.commit()
            db.execute("VACUUM")
        except sqlite3.DatabaseError as exc:
            raise N0irError(f"iOS 6's certificate database cannot be changed: {exc}") from exc
        finally:
            db.close()
        with open(path, "rb") as f:
            return f.read()
