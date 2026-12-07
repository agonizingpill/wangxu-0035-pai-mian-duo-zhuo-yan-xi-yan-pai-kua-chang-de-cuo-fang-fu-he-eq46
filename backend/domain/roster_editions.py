"""Publish a new guest placement edition and pin floor checks to its exact version."""
from core.errors import DomainError
from domain.event_book import editable
from domain.hall_directory import validate_spot


def activate(conn, code, payload, actor):
    event = editable(conn, code)
    if payload.previous_edition != event["active_edition"]:
        raise DomainError(409, "Guest roster changed; reload the active edition first")
    guests = {place.guest_code for place in payload.places}
    if len(guests) != len(payload.places):
        raise DomainError(409, "Guest appears twice in the same edition")

    resolved = []
    spots = set()
    for place in payload.places:
        spot = validate_spot(conn, code, place.hall, place.seat, place.table_ref())
        table_code = spot["table_code"]
        spot_key = (place.hall, table_code, place.seat)
        if spot_key in spots:
            raise DomainError(409, "Hall, table or seat appears twice in the same edition")
        spots.add(spot_key)
        resolved.append((place, table_code))

    edition = event["active_edition"] + 1
    record = conn.execute(
        """
        INSERT INTO roster_editions(event,edition,source_ref,recorded_by)
        VALUES (%s,%s,%s,%s) RETURNING *
        """, (code, edition, payload.source_ref, actor),
    ).fetchone()
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO guest_places(event,edition,guest_code,placard_text,hall,table_code,seat)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            """,
            [(code, edition, place.guest_code, place.placard_text, place.hall, table_code, place.seat)
             for place, table_code in resolved],
        )
    conn.execute("UPDATE banquet_events SET active_edition=%s WHERE code=%s", (edition, code))
    return record


def places(conn, code, edition):
    return conn.execute(
        """
        SELECT guest_code,placard_text,hall,table_code,seat
        FROM guest_places WHERE event=%s AND edition=%s
        ORDER BY hall,table_code,seat
        """, (code, edition),
    ).fetchall()
