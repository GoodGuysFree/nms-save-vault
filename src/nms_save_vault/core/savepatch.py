"""Format-preserving edits of a save's JSON text, each proven by a re-parse.

An editor never re-serialises a save: whatever the game wrote, and every key this core does
not know, stays byte for byte. An edit names a place by readable field names and array
indices (``("BaseContext", "PlayerStateData", "Units")``) and replaces, removes or inserts the
bytes of one value there; everything outside those bytes is untouched by construction.

:func:`apply` then parses the edited text and compares it with the original tree with exactly
the intended changes made to it in memory. Anything else - an edit that hit the wrong place,
broke the syntax, or changed more than it said - raises :class:`PatchRefused` and nothing is
returned. The text is the save's JSON without its NUL terminator (``savejson`` decodes it).

Values are JSON text (``raw``): an edit copying something from another save passes that
save's own bytes (:func:`value_bytes` of a span), so it arrives exactly as the game wrote it;
:func:`dumps` turns a Python value into compact JSON for new values.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Any, Union

from .hashname import key
from .savejson import _BAD_ESCAPE, _ESCAPED

Step = Union[str, int]          # a readable field name, or an array index
Where = Sequence[Step]

_TOKEN = re.compile(rb'["{}\[\]]')
_STRING_END = re.compile(rb'["\\]')
_SCALAR_END = re.compile(rb"[,}\]\s]")
_WS = b" \t\r\n"


class PatchRefused(ValueError):
    """An edit that cannot be made exactly, or whose result is not what it said."""


# --- the edits ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Replace:
    """The value at ``where`` becomes ``raw``."""

    where: Where
    raw: bytes


@dataclass(frozen=True)
class Remove:
    """The array element or object member at ``where`` goes, with its separator."""

    where: Where


@dataclass(frozen=True)
class Insert:
    """``raw`` becomes element ``index`` of the array at ``where`` (``index`` = its length:
    appended)."""

    where: Where
    index: int
    raw: bytes


@dataclass(frozen=True)
class AddMember:
    """The object at ``where`` gains member ``name`` (a readable field name) = ``raw``; it
    must not have it yet."""

    where: Where
    name: str
    raw: bytes


Edit = Union[Replace, Remove, Insert, AddMember]
_EDITS = (Replace, Remove, Insert, AddMember)


class Steps(tuple):
    """Batches of edits made one after another: an app that held several changes to a save
    before writing them writes them as one. Each batch names its places in the text the
    batches before it left, and each is proven as :func:`apply` proves one batch."""

    def __new__(cls, batches: Iterable[Iterable[Edit]] = ()) -> Steps:
        if isinstance(batches, _EDITS):
            raise TypeError("Steps takes batches of edits, not one edit")
        out = tuple(tuple(batch) for batch in batches)
        if not all(isinstance(e, _EDITS) for batch in out for e in batch):
            raise TypeError("each step is a sequence of edits")
        return super().__new__(cls, out)


def as_steps(edits: Iterable[Edit] | Steps) -> Steps:
    """``edits`` as steps: themselves, or one batch."""
    return edits if isinstance(edits, Steps) else Steps([edits])


def apply_steps(body: bytes, steps: Steps) -> bytes:
    """``body`` with each batch of ``steps`` made in turn (:func:`apply`, proven each)."""
    for batch in steps:
        body = apply(body, batch)
    return body


def dumps(value: Any) -> bytes:
    """A Python value as compact JSON text, the way the game writes JSON (UTF-8, no spaces).
    Text read from a save keeps its undecodable bytes (``surrogateescape``) and gets them back.
    An object's member names are written as given: the save's own keys (a subtree read from a
    save); for an object given by readable field names use :func:`dumps_named`. Raises
    :class:`PatchRefused` for what JSON cannot hold (NaN, infinity, text that is not
    text: a lone surrogate)."""
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                          allow_nan=False).encode("utf-8", "surrogateescape")
    except ValueError as exc:            # UnicodeEncodeError is one too
        raise PatchRefused(f"a value JSON cannot hold: {exc}") from None


def dumps_named(value: Any) -> bytes:
    """:func:`dumps` of ``value`` given with readable field names (``{"Amount": 5}``), each
    hashed to the key the save holds it by: a new object for :class:`Insert` or
    :class:`AddMember`, written without the app knowing the save's keys. Raises
    :class:`PatchRefused` for a name that cannot be a field name."""
    def keyed(node: Any) -> Any:
        if isinstance(node, dict):
            return {_k(k): keyed(v) for k, v in node.items()}     # _k refuses non-text
        if isinstance(node, (list, tuple)):
            return [keyed(v) for v in node]
        if node is None or isinstance(node, (str, int, float, bool)):
            return node
        raise PatchRefused(f"a {type(node).__name__} cannot be written into a save")
    return dumps(keyed(value))


_FIELD_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*")


def _k(name: str) -> str:
    if not isinstance(name, str) or not _FIELD_NAME.fullmatch(name):
        raise PatchRefused(f"{str(name)[:40]!r} is not a field name")
    try:
        return key(name)
    except ValueError:
        raise PatchRefused(f"{name[:40]!r} is not a field name") from None


# --- finding bytes -------------------------------------------------------------------------


def _ws(body: bytes, p: int) -> int:
    n = len(body)
    while p < n and body[p] in _WS:
        p += 1
    return p


def _string_end(body: bytes, p: int) -> int:
    """``p`` at an opening quote: the index after the closing quote."""
    p += 1
    while True:
        m = _STRING_END.search(body, p)
        if m is None:
            raise PatchRefused("an unterminated string in the save JSON")
        if body[m.start()] == 0x5C:
            p = m.start() + 2
            continue
        return m.start() + 1


#: The JSON reader's own scanner, in C: a container's end found at C speed.
_SKIP = json.JSONDecoder(strict=False)
#: The body last scanned and the same bytes as text, one character per byte (latin-1), so
#: an offset in one is the same offset in the other. One pair at a time, replaced whole.
_VIEW: tuple[bytes, str] | None = None


def _latin1(body: bytes) -> str:
    global _VIEW
    view = _VIEW
    if view is None or view[0] is not body:
        view = (body, body.decode("latin-1"))
        _VIEW = view
    return view[1]


def _value_end(body: bytes, p: int) -> int:
    """``p`` at a value's first byte: the index after its last. An object or an array is
    skipped by the JSON reader's C scanner over the bytes read one character each, which
    lands where the byte-by-byte scan does (:func:`_scan_end`) on any text it reads; what it
    will not read (a bad escape the game wrote, nesting too deep) is scanned byte by byte."""
    if body[p] in b"{[":
        try:
            return _SKIP.raw_decode(_latin1(body), p)[1]
        except (ValueError, RecursionError):
            pass
    return _scan_end(body, p)


def _scan_end(body: bytes, p: int) -> int:
    """``p`` at a value's first byte: the index after its last, found byte by byte."""
    c = body[p]
    if c == 0x22:
        return _string_end(body, p)
    if c in b"{[":
        depth = 0
        while True:
            m = _TOKEN.search(body, p)
            if m is None:
                raise PatchRefused("unbalanced save JSON")
            q, t = m.start(), body[m.start()]
            if t == 0x22:
                p = _string_end(body, q)
                continue
            depth += 1 if t in b"{[" else -1
            if depth == 0:
                return q + 1
            p = q + 1
    m = _SCALAR_END.search(body, p)
    return len(body) if m is None else m.start()


@dataclass(frozen=True)
class _Container:
    open_: int                          # the index after '{' or '['
    close: int                          # the index of '}' or ']'
    items: tuple[tuple[int, int, int], ...]   # (item start, value start, value end)
    keys: tuple[str | None, ...]        # an object's obfuscated keys; None for an array


def _container(body: bytes, p: int, cache: dict | None = None) -> _Container:
    """The object or array starting at ``p``. ``cache``: containers already read in this pass,
    by offset, so many edits do not read the same big containers again and again."""
    if cache is not None and p in cache:
        return cache[p]
    box = _read_container(body, p)
    if cache is not None:
        cache[p] = box
    return box


def _read_container(body: bytes, p: int) -> _Container:
    c = body[p]
    if c not in b"{[":
        raise PatchRefused("expected an object or an array in the save JSON")
    is_obj = c == 0x7B
    end_char = 0x7D if is_obj else 0x5D
    q = _ws(body, p + 1)
    items, keys = [], []
    while body[q] != end_char:
        start = q
        name = None
        if is_obj:
            k_end = _string_end(body, q)
            try:
                name = json.loads(body[q:k_end].decode("utf-8", errors="surrogateescape"),
                                  strict=False)
            except ValueError:
                raise PatchRefused("a field name in the save JSON cannot be read") from None
            q = _ws(body, k_end)
            if body[q] != 0x3A:
                raise PatchRefused("expected ':' in the save JSON")
            q = _ws(body, q + 1)
        v_end = _value_end(body, q)
        items.append((start, q, v_end))
        keys.append(name)
        q = _ws(body, v_end)
        if body[q] == 0x2C:
            q = _ws(body, q + 1)
        elif body[q] != end_char:
            raise PatchRefused("expected ',' in the save JSON")
    return _Container(p + 1, q, tuple(items), tuple(keys))


def _step_kind(body: bytes, start: int, step: Any) -> bool:
    """Whether ``step`` names a field (else an index), refused when it does not fit here."""
    if body[start] not in b"{[":
        raise PatchRefused("expected an object or an array in the save JSON")
    if isinstance(step, bool) or not isinstance(step, (str, int)):
        raise PatchRefused(f"a place is named by field names and indices, not {step!r}")
    if isinstance(step, str):
        if body[start] != 0x7B:
            raise PatchRefused(f"{step!r}: not an object here")
        return True
    if body[start] != 0x5B:
        raise PatchRefused(f"[{step}]: not an array here")
    return False


def _member(body: bytes, q: int) -> tuple[str, int]:
    """``q`` at an object member's name: (the name, where its value begins)."""
    k_end = _string_end(body, q)
    try:
        name = json.loads(body[q:k_end].decode("utf-8", errors="surrogateescape"), strict=False)
    except ValueError:
        raise PatchRefused("a field name in the save JSON cannot be read") from None
    q = _ws(body, k_end)
    if body[q] != 0x3A:
        raise PatchRefused("expected ':' in the save JSON")
    return name, _ws(body, q + 1)


def _once_on_the_way(body: bytes, where: Where, end: int, cache: dict | None = None) -> None:
    """Refuse when a field on the way to the value at ``where`` (which ends at ``end``) is in
    its object twice: :func:`_child` finds the first, the JSON reader shows the last (review
    R32a-1; the first patcher refused such a save as it read it whole). The way there was
    read up to each step; what follows it, to the end of the save, is read once here at C speed."""
    starts = [_ws(body, 0)]
    for step in where:
        starts.append(_child(body, starts[-1], step, cache))
    for depth in range(len(where), 0, -1):
        holder, step = starts[depth - 1], where[depth - 1]
        is_obj = body[holder] == 0x7B
        want = _k(step) if is_obj else None
        end_char = 0x7D if is_obj else 0x5D
        q = _ws(body, end)
        while body[q] != end_char:
            if body[q] != 0x2C:
                raise PatchRefused("expected ',' in the save JSON")
            q = _ws(body, q + 1)
            if is_obj:
                name, q = _member(body, q)
                if name == want:
                    raise PatchRefused(f"the save has the field {step!r} twice on the way to "
                                       "the change; not touching it")
            q = _ws(body, _value_end(body, q))
        end = q + 1


def _child(body: bytes, start: int, step: Any, cache: dict | None = None) -> int:
    """Where the value of field or index ``step`` of the object or array at ``start`` begins:
    only the items before it are skipped, none after it is read (review R32)."""
    is_obj = _step_kind(body, start, step)      # first: a bool or a list is never a hit
    if cache is not None and (start, step) in cache:
        return cache[(start, step)]
    want = _k(step) if is_obj else None
    end_char = 0x7D if is_obj else 0x5D
    q, n = _ws(body, start + 1), 0
    while body[q] != end_char:
        name = None
        if is_obj:
            name, q = _member(body, q)
        if (is_obj and name == want) or (not is_obj and n == step):
            if cache is not None:
                cache[(start, step)] = q
            return q
        q = _ws(body, _value_end(body, q))
        if body[q] == 0x2C:
            q = _ws(body, q + 1)
        elif body[q] != end_char:
            raise PatchRefused("expected ',' in the save JSON")
        n += 1
    if is_obj:
        raise PatchRefused(f"no field {step!r} here")
    raise PatchRefused(f"[{step}]: the array has {n} elements")


def _walk(body: bytes, where: Where, cache: dict | None = None) -> int:
    """Where the value at ``where`` begins, read along the way there only."""
    start = _ws(body, 0)
    for step in where:
        start = _child(body, start, step, cache)
    return start


def _locate(body: bytes, where: Where, cache: dict | None = None
            ) -> tuple[int, int, _Container | None, int | None]:
    """(value start, value end, the container holding it, its item number there) of the
    value at ``where``; the root has no container. Only the container holding it is read
    whole; the way there is read up to each step (:func:`_child`)."""
    if not where:
        start = _ws(body, 0)
        return start, _value_end(body, start), None, None
    start = _walk(body, where[:-1], cache)
    end = None
    parent, item = None, None
    for step in where[-1:]:
        box = _container(body, start, cache)
        if isinstance(step, bool) or not isinstance(step, (str, int)):
            raise PatchRefused(f"a place is named by field names and indices, not {step!r}")
        if isinstance(step, str):
            if body[start] != 0x7B:
                raise PatchRefused(f"{step!r}: not an object here")
            want = _k(step)
            if want not in box.keys:
                raise PatchRefused(f"no field {step!r} here")
            item = box.keys.index(want)
        else:
            if body[start] != 0x5B:
                raise PatchRefused(f"[{step}]: not an array here")
            if not 0 <= step < len(box.items):
                raise PatchRefused(f"[{step}]: the array has {len(box.items)} elements")
            item = step
        parent = box
        _, start, end = box.items[item]
    if end is None:
        end = _value_end(body, start)
    return start, end, parent, item


def span(body: bytes, where: Where) -> tuple[int, int]:
    """The bytes ``[start, end)`` of the value at ``where``; refused when a field on the way
    there is in its object twice (the JSON reader shows another copy)."""
    global _VIEW
    body = _fixed(body)
    try:
        cache: dict = {}
        try:
            start, end, _, _ = _locate(body, where, cache)
            _once_on_the_way(body, where, end, cache)
        except IndexError:
            raise PatchRefused("the save's text ends too early") from None
        return start, end
    finally:
        _VIEW = None                    # the text view of a big save: not kept past the read


def _fixed(body: bytes) -> bytes:
    """``body`` as bytes that cannot change under the text view (a bytearray is copied)."""
    return body if isinstance(body, bytes) else bytes(body)


def value_bytes(body: bytes, where: Where) -> bytes:
    """The value at ``where`` exactly as the save holds it: to copy it into another save."""
    body = _fixed(body)
    start, end = span(body, where)
    return body[start:end]


# --- applying ------------------------------------------------------------------------------


def _removals(body: bytes, removes: list[Remove], cache: dict
              ) -> list[tuple[int, int, bytes]]:
    """The byte ranges that remove items, per container: each run of neighbouring items goes
    with one separator, so any set of items of one container can go at once."""
    groups: dict[tuple, tuple[_Container, set[int]]] = {}
    for edit in removes:
        if not edit.where:
            raise PatchRefused("the save itself cannot be removed")
        _, _, box, item = _locate(body, edit.where, cache)
        groups.setdefault(tuple(edit.where[:-1]), (box, set()))[1].add(item)
    out = []
    for box, items in groups.values():
        n = len(box.items)
        if len(items) == n:
            out.append((box.open_, box.close, b""))
            continue
        run_start = None
        for i in range(n + 1):
            if i < n and i in items:
                run_start = i if run_start is None else run_start
                continue
            if run_start is not None:
                last = i - 1
                if i < n:            # the run and the separator after it
                    out.append((box.items[run_start][0], box.items[i][0], b""))
                else:                # a run at the end: the separator before it, and the run
                    out.append((box.items[run_start - 1][2], box.items[last][2], b""))
                run_start = None
    return out


def _splice(body: bytes, edit: Edit, cache: dict) -> tuple[int, int, bytes]:
    """The byte range an edit (not a removal) replaces, and what with."""
    if isinstance(edit, Replace):
        if not edit.where:
            raise PatchRefused("replace the save's fields, not the whole save")
        start = _walk(body, edit.where, cache)
        return start, _value_end(body, start), edit.raw
    target = _walk(body, edit.where, cache)
    box = _container(body, target, cache)
    if isinstance(edit, Insert):
        if body[target] != 0x5B:
            raise PatchRefused("an element is inserted into an array only")
        if not 0 <= edit.index <= len(box.items):
            raise PatchRefused(f"[{edit.index}]: the array has {len(box.items)} elements")
        if not box.items:
            return box.open_, box.close, edit.raw
        if edit.index < len(box.items):
            at = box.items[edit.index][0]
            return at, at, edit.raw + b","
        at = box.items[-1][2]
        return at, at, b"," + edit.raw
    if isinstance(edit, AddMember):
        if body[target] != 0x7B:
            raise PatchRefused("a member is added to an object only")
        name = _k(edit.name)
        if name in box.keys:
            raise PatchRefused(f"the object has {edit.name!r} already")
        member = dumps(name) + b":" + edit.raw
        if not box.items:
            return box.open_, box.close, member
        at = box.items[-1][2]
        return at, at, b"," + member
    raise PatchRefused(f"not an edit: {edit!r}")


def _node(tree: Any, steps: Where) -> Any:
    for step in steps:
        tree = tree[_k(step) if isinstance(step, str) else step]
    return tree


def _expected(tree: Any, edit: Edit, parse) -> None:
    """Make ``edit`` to the parsed tree in memory: what the text must read as afterwards."""
    where = list(edit.where)
    if isinstance(edit, Insert):
        _node(tree, where).insert(edit.index, parse(edit.raw))
    elif isinstance(edit, AddMember):
        _node(tree, where)[_k(edit.name)] = parse(edit.raw)
    else:
        parent, last = _node(tree, where[:-1]), where[-1]
        name = _k(last) if isinstance(last, str) else last
        if isinstance(edit, Replace):
            parent[name] = parse(edit.raw)
        else:
            del parent[name]


class _Duplicate(ValueError):
    pass


def _no_duplicates(pairs: list) -> dict:
    out = dict(pairs)                   # in C; a field twice leaves fewer keys than pairs
    if len(out) != len(pairs):
        seen = set()
        for k, _v in pairs:
            if k in seen:
                raise _Duplicate(k)
            seen.add(k)
    return out


def _loads(text: bytes, *, repair: bool, constants: bool = True) -> Any:
    """JSON as the game reads it (raw control characters in strings, undecodable bytes kept),
    but strict where a proof needs it: a duplicate field is an error. ``repair``: the escape
    repair NMS Save Vault applies to saves (savejson); never for a new value. ``constants``:
    NaN and Infinity are read (a save may hold what the game wrote); never in a new value."""
    def refuse(name: str) -> Any:
        raise ValueError(f"{name} is not JSON")

    def go(data: bytes) -> Any:
        return json.loads(data.decode("utf-8", errors="surrogateescape"), strict=False,
                          object_pairs_hook=_no_duplicates,
                          **({} if constants else {"parse_constant": refuse}))
    try:
        return go(text)
    except json.JSONDecodeError as exc:
        if not (repair and "Invalid \\escape" in exc.msg):
            raise
        return go(_BAD_ESCAPE.sub(lambda m: _ESCAPED[m.group(1)], text))


def _parse_value(raw: bytes) -> Any:
    """The one JSON value ``raw`` holds; refused when it holds anything else - no NUL (the
    game ends a save at its first NUL), no second value, nothing that needs repair."""
    if b"\x00" in raw:
        raise PatchRefused("a value holds a NUL byte")
    try:
        got = _loads(b"[" + raw + b"]", repair=False, constants=False)
    except (ValueError, RecursionError):
        raise PatchRefused(f"a value is not JSON: {raw[:40]!r}") from None
    if len(got) != 1:
        raise PatchRefused(f"a value holds more than one JSON value: {raw[:40]!r}")
    return got[0]


def _canonical(tree: Any) -> str:
    """The tree as compact JSON text: comparing two of these compares member order and value
    types too (``true`` is not ``1``, ``1`` is not ``1.0``), which ``==`` on trees does not."""
    return json.dumps(tree, ensure_ascii=False, separators=(",", ":"), check_circular=False)


def _part(edits: list[Edit]) -> Where:
    """The container the edits share: where each changes something (an inserted element's
    array, a removed or replaced value's holder), down to the deepest place common to all.
    The proof parses that part, before and after; the rest is the same bytes (review R32)."""
    homes = [tuple(e.where) if isinstance(e, (Insert, AddMember)) else tuple(e.where)[:-1]
             for e in edits]
    common = homes[0]
    for home in homes[1:]:
        n = 0
        while n < min(len(common), len(home)) and common[n] == home[n]:
            n += 1
        common = common[:n]
    return common


def _tree_order(edits: list[Edit]) -> list[Edit]:
    """The order to make the edits in memory, where each names its place in the original:
    edits that shift nothing first, then removals and insertions deepest first and, in one
    array, from the highest index down (a removal before an insertion at the same index)."""
    def rank(edit: Edit) -> tuple:
        if isinstance(edit, (Replace, AddMember)):
            return (0,)
        where = list(edit.where)
        index = edit.index if isinstance(edit, Insert) else where[-1]
        depth = len(where) + (1 if isinstance(edit, Insert) else 0)
        return (1, -depth, -index if isinstance(index, int) else 0,
                0 if isinstance(edit, Remove) else 1)
    return sorted(edits, key=rank)


def apply_with_part(body: bytes, edits: Iterable[Edit]) -> tuple[bytes, Where, Any]:
    """:func:`apply`, and the part of the result the edits changed: ``(new, where, tree)``,
    where ``tree`` is the value at ``where`` in the parsed ``new``. Everything outside that part
    is byte-for-byte the original, so the original's parsed root with ``tree`` put at ``where``
    (:func:`with_part`) reads exactly as the whole of ``new`` parsed would, at the cost of the
    part only (NMS Savecraft's held changes, 2026-12-26). No edits: ``((), None)`` stands for
    "nothing changed"."""
    global _VIEW
    edits = list(edits)
    if not edits:
        return body, (), None
    try:
        fixed = _fixed(body)
        new, got = _apply(fixed, edits, want_part=True)
        part = _part(edits)
        if got is _NOT_PARSED:              # proven before, by hash: read the part now
            try:
                lo = _walk(new, part, {})
                got = _loads(new[lo:_value_end(new, lo)], repair=True)
            except (IndexError, ValueError, RecursionError):
                raise PatchRefused("the edited save does not parse") from None
        return new, part, got
    finally:
        _VIEW = None


def with_part(root: Any, where: Where, tree: Any) -> Any:
    """``root`` with the value at ``where`` (a part :func:`apply_with_part` gave) replaced by
    ``tree``: the containers on the way are copied, the rest shared, ``root`` left as it is.
    ``tree`` None with an empty ``where`` (no edits) leaves ``root``."""
    if not where:
        return root if tree is None else tree
    top = copy.copy(root)
    node = top
    steps = list(where)
    for step in steps[:-1]:
        key = _k(step) if isinstance(step, str) else step
        node[key] = copy.copy(node[key])
        node = node[key]
    last = steps[-1]
    node[_k(last) if isinstance(last, str) else last] = tree
    return top


def apply(body: bytes, edits: Iterable[Edit]) -> bytes:
    """``body`` with every edit made, proven: the result parses, and reads as the original
    tree with exactly those edits made, member order and value types included. Each edit
    names its place in the original text; edits must not touch the same bytes, and two
    insertions may not share one point. Emptying a container and inserting into it, or
    removing an array's last element and inserting at its index, also share bytes: make them
    in two calls. Raises :class:`PatchRefused` otherwise, and returns nothing."""
    global _VIEW
    edits = list(edits)
    if not edits:
        return body
    try:
        return _apply(_fixed(body), edits)
    finally:
        _VIEW = None                    # the text view of a big save: not kept past the edit


#: The batches proven, by (the body's sha256, the batch's): the result's sha256. An app that
#: holds changes proves each batch as it holds it, then hands the same batches to the write,
#: which proved them again on the same bytes: a full parse of each edit's container, twice,
#: up to 1.3 s a batch on a big save (2026-11-23). The splice is still made from the bytes
#: every time; one whose result hashes to the one proven before is the same bytes, and is
#: taken as proven. Anything else is proven in full. Only hashes are kept.
_PROVEN: OrderedDict = OrderedDict()
PROVEN_MAX = 256


def forget_proven() -> None:
    """Forget the batches proven (tests)."""
    _PROVEN.clear()


def _proof_key(body: bytes, edits: list[Edit]) -> tuple[bytes, bytes]:
    # every field of every edit is in its repr (frozen dataclasses): the batch, exactly
    named = repr(tuple(edits)).encode("utf-8", errors="backslashreplace")
    return hashlib.sha256(body).digest(), hashlib.sha256(named).digest()


_NOT_PARSED = object()      # _apply's part when the batch was proven before (by hash only)


def _apply(body: bytes, edits: list[Edit], *, want_part: bool = False):
    """The edited body, proven; with ``want_part`` also the parsed changed part (or
    :data:`_NOT_PARSED` when the batch was proven before and nothing was parsed)."""
    cache: dict = {}
    removes = [e for e in edits if isinstance(e, Remove)]
    try:
        splices = _removals(body, removes, cache) + [_splice(body, e, cache) for e in edits
                                                     if not isinstance(e, Remove)]
    except IndexError:          # a body cut short ends inside a value
        raise PatchRefused("the save's text ends too early") from None
    splices.sort(key=lambda s: (s[0], s[1]))
    for (s1, e1, _), (s2, e2, _) in zip(splices, splices[1:]):
        if s2 < e1 or s1 == e1 == s2 == e2:
            raise PatchRefused("two edits touch the same bytes")
    out, at = bytearray(), 0
    for start, end, raw in splices:
        out += body[at:start]
        out += raw
        at = end
    out += body[at:]
    new = bytes(out)
    if b"\x00" in new:
        raise PatchRefused("the edited save would hold a NUL byte")
    key = _proof_key(body, edits)
    made = hashlib.sha256(new).digest()
    if _PROVEN.get(key) == made:            # these very bytes, proven before
        _PROVEN.move_to_end(key)
        return (new, _NOT_PARSED) if want_part else new
    # The proof, on the part the edits share (GGF 2026-11-17: "verifying only the changed
    # area"): every splice inside it, the bytes before and after it the same, and the part
    # reading as the original part with exactly these edits made.
    part = _part(edits)
    try:
        lo = _walk(body, part, cache)
        hi = _value_end(body, lo)
        _once_on_the_way(body, part, hi, cache)     # the reader shows the part found (R32a-1)
    except IndexError:
        raise PatchRefused("the save's text ends too early") from None
    if any(start < lo or end > hi for start, end, _ in splices):
        raise PatchRefused("an edit reaches outside the part of the save it changes")
    new_hi = hi + sum(len(raw) - (end - start) for start, end, raw in splices)
    if new[:lo] != body[:lo] or new[new_hi:] != body[hi:]:
        raise PatchRefused("the edited save is not the original with exactly these edits")
    try:
        expected = _loads(body[lo:hi], repair=True)
    except _Duplicate:
        raise PatchRefused("the save has a field twice in one object; not touching it") from None
    except (ValueError, RecursionError):
        raise PatchRefused("the save does not parse") from None
    try:
        for edit in _tree_order([replace(e, where=tuple(e.where)[len(part):]) for e in edits]):
            _expected(expected, edit, _parse_value)
    except (KeyError, IndexError, TypeError) as exc:
        raise PatchRefused(f"an edit does not fit the save's tree ({type(exc).__name__})") from None
    try:
        got = _loads(new[lo:new_hi], repair=True)
    except _Duplicate:
        raise PatchRefused("the edited save would have a field twice in one object") from None
    except (ValueError, RecursionError):
        raise PatchRefused("the edited save does not parse") from None
    if _canonical(got) != _canonical(expected):
        raise PatchRefused("the edited save is not the original with exactly these edits")
    _PROVEN[key] = made
    while len(_PROVEN) > PROVEN_MAX:
        _PROVEN.popitem(last=False)
    return (new, got) if want_part else new
