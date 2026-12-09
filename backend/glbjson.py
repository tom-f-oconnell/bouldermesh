"""Reading a GLB's JSON chunk without its buffers' bytes, where they're in it.

OpenMVS develop's TextureMesh (tinygltf) writes a GLB's first buffer to its BIN chunk and every other one into its JSON,
as a base64 data URI: Vanishing Point Boulder's (28M faces, 105 primitives) had 923 MB of JSON, which json.loads()
turned into several GB, and the 3.7 GB server was killed at every start for it (Dec 8, 2026). load() reads a big
chunk in pieces, leaving those URIs' data out, so what's asked of the JSON alone (its accessors' counts and bounds,
its images) can be: the buffers so left out have "uri": STRIPPED. pipeline.plain_glb() puts them in the BIN chunk on
the machine that made the GLB.
"""
from __future__ import annotations

import json
import re

WHOLE_MOST = 16 * 2**20      # bytes of JSON read whole; past this, data URIs are left out (load())
STRIPPED = "data:,left-out"  # a buffer's uri whose data load() left out
_PIECE = 8 * 2**20
_START = re.compile(rb'"data:[^",]*;base64,')


def load(f, n: int) -> dict:
    """The JSON of n bytes at f's place (a file object), read whole if it's at most WHOLE_MOST; else in pieces, any
    base64 data URI's data left out (its uri made STRIPPED), so that what's kept is the JSON's small part alone."""
    if n <= WHOLE_MOST:
        return json.loads(f.read(n))
    out, left, carry, skipping = [], n, b"", False
    while left > 0 or carry:
        got = f.read(min(_PIECE, left)) if left > 0 else b""
        left -= len(got)
        buf = carry + got
        carry = b""
        i = 0
        while i < len(buf):
            if skipping:
                end = buf.find(b'"', i)
                if end < 0:
                    i = len(buf)
                    break
                skipping, i = False, end    # its closing quote kept
                continue
            m = _START.search(buf, i)
            if m is None:
                # a data URI's start may be cut by the piece's end: keep its last bytes for the next
                keep = min(len(buf) - i, 64) if left > 0 else 0
                out.append(buf[i:len(buf) - keep])
                carry = buf[len(buf) - keep:] if keep else b""
                i = len(buf)
                break
            out.append(buf[i:m.start()] + b'"' + STRIPPED.encode())
            skipping, i = True, m.end()
        if not got and not carry:
            break
    return json.loads(b"".join(out))


def stripped(j: dict) -> bool:
    """Whether load() left any buffer's data out of j."""
    return any(b.get("uri") == STRIPPED for b in j.get("buffers", []))
