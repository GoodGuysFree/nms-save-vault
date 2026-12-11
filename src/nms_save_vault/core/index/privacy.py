"""What the index must never read: platform account ids, usernames and ownership blocks.

Base ``Owner`` blocks, discovery ``OWS``, pet ``SenderData``, ``UsedDiscoveryOwnersV2`` and the
``LastEditedBy*`` fields hold other people's (and the owner's) platform ids and names. The
index processes none of them (owner decision: no ownership ids), so none can be cached.
:func:`nodes.get` refuses any path through a :data:`DENIED` name; the exceptions are
:func:`owner_platform`, which reads a base's platform code ("ST", "XB", ...) and nothing else,
:func:`owner_time`, which reads the owner block's timestamp and nothing else,
:func:`player_name`, which hands the save's own player's name to the caller to show and keeps
it nowhere (GGF 2026-11-30, for NMS Savecraft's titles), and :func:`rehome`, which gives a
base record copied from another save of the same user the owner of the save it goes into (GGF,
2026-11-09: "these are save files of the same user ... ids stay inside"), as
:func:`player_owner` and :func:`owned_new` do from the save's own player record when it has no
base to take the owner from (GGF 2026-12-07): the ids are moved inside the core and never handed
out.
"""
from __future__ import annotations

import copy
import re
from collections import Counter
from collections.abc import Iterable

from ..hashname import key

DENIED = frozenset({
    "Owner", "OWS", "SenderData", "UsedDiscoveryOwnersV2", "LastEditedById",
    "LastEditedByUsername", "PlatformToken", "UID", "LID", "USN", "BlockList", "RID",
})

# A platform code is a few capitals; anything else in that field is not passed on.
_PLATFORM_CODE = re.compile(r"[A-Z]{2,4}")


class PrivacyError(LookupError):
    """Index code asked for a field on the privacy deny list."""


def check(name: str) -> None:
    if name in DENIED:
        raise PrivacyError(f"the index does not read {name!r} (ownership data)")


def owner_platform(base: object) -> str | None:
    """The platform code of a base's owner (``Owner.PTK``), or None. Never an id or a name."""
    if not isinstance(base, dict):
        return None
    owner = base.get(key("Owner"))
    if not isinstance(owner, dict):
        return None
    code = owner.get(key("PTK"))
    if isinstance(code, str) and _PLATFORM_CODE.fullmatch(code):
        return code
    return None


def owner_time(base: object) -> int | None:
    """When a base's owner block was made (``Owner.TS``, unix seconds), or None. A time, never
    an id or a name; it ties a corvette layout to its corvette and is not kept in the facts."""
    if not isinstance(base, dict):
        return None
    owner = base.get(key("Owner"))
    if not isinstance(owner, dict):
        return None
    ts = owner.get(key("TS"))
    return ts if isinstance(ts, int) and not isinstance(ts, bool) else None


#: The kinds of base a save's own player has: their owner is the player (on every real save,
#: 2026-11-10); the others (``ExternalPlanetBase``, ...) are other players' bases.
OWN_BASES = frozenset({"HomePlanetBase", "FreighterBase", "PlayerShipBase", "PlayerSpaceBase",
                       "PlayerSpaceStationBase"})


def is_base(record: object) -> bool:
    """Whether ``record`` is a base record (it has a type and an owner block)."""
    return isinstance(record, dict) and isinstance(record.get(key("Owner")), dict) \
        and isinstance(record.get(key("BaseType")), dict)


def is_settlement(record: object) -> bool:
    """Whether ``record`` is a settlement state (it has a seed and an owner block): the
    player's by its owner (game-data research)."""
    return (isinstance(record, dict) and isinstance(record.get(key("Owner")), dict)
            and record.get(key("SeedValue")) is not None and key("BaseType") not in record)


def _kind(record: dict) -> object:
    return record[key("BaseType")].get(key("PersistentBaseTypes"))


#: The owner block's platform code (``PTK``) of each platform's players.
PLATFORM_CODES = {"steam": "ST", "gog": "GX", "xbox": "XB"}


def save_owner(psds: Iterable[object], prefer: str | None = None) -> dict | None:
    """The owner ids (by key: UID, LID, USN, PTK; not the timestamp TS, which says when a
    record was made) the own bases of the first of ``psds`` (PlayerStateData) that has one
    carry most, those whose platform code is ``prefer`` first; None when none has a base of
    its player's with an id."""
    names = [key(f) for f in ("UID", "LID", "USN", "PTK")]
    for psd in psds:
        bases = psd.get(key("PersistentPlayerBases")) if isinstance(psd, dict) else None
        found: Counter = Counter()
        for record in bases if isinstance(bases, list) else ():
            if not is_base(record) or _kind(record) not in OWN_BASES:
                continue
            block = record[key("Owner")]
            ids = tuple(block.get(n) for n in names)
            if all(isinstance(v, str) for v in ids) and ids[0]:
                found[ids] += 1
        mine = Counter({ids: n for ids, n in found.items() if prefer and ids[3] == prefer})
        if mine or found:
            return dict(zip(names, (mine or found).most_common(1)[0][0]))
    return None


def owner_base(psds: Iterable[object], prefer: str | None = None) -> dict | None:
    """The first own base whose owner ids are :func:`save_owner`'s, or None."""
    psds = list(psds)
    ids = save_owner(psds, prefer)
    if ids is None:
        return None
    for psd in psds:
        bases = psd.get(key("PersistentPlayerBases")) if isinstance(psd, dict) else None
        for record in bases if isinstance(bases, list) else ():
            if is_base(record) and _kind(record) in OWN_BASES and all(
                    record[key("Owner")].get(k) == v for k, v in ids.items()):
                return record
    return None


_DENIED_KEYS = frozenset(key(n) for n in DENIED)


def has_denied(node: object, depth: int = 0) -> bool:
    """Whether ``node`` holds a field of the deny list anywhere (a deeper tree counts as
    holding one: it is not a record a save keeps)."""
    if depth > 64:
        return True
    if isinstance(node, dict):
        return any(k in _DENIED_KEYS or has_denied(v, depth + 1) for k, v in node.items())
    if isinstance(node, list):
        return any(has_denied(v, depth + 1) for v in node)
    return False


def is_typed(record: object) -> bool:
    """Whether ``record`` has a base type (a base record, with or without its owner block)."""
    return isinstance(record, dict) and isinstance(record.get(key("BaseType")), dict)


def owned(record: dict, template: dict, owner: dict, made: int) -> dict:
    """A copy of ``record`` (a base record without any field of the deny list) with the
    owner block of the base ``template`` made at ``made`` (``TS``) and owned by ``owner``
    (:func:`save_owner`), and the template's other deny-list fields, empty."""
    out = copy.deepcopy(record)
    block = copy.deepcopy(template[key("Owner")])
    block[key("TS")] = made
    out[key("Owner")] = block
    for k, value in template.items():           # in the template's order
        if k not in _DENIED_KEYS or k in out:
            continue
        out[k] = ("" if isinstance(value, str) else [] if isinstance(value, list)
                  else {} if isinstance(value, dict) else False if isinstance(value, bool)
                  else 0 if isinstance(value, int) else None)
    return rehome(out, owner)


#: An own base's ownership fields beside its ``Owner`` block, in the game's order: strings, and
#: empty on every own base (2026-12-07: 292 own bases in 32 Steam and Xbox saves).
BASE_ID_FIELDS = ("RID", "LastEditedById", "LastEditedByUsername", "PlatformToken")
#: The fields of an owner block, in the game's order (every own base's ``Owner`` and every
#: ``UsedDiscoveryOwnersV2`` entry of those saves).
OWNER_FIELDS = ("LID", "UID", "USN", "PTK", "TS")
#: The platforms whose players' own bases carry their UID as the LID too (Steam: 171 of 171
#: own bases, 2026-12-07). An Xbox or GOG base's LID is another id, which the save's player
#: record (its LID is empty) does not hold: it is taken from the player's newest discovery or
#: settlement that carries one (:func:`_player_lid`).
LID_IS_UID = frozenset({"ST"})


def _player_lid(root: dict, uid: str) -> str | None:
    """The LID of the newest (``TS``) of the player ``uid``'s discovery records (``OWS``) and
    settlements (``Owner``) that carries one. The bases' LID in 11 of 13 Xbox saves and in the
    one GOG save with a base (2026-12-07); and the game took an Xbox base with another of the
    player's LIDs as the player's own, editable and renamable (GGF's in-game test, 2026-12-07)."""
    blocks = []
    for ctx in ("BaseContext", "ExpeditionContext"):
        for state in _listed(_at(root, ctx, "PlayerStateData", "SettlementStatesV2")):
            blocks.append(_at(state, "Owner"))
    records = _listed(_at(root, "DiscoveryManagerData", "DiscoveryData-v1", "Store", "Record"))
    blocks += [_at(r, "OWS") for r in records]
    found = []
    for block in blocks:
        if not isinstance(block, dict) or block.get(key("UID")) != uid:
            continue
        lid, ts = block.get(key("LID")), block.get(key("TS"))
        if isinstance(lid, str) and lid:
            found.append((ts if isinstance(ts, int) and not isinstance(ts, bool) else -1, lid))
    return max(found, key=lambda tl: tl[0])[1] if found else None


def player_owner(root: object, ptk: str | None) -> dict | None:
    """The owner ids (UID, LID, USN, PTK) of the save's own player, from its record in
    ``UsedDiscoveryOwnersV2`` (``CommonStateData``), for a save with no own base to take them
    from: the entry of platform ``ptk``, or with ``ptk`` None the only entry. The LID is the
    UID on Steam (:data:`LID_IS_UID`), elsewhere :func:`_player_lid`'s. None when there is no
    such entry, or no LID to give."""
    common = root.get(key("CommonStateData")) if isinstance(root, dict) else None
    entries = common.get(key("UsedDiscoveryOwnersV2")) if isinstance(common, dict) else None
    entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    if ptk is None:
        mine = entries if len(entries) == 1 else []
    else:
        mine = [e for e in entries if e.get(key("PTK")) == ptk]
    if not mine:
        return None
    uid, usn, code = (mine[0].get(key(n)) for n in ("UID", "USN", "PTK"))
    if not (isinstance(uid, str) and uid and isinstance(usn, str) and isinstance(code, str)):
        return None
    lid = uid if code in LID_IS_UID else _player_lid(root, uid)
    if lid is None:
        return None
    return {key("LID"): lid, key("UID"): uid, key("USN"): usn, key("PTK"): code}


def owned_new(record: dict, owner: dict, made: int) -> dict:
    """A copy of ``record`` (a base record without any field of the deny list) owned by
    ``owner`` (:func:`player_owner`): an owner block made at ``made`` (``TS``), and an own
    base's other ownership fields (:data:`BASE_ID_FIELDS`), empty."""
    out = copy.deepcopy(record)
    ids = {**owner, key("TS"): made}
    out[key("Owner")] = {key(n): ids[key(n)] for n in OWNER_FIELDS}
    for name in BASE_ID_FIELDS:
        out.setdefault(key(name), "")
    return out


def rehome(record: dict, owner: dict) -> dict:
    """A copy of the base ``record`` whose owner ids are ``owner`` (:func:`save_owner`); when
    it was made stays, and who last edited it, when set, is cleared (the copy is the target
    player's own)."""
    out = copy.deepcopy(record)
    block = out[key("Owner")]
    for name, value in owner.items():
        block[name] = value
    # who last edited it, and an uploaded base's server id and token (game-data research:
    # empty on every own base), are the original's: cleared
    for name in ("LastEditedById", "LastEditedByUsername", "RID", "PlatformToken"):
        if isinstance(out.get(key(name)), str) and out[key(name)]:
            out[key(name)] = ""
    return out


#: The platform codes ``UsedDiscoveryOwnersV2`` names a save's platforms by (game-data research).
NAME_PLATFORMS = {"steam": "ST", "gog": "GX", "xbox": "XB"}


def player_name(root: object, ptk: str) -> str | None:
    """The name the game stamped on the save's own player's records, for display only, or None.

    The player is the ``UsedDiscoveryOwnersV2`` entry (``CommonStateData``) of platform ``ptk``,
    or the only entry. The name (``USN``) is the newest (``TS``) of that player's discovery
    records (``OWS``) that has one, else of its bases, else of its settlements (``Owner``), in
    either context (game-data research, the record "likely"). The name is never kept."""
    if not isinstance(root, dict):
        return None
    common = root.get(key("CommonStateData"))
    entries = common.get(key("UsedDiscoveryOwnersV2")) if isinstance(common, dict) else None
    entries = [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []
    mine = [e for e in entries if e.get(key("PTK")) == ptk]
    player = mine[0] if mine else entries[0] if len(entries) == 1 else None
    uid = player.get(key("UID")) if player is not None else None
    if not isinstance(uid, str) or not uid:
        return None
    records = _listed(_at(root, "DiscoveryManagerData", "DiscoveryData-v1", "Store", "Record"))
    psds = [_at(root, ctx, "PlayerStateData") for ctx in ("BaseContext", "ExpeditionContext")]
    bases = [b for p in psds for b in _listed(_at(p, "PersistentPlayerBases"))]
    settlements = [s for p in psds for s in _listed(_at(p, "SettlementStatesV2"))]
    return (_newest_name([_at(r, "OWS") for r in records], uid)
            or _newest_name([_at(b, "Owner") for b in bases], uid)
            or _newest_name([_at(s, "Owner") for s in settlements], uid))


def _at(node: object, *names: str) -> object:
    for name in names:
        node = node.get(key(name)) if isinstance(node, dict) else None
    return node


def _listed(value: object) -> list:
    return value if isinstance(value, list) else []


def _newest_name(blocks: list, uid: str) -> str | None:
    """The name (``USN``) of the newest (``TS``) of the owner ``blocks`` of ``uid`` with one."""
    named = []
    for block in blocks:
        if not isinstance(block, dict) or block.get(key("UID")) != uid:
            continue
        name, ts = block.get(key("USN")), block.get(key("TS"))
        if isinstance(name, str) and name.strip():
            named.append((ts if isinstance(ts, int) and not isinstance(ts, bool) else -1, name))
    return max(named, key=lambda tn: tn[0])[1] if named else None
