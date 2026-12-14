"""Copy just the native position and layer tokens of reviewed reference fields."""

import re

TOKEN = re.compile(rb'"(?:[^"\\]|\\.)*"|[()]|[^\s()"]+')


def references(data):
    """Index only direct footprint properties by UUID. Do not rewrite other syntax."""
    stack, found = [], {}
    for m in TOKEN.finditer(data):
        symbol = m.group()
        if symbol == b"(":
            stack.append((m.start(), [], {}))
        elif symbol == b")":
            if not stack:
                raise ValueError("Unbalanced board")
            start, atoms, children = stack.pop()
            if not stack or not atoms:
                continue
            _, parent, parts = stack[-1]
            if parent[:2] == [b"property", b'"Reference"'] and atoms[0] in (b"uuid", b"at", b"layer"):
                if atoms[0] in parts:
                    raise ValueError("Duplicate reference attribute")
                parts[atoms[0]] = (start, m.end(), atoms)
            if parent[:1] == [b"footprint"] and atoms[:2] == [b"property", b'"Reference"']:
                uid = children[b"uuid"][2][1].strip(b'"').decode()
                if uid in found:
                    raise ValueError("Duplicate reference UUID")
                found[uid] = children
        elif stack and len(stack[-1][1]) < 3:
            stack[-1][1].append(symbol)
    if stack:
        raise ValueError("Unbalanced board")
    return found


def patch(original, native, changes):
    old, new = references(original), references(native)
    if old.keys() != new.keys():
        raise ValueError("Reference identity changed during native serialization")
    replacements = []
    for uid, move_to_fab in changes.items():
        for key in [b"at", b"layer"] if move_to_fab else [b"at"]:
            i, j, _ = old[uid][key]
            a, b, _ = new[uid][key]
            replacements.append((i, j, native[a:b]))
    result, start = [], 0
    for i, j, token in sorted(replacements):
        if i < start:
            raise ValueError("Overlapping replacement ranges")
        result.extend([original[start:i], token])
        start = j
    result.append(original[start:])
    return b"".join(result)
