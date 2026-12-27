"""Writes worker/rules.json from the Python lists, so both robots always follow the same rules."""
import json
from pathlib import Path

import classify as c

HERE = Path(__file__).parent
W = r"\p{L}\p{N}_"


def js(p):
    """JavaScript only knows English letters in \\b and \\w, so these are spelled out."""
    out, i, inside = "", 0, False
    s = p.pattern
    while i < len(s):
        two = s[i:i + 2]
        if two == r"\b":
            out += f"(?:(?<=[{W}])(?![{W}])|(?<![{W}])(?=[{W}]))"
        elif two == r"\w":
            out += W if inside else f"[{W}]"
        elif s[i] == "\\":
            out += two
        else:
            inside = s[i] == "[" or (inside and s[i] != "]")
            out += s[i]
            i -= 1
        i += 2
    return out


def write():
    names = ("SPAM", "CARE", "COMPLAINT", "ASK", "TIME", "ADDRESS", "PRAISE", "SAD", "GOOD")
    (HERE / "worker" / "rules.json").write_text(json.dumps({
        "re": {n: js(getattr(c, n)) for n in names}, "names": c.NAMES, "joined": c.JOINED, "timesKnown": c.TIMES_KNOWN,
        "replies": c.REPLIES, "info": c.INFO, "version": c.CFG["graph_version"]}, ensure_ascii=False), "utf-8")


if __name__ == "__main__":
    write()
