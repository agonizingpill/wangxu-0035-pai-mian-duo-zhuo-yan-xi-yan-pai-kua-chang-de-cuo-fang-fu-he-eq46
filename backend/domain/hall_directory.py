"""Resolve numbered spots within a specific room and table.

Table codes and in-table seat codes repeat across halls and across tables in
the same hall, so every lookup is scoped by (event, hall, table, seat).
"""
from core.errors import DomainError


def get_hall(conn, event, hall_ref):
    """Resolve a hall by its code (or Chinese display name)."""
    hall = conn.execute(
        """
        SELECT code, hall_name FROM dining_halls
        WHERE event=%s AND (code=%s OR hall_name=%s)
        """,
        (event, hall_ref, hall_ref),
    ).fetchone()
    if not hall:
        raise DomainError(404, "Hall does not serve this banquet")
    return hall


def resolve_table(conn, event, hall_ref, table_ref):
    """Resolve a table inside a hall by table_code or table display name."""
    hall = get_hall(conn, event, hall_ref)
    rows = conn.execute(
        """
        SELECT DISTINCT s.table_code, s.table_name
        FROM seat_spots s
        WHERE s.hall=%s AND (s.table_code=%s OR s.table_name=%s)
        ORDER BY s.table_code
        """,
        (hall["code"], table_ref, table_ref),
    ).fetchall()
    if not rows:
        raise DomainError(404, f"Table {table_ref!r} is not laid out in hall {hall['code']}")
    exact = [row for row in rows if row["table_code"] == table_ref]
    return (exact[0] if exact else rows[0]), hall


def validate_spot(conn, event, hall, seat, table_ref=None):
    """Validate a seat spot and return its canonical row.

    With ``table_ref`` the full (hall, table, seat) identity is checked.
    Without it, legacy callers may resolve (hall, seat) when that seat code is
    unique inside the hall; repeated seat numbers across tables require the
    explicit table reference.
    """
    if table_ref is not None:
        table, _hall = resolve_table(conn, event, hall, table_ref)
        spot = conn.execute(
            """
            SELECT s.* FROM seat_spots s
            JOIN dining_halls h ON s.hall=h.code
            WHERE h.event=%s AND s.hall=%s AND s.table_code=%s AND s.seat=%s
            """,
            (event, hall, table["table_code"], seat),
        ).fetchone()
        if not spot:
            raise DomainError(409, f"Seat {seat} does not exist at table {table['table_code']} in hall {hall}")
        return spot

    spots = conn.execute(
        """
        SELECT s.* FROM seat_spots s JOIN dining_halls h ON s.hall=h.code
        WHERE h.event=%s AND s.hall=%s AND s.seat=%s
        ORDER BY s.table_code
        """,
        (event, hall, seat),
    ).fetchall()
    if not spots:
        raise DomainError(409, "Seat code does not exist in this banquet hall")
    if len(spots) > 1:
        raise DomainError(
            409,
            f"Seat {seat} is reused by multiple tables in hall {hall}; specify the table",
        )
    return spots[0]


def layout(conn, event):
    return conn.execute(
        """
        SELECT h.code AS hall, h.hall_name, s.table_code, s.table_name, s.seat
        FROM dining_halls h
        JOIN seat_spots s ON s.hall=h.code
        WHERE h.event=%s ORDER BY h.code, s.table_code, s.seat
        """,
        (event,),
    ).fetchall()
