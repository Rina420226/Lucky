"""Signed, expiring stream links.

A link is valid only if its signature was produced by this bot with STREAM_SECRET,
so ids can no longer be guessed from the (public) file_unique_id.
"""
import hashlib
import hmac
import time
from typing import Optional

from info import STREAM_SECRET, STREAM_LINK_TTL

_KEY = STREAM_SECRET.encode()


def _sig(msg_id: int, exp: int) -> str:
    digest = hmac.new(_KEY, f"{int(msg_id)}:{int(exp)}".encode(), hashlib.sha256).hexdigest()
    return digest[:24]


def make_stream_query(msg_id: int) -> str:
    """Return the query string (without '?') to append to a stream/download URL."""
    exp = int(time.time()) + STREAM_LINK_TTL if STREAM_LINK_TTL > 0 else 0
    return f"hash={_sig(msg_id, exp)}&exp={exp}"


def verify_stream_query(msg_id: int, sig: Optional[str], exp: Optional[str]) -> bool:
    try:
        exp_i = int(exp or 0)
    except (TypeError, ValueError):
        return False
    if not sig or exp_i < 0:
        return False
    if exp_i and exp_i < time.time():
        return False
    return hmac.compare_digest(sig, _sig(msg_id, exp_i))
