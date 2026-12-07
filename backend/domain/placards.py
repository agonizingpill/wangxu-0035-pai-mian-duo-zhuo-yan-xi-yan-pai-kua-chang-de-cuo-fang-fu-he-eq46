"""Register guest placards and table signs and retain physical sightings."""
from core.errors import DomainError
from domain.event_book import editable
from domain.hall_directory import resolve_table, validate_spot


def register(conn, event, body):
    record = editable(conn, event)
    if (body.kind or "guest") == "table":
        return register_table_placard(conn, event, body)
    guest = conn.execute(
        "SELECT 1 FROM guest_places WHERE event=%s AND edition=%s AND guest_code=%s",
        (event, record["active_edition"], body.guest_code),
    ).fetchone()
    if guest is None:
        raise DomainError(409, "Placard requires a guest on the current roster")
    return conn.execute(
        "INSERT INTO physical_placards(code,event,guest_code,kind) VALUES (%s,%s,%s,'guest') RETURNING *",
        (body.code, event, body.guest_code),
    ).fetchone()


def register_table_placard(conn, event, body):
    """Register the one table sign (桌牌) that labels a home hall/table."""
    table, hall = resolve_table(conn, event, body.hall, body.table_ref())
    return conn.execute(
        """
        INSERT INTO physical_placards(code,event,guest_code,kind,home_hall,home_table)
        VALUES (%s,%s,NULL,'table',%s,%s) RETURNING *
        """,
        (body.code, event, hall["code"], table["table_code"]),
    ).fetchone()


def register_table_layout(conn, event, body):
    hall = conn.execute(
        "SELECT code FROM dining_halls WHERE code=%s AND event=%s", (body.hall, event)
    ).fetchone()
    if not hall:
        raise DomainError(404, "Hall does not serve this banquet")
    table_name = body.table_name or body.table
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO seat_spots(hall,seat,table_name,table_code)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT (hall,table_code,seat) DO UPDATE SET table_name=EXCLUDED.table_name
            """,
            [(body.hall, seat, table_name, body.table) for seat in body.seats],
        )
    return {"event": event, "hall": body.hall, "table": body.table,
            "table_name": table_name, "seats": list(body.seats)}


def card(conn, code):
    result = conn.execute("SELECT * FROM physical_placards WHERE code=%s", (code,)).fetchone()
    if not result:
        raise DomainError(404, "Physical placard not found")
    return result


def sight(conn, code, reading, actor):
    item = card(conn, code)
    editable(conn, item["event"])
    observed_table = None
    if reading.observed_hall is not None:
        table_ref = reading.table_ref()
        if reading.observed_seat is not None:
            spot = validate_spot(
                conn, item["event"], reading.observed_hall, reading.observed_seat, table_ref
            )
            observed_table = spot["table_code"]
        else:
            table, _hall = resolve_table(
                conn, item["event"], reading.observed_hall, table_ref
            )
            observed_table = table["table_code"]
    return conn.execute(
        """
        INSERT INTO placard_sightings
            (placard,witness_ref,observed_hall,observed_table,observed_seat,seen_by)
        VALUES (%s,%s,%s,%s,%s,%s) RETURNING *
        """,
        (code, reading.witness_ref, reading.observed_hall, observed_table,
         reading.observed_seat, actor),
    ).fetchone()
