"""逐桌签开席：严格按 (厅, 桌, 座) 核对座次稿与现场摆位。

一张开席单冻结：
* 所据座次稿版本（edition + source_ref + 该桌名单与 roster 摘要）；
* 当时摆位（相关牌面的最新位置、桌内在场牌面、位置指纹与单调水位）。

开席单是不可变凭据；其“有效”状态在读取时按当前 active 稿版本与当前摆位
重新推导：稿版本切换或该桌摆位出现新观察，旧单立即不能再当开席凭据。
同一桌在同一稿、同一摆位状态下重复签核只返回同一张单。
"""
from hashlib import sha256
import json

from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import event_book, hall_directory


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _latest_sighting(conn, placard_code):
    return conn.execute(
        """
        SELECT id, placard, witness_ref, observed_hall, observed_table, observed_seat
        FROM placard_sightings WHERE placard=%s ORDER BY id DESC LIMIT 1
        """,
        (placard_code,),
    ).fetchone()


def _sighting_view(row):
    if row is None:
        return None
    return {
        "sighting_id": row["id"],
        "witness_ref": row["witness_ref"],
        "hall": row["observed_hall"],
        "table": row["observed_table"],
        "seat": row["observed_seat"],
    }


def placement_token(conn, event, hall_code, table_code, item_codes):
    """Positional fingerprint + monotonic watermark for one table's placement.

    The tracked set is the union of the docket's own items (frozen at signing)
    and every placard whose latest sighting sits at this table (strays included).
    """
    occupants = conn.execute(
        """
        SELECT p.code AS placard_code, p.kind, p.guest_code,
               p.home_hall, p.home_table,
               s.id AS sighting_id, s.observed_hall, s.observed_table, s.observed_seat
        FROM physical_placards p
        JOIN LATERAL (
            SELECT id, observed_hall, observed_table, observed_seat
            FROM placard_sightings WHERE placard = p.code ORDER BY id DESC LIMIT 1
        ) s ON TRUE
        WHERE p.event=%s AND s.observed_hall=%s AND s.observed_table=%s
        ORDER BY p.code
        """,
        (event, hall_code, table_code),
    ).fetchall()
    codes = sorted({code for code in item_codes if code} | {row["placard_code"] for row in occupants})

    states = []
    for code in codes:
        plate = conn.execute("SELECT kind FROM physical_placards WHERE code=%s", (code,)).fetchone()
        sight = _latest_sighting(conn, code)
        states.append({
            "placard": code,
            "kind": plate["kind"] if plate else None,
            "position": None if sight is None else [
                sight["observed_hall"], sight["observed_table"], sight["observed_seat"],
            ],
        })
    watermark = 0
    if codes:
        watermark = int(conn.execute(
            "SELECT coalesce(max(id), 0) AS wm FROM placard_sightings WHERE placard = ANY(%s)",
            (codes,),
        ).fetchone()["wm"])
    return {
        "sha256": sha256(canonical(states).encode("utf-8")).hexdigest(),
        "watermark": watermark,
        "states": states,
        "occupants": [dict(row) for row in occupants],
    }


def _table_sign_check(conn, table_placard, hall_code, table_code):
    required = {"hall": hall_code, "table": table_code}
    if table_placard is None:
        return {"kind": "table_placard", "placard_code": None, "required": required,
                "found": None, "ok": False, "reason": "table_placard_not_registered"}
    found = _sighting_view(_latest_sighting(conn, table_placard["code"]))
    reason = None
    if found is None:
        reason = "table_placard_not_sighted"
    elif found["hall"] != hall_code:
        reason = "wrong_hall"
    elif found["table"] != table_code:
        reason = "wrong_table"
    return {"kind": "table_placard", "placard_code": table_placard["code"],
            "required": required, "found": found, "ok": reason is None, "reason": reason}


def _guest_card_check(conn, place, card):
    required = {
        "guest_code": place["guest_code"],
        "placard_text": place["placard_text"],
        "hall": place["hall"],
        "table": place["table_code"],
        "seat": place["seat"],
    }
    if card is None:
        return {"kind": "guest_card", "placard_code": None, "required": required,
                "found": None, "ok": False, "reason": "guest_card_not_registered"}
    found = _sighting_view(_latest_sighting(conn, card["code"]))
    reason = None
    if found is None:
        reason = "guest_card_not_sighted"
    elif found["hall"] != place["hall"]:
        reason = "wrong_hall"
    elif found["table"] != place["table_code"]:
        reason = "wrong_table"
    elif found["seat"] != place["seat"]:
        reason = "wrong_seat"
    return {"kind": "guest_card", "placard_code": card["code"], "required": required,
            "found": found, "ok": reason is None, "reason": reason}


def review_table(conn, event, hall_ref, table_ref, edition=None):
    """Compare one table's roster requirements against physical placements."""
    event_row = event_book.event(conn, event)
    hall = hall_directory.get_hall(conn, event, hall_ref)
    table, _ = hall_directory.resolve_table(conn, event, hall["code"], table_ref)
    hall_code, table_code = hall["code"], table["table_code"]

    active_edition = event_row["active_edition"]
    if edition is None:
        edition = active_edition
    edition_row = conn.execute(
        "SELECT source_ref FROM roster_editions WHERE event=%s AND edition=%s",
        (event, edition),
    ).fetchone()
    if edition_row is None:
        raise DomainError(404, f"Roster edition {edition} does not exist")

    roster = conn.execute(
        """
        SELECT guest_code, placard_text, hall, table_code, seat
        FROM guest_places
        WHERE event=%s AND edition=%s AND hall=%s AND table_code=%s
        ORDER BY seat, guest_code
        """,
        (event, edition, hall_code, table_code),
    ).fetchall()
    if not roster:
        raise DomainError(409, f"No guests assigned to {hall_code}/{table_code} in edition {edition}")

    checks = []
    item_codes = []

    table_placard = conn.execute(
        """
        SELECT * FROM physical_placards
        WHERE event=%s AND kind='table' AND home_hall=%s AND home_table=%s
        """,
        (event, hall_code, table_code),
    ).fetchone()
    if table_placard is not None:
        item_codes.append(table_placard["code"])
    checks.append(_table_sign_check(conn, table_placard, hall_code, table_code))

    own_guest_codes = set()
    for place in roster:
        own_guest_codes.add(place["guest_code"])
        card = conn.execute(
            "SELECT * FROM physical_placards WHERE event=%s AND guest_code=%s",
            (event, place["guest_code"]),
        ).fetchone()
        if card is not None:
            item_codes.append(card["code"])
        checks.append(_guest_card_check(conn, place, card))

    token = placement_token(conn, event, hall_code, table_code, item_codes)

    strays = []
    for occupant in token["occupants"]:
        if occupant["kind"] == "table":
            home = conn.execute(
                "SELECT home_hall, home_table FROM physical_placards WHERE code=%s",
                (occupant["placard_code"],),
            ).fetchone()
            belongs = home is not None and home["home_hall"] == hall_code and home["home_table"] == table_code
            owner = "this_table" if belongs else "another_table"
        else:
            belongs = occupant["guest_code"] in own_guest_codes
            owner = "this_table" if belongs else "another_table_or_hall"
        if not belongs:
            strays.append({
                "placard_code": occupant["placard_code"],
                "kind": occupant["kind"],
                "guest_code": occupant["guest_code"],
                "position": [occupant["observed_hall"], occupant["observed_table"], occupant["observed_seat"]],
                "owner": owner,
            })

    return {
        "event": event,
        "edition": edition,
        "source_ref": edition_row["source_ref"],
        "active_edition": active_edition,
        "hall": hall_code,
        "hall_name": hall["hall_name"],
        "table": table_code,
        "table_name": table["table_name"],
        "complete": all(check["ok"] for check in checks),
        "checks": checks,
        "strays": strays,
        "roster": [dict(row) for row in roster],
        "item_codes": item_codes,
        "placement_sha256": token["sha256"],
        "placement_watermark": token["watermark"],
        "placement_states": token["states"],
    }


def _state_match(conn, event, hall_code, table_code, edition, digest, watermark):
    return conn.execute(
        """
        SELECT * FROM table_openings
        WHERE event=%s AND hall=%s AND table_code=%s AND edition=%s
          AND placement_sha256=%s AND placement_watermark=%s
        ORDER BY id DESC LIMIT 1
        """,
        (event, hall_code, table_code, edition, digest, watermark),
    ).fetchone()


def serialize_order(conn, order):
    active_edition = conn.execute(
        "SELECT active_edition FROM banquet_events WHERE code=%s", (order["event"],)
    ).fetchone()["active_edition"]
    snapshot = order["snapshot"] or {}
    item_codes = (snapshot.get("placement") or {}).get("item_codes") or []
    token = placement_token(
        conn, order["event"], order["hall"], order["table_code"], item_codes
    )
    edition_ok = order["edition"] == active_edition
    placement_ok = (
        token["sha256"] == order["placement_sha256"]
        and token["watermark"] == order["placement_watermark"]
    )
    reasons = []
    if not edition_ok:
        reasons.append("edition_changed")
    if not placement_ok:
        reasons.append("placement_changed")
    return {
        "id": order["id"],
        "order_ref": order["order_ref"],
        "event": order["event"],
        "hall": order["hall"],
        "table": order["table_code"],
        "edition": order["edition"],
        "source_ref": order["source_ref"],
        "roster_sha256": order["roster_sha256"],
        "placement_sha256": order["placement_sha256"],
        "placement_watermark": order["placement_watermark"],
        "snapshot": snapshot,
        "review": order["review"],
        "signed_by": order["signed_by"],
        "opened_at": order["opened_at"].isoformat() if order["opened_at"] else None,
        "active_edition": active_edition,
        "valid": edition_ok and placement_ok,
        "validity_reasons": reasons,
        "current_placement_sha256": token["sha256"],
        "current_placement_watermark": token["watermark"],
    }


def sign_table(conn, event, hall_ref, table_ref, body, actor):
    event_row = event_book.event(conn, event)
    edition = body.edition or event_row["active_edition"]
    if edition != event_row["active_edition"]:
        raise DomainError(409, "Table opening must be signed against the current active roster edition")

    review = review_table(conn, event, hall_ref, table_ref, edition)
    if not review["complete"]:
        problems = [
            f"{check['kind']}={check['reason']}"
            for check in review["checks"] if not check["ok"]
        ]
        raise DomainError(
            409,
            f"Table {review['hall']}/{review['table']} is not complete; cannot open: "
            + ", ".join(problems),
        )

    hall_code, table_code = review["hall"], review["table"]
    digest, watermark = review["placement_sha256"], review["placement_watermark"]
    reference = body.order_reference() or (
        f"OPEN-{event}-{hall_code}-{table_code}-E{edition}-{digest[:10]}"
    )

    # 幂等：同一桌、同一稿、同一摆位状态的重试直接回原单，不重复开单。
    existing = _state_match(conn, event, hall_code, table_code, edition, digest, watermark)
    if existing is None:
        by_ref = conn.execute(
            "SELECT * FROM table_openings WHERE order_ref=%s", (reference,)
        ).fetchone()
        if by_ref is not None:
            same_table = (
                by_ref["event"] == event
                and by_ref["hall"] == hall_code
                and by_ref["table_code"] == table_code
            )
            if same_table:
                existing = by_ref
            else:
                raise DomainError(409, "order_ref is already used by another table opening")
    if existing is not None:
        return {"created": False, "opening": serialize_order(conn, existing)}

    roster_digest = sha256(canonical(review["roster"]).encode("utf-8")).hexdigest()
    snapshot = {
        "event": event,
        "hall": hall_code,
        "hall_name": review["hall_name"],
        "table": table_code,
        "table_name": review["table_name"],
        "edition": edition,
        "source_ref": review["source_ref"],
        "roster": review["roster"],
        "checks": review["checks"],
        "strays": review["strays"],
        "placement": {
            "sha256": digest,
            "watermark": watermark,
            "item_codes": review["item_codes"],
            "states": review["placement_states"],
        },
    }
    review_payload = {
        "complete": True,
        "checks": review["checks"],
        "strays": review["strays"],
    }
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO table_openings
                    (event,hall,table_code,order_ref,edition,source_ref,roster_sha256,
                     placement_sha256,placement_watermark,snapshot,review,signed_by)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                RETURNING *
                """,
                (event, hall_code, table_code, reference, edition, review["source_ref"],
                 roster_digest, digest, watermark,
                 Jsonb(snapshot), Jsonb(review_payload), actor),
            ).fetchone()
    except UniqueViolation:
        row = _state_match(conn, event, hall_code, table_code, edition, digest, watermark)
        if row is None:
            row = conn.execute(
                "SELECT * FROM table_openings WHERE order_ref=%s", (reference,)
            ).fetchone()
        if row is None:
            raise
        return {"created": False, "opening": serialize_order(conn, row)}

    return {"created": True, "opening": serialize_order(conn, row)}


def docket_for_table(conn, event, hall_ref, table_ref):
    hall = hall_directory.get_hall(conn, event, hall_ref)
    table, _ = hall_directory.resolve_table(conn, event, hall["code"], table_ref)
    active_edition = event_book.event(conn, event)["active_edition"]
    rows = conn.execute(
        """
        SELECT * FROM table_openings
        WHERE event=%s AND hall=%s AND table_code=%s
        ORDER BY id DESC LIMIT 50
        """,
        (event, hall["code"], table["table_code"]),
    ).fetchall()
    orders = [serialize_order(conn, row) for row in rows]
    payload = {
        "event": event,
        "hall": hall["code"],
        "hall_name": hall["hall_name"],
        "table": table["table_code"],
        "table_name": table["table_name"],
        "active_edition": active_edition,
        "opening": orders[0] if orders else None,
        "orders": orders,
    }
    if orders:
        # 同时把最新单字段平铺到顶层，兼容直接读取开席单字段的调用方。
        payload.update(orders[0])
    return payload


def list_openings(conn, event):
    event_book.event(conn, event)
    rows = conn.execute(
        "SELECT * FROM table_openings WHERE event=%s ORDER BY id DESC", (event,)
    ).fetchall()
    return {"event": event, "openings": [serialize_order(conn, row) for row in rows]}


def get_order(conn, event, order_id):
    row = conn.execute(
        "SELECT * FROM table_openings WHERE event=%s AND id=%s", (event, order_id)
    ).fetchone()
    if row is None:
        raise DomainError(404, "Table opening docket not found")
    return serialize_order(conn, row)


def latest_summaries(conn, event):
    rows = conn.execute(
        """
        SELECT DISTINCT ON (hall, table_code) *
        FROM table_openings WHERE event=%s
        ORDER BY hall, table_code, id DESC
        """,
        (event,),
    ).fetchall()
    return [serialize_order(conn, row) for row in rows]


def review_every_table(conn, event, edition=None):
    """Review every table carrying guests in the edition for the on-duty walkthrough."""
    event_row = event_book.event(conn, event)
    target_edition = edition or event_row["active_edition"]
    tables = conn.execute(
        """
        SELECT gp.hall AS hall, h.hall_name, gp.table_code,
               max(s.table_name) AS table_name
        FROM guest_places gp
        JOIN dining_halls h ON h.code = gp.hall
        LEFT JOIN seat_spots s
          ON s.hall = gp.hall AND s.table_code = gp.table_code
        WHERE gp.event=%s AND gp.edition=%s
        GROUP BY gp.hall, h.hall_name, gp.table_code
        ORDER BY gp.hall, gp.table_code
        """,
        (event, target_edition),
    ).fetchall()
    return {
        "event": event,
        "edition": target_edition,
        "active_edition": event_row["active_edition"],
        "tables": [
            review_table(conn, event, row["hall"], row["table_code"], target_edition)
            for row in tables
        ],
    }
