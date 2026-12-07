"""Assess current detected placard position against the operative edition."""
from domain.contracts import CardStatus
from domain.roster_editions import places


def for_event(conn, event, edition):
    layout = {row["guest_code"]: row for row in places(conn, event, edition)}
    physical = conn.execute(
        """
        SELECT p.code AS placard,p.guest_code,s.id AS sighting_id,
               s.observed_hall,s.observed_table,s.observed_seat,s.witness_ref
        FROM physical_placards p LEFT JOIN LATERAL (
            SELECT id,observed_hall,observed_table,observed_seat,witness_ref FROM placard_sightings
            WHERE placard=p.code ORDER BY id DESC LIMIT 1
        ) s ON TRUE WHERE p.event=%s AND p.kind='guest' ORDER BY p.guest_code
        """, (event,),
    ).fetchall()
    observed = {row["guest_code"]: row for row in physical if row["guest_code"]}
    return [compare(expected=layout.get(code), found=observed.get(code), code=code)
            for code in sorted(layout.keys() | observed.keys())]


def compare(expected, found, code):
    where_hall = found["observed_hall"] if found else None
    where_table = found["observed_table"] if found else None
    where_seat = found["observed_seat"] if found else None
    if expected and where_hall is None:
        flag = CardStatus.MISSING
    elif where_hall is None:
        flag = CardStatus.STORED
    elif not expected:
        flag = CardStatus.UNASSIGNED
    elif expected["hall"] != where_hall:
        flag = CardStatus.WRONG_HALL
    elif expected["table_code"] != where_table:
        # 同厅不同桌、桌内座号相同也不能顶替。
        flag = CardStatus.WRONG_TABLE
    elif expected["seat"] != where_seat:
        flag = CardStatus.WRONG_SEAT
    else:
        flag = CardStatus.EXPECTED
    return {"guest_code": code, "expected": expected, "found": found, "status": flag}
