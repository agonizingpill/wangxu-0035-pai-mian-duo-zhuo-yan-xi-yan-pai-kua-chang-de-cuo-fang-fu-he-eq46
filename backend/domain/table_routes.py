"""逐桌布置复核与逐桌签开席接口。

主路径沿用本服务既有嵌套风格：
  GET  /banquets/{code}/halls/{hall}/tables/{table}/review   布置复核（只读）
  POST /banquets/{code}/halls/{hall}/tables/{table}/review   提交复核
  POST /banquets/{code}/halls/{hall}/tables/{table}/opening  逐桌签开席（admin）
  GET  /banquets/{code}/halls/{hall}/tables/{table}/opening  按厅桌回查开席单
  GET  /banquets/{code}/openings                            事件全部开席单

同时提供等价别名（check/verify/open、tables/{hall}/{table} 次序、
table-openings 集合、tables/{table}?hall= 形式），便于当班入口与外部复核脚本接入。
"""
from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain import placards, table_openings
from domain.contracts import (
    TableLayoutInput,
    TableOpeningCreateInput,
    TableOpeningInput,
    TablePlacardInput,
)

router = APIRouter(tags=["逐桌复核与开席单"])


def _sign_response(result):
    # 保留 {"created", "opening": {...}} 信封，同时把开席单字段平铺到顶层。
    content = jsonable_encoder({**result, **result["opening"]})
    return JSONResponse(
        status_code=201 if result["created"] else 200,
        content=content,
    )


# --------------------------------------------------------------------------- #
# 事件级总览
# --------------------------------------------------------------------------- #
@router.get("/banquets/{code}/table-reviews")
def review_all_tables(code: str, edition: int | None = None, _actor=Depends(allow())):
    with transaction() as conn:
        return table_openings.review_every_table(conn, code, edition)


@router.get("/banquets/{code}/openings")
def list_openings(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return table_openings.list_openings(conn, code)


@router.get("/banquets/{code}/table-openings")
def list_table_openings_alias(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return table_openings.list_openings(conn, code)


@router.post("/banquets/{code}/table-openings")
def create_table_opening_collection(code: str, body: TableOpeningCreateInput,
                                     actor=Depends(allow("admin"))):
    with transaction() as conn:
        result = table_openings.sign_table(
            conn, code, body.hall, body.table, body, actor["username"]
        )
    return _sign_response(result)


@router.get("/banquets/{code}/table-openings/{order_id}")
def get_table_opening(code: str, order_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        return table_openings.get_order(conn, code, order_id)


# --------------------------------------------------------------------------- #
# 厅 / 桌 主路径：复核
# --------------------------------------------------------------------------- #
@router.get("/banquets/{code}/halls/{hall}/tables/{table}/review")
@router.get("/banquets/{code}/halls/{hall}/tables/{table}/check")
@router.get("/banquets/{code}/halls/{hall}/tables/{table}/verify")
def table_review(code: str, hall: str, table: str, edition: int | None = None,
                 _actor=Depends(allow())):
    with transaction() as conn:
        return table_openings.review_table(conn, code, hall, table, edition)


@router.post("/banquets/{code}/halls/{hall}/tables/{table}/review")
@router.post("/banquets/{code}/halls/{hall}/tables/{table}/check")
@router.post("/banquets/{code}/halls/{hall}/tables/{table}/verify")
def table_review_submit(code: str, hall: str, table: str, edition: int | None = None,
                        _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return table_openings.review_table(conn, code, hall, table, edition)


# --------------------------------------------------------------------------- #
# 厅 / 桌 主路径：开席单签发与回查
# --------------------------------------------------------------------------- #
@router.post("/banquets/{code}/halls/{hall}/tables/{table}/opening")
@router.post("/banquets/{code}/halls/{hall}/tables/{table}/open")
def sign_table(code: str, hall: str, table: str, body: TableOpeningInput,
               actor=Depends(allow("admin"))):
    with transaction() as conn:
        result = table_openings.sign_table(conn, code, hall, table, body, actor["username"])
    return _sign_response(result)


@router.get("/banquets/{code}/halls/{hall}/tables/{table}/opening")
@router.get("/banquets/{code}/halls/{hall}/tables/{table}/open")
def table_opening(code: str, hall: str, table: str, _actor=Depends(allow())):
    with transaction() as conn:
        return table_openings.docket_for_table(conn, code, hall, table)


# --------------------------------------------------------------------------- #
# 布局与桌牌录入
# --------------------------------------------------------------------------- #
@router.post("/banquets/{code}/tables", status_code=201)
def register_table_layout(code: str, body: TableLayoutInput,
                          _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return placards.register_table_layout(conn, code, body)


@router.post("/banquets/{code}/table-placards", status_code=201)
def register_table_placard(code: str, body: TablePlacardInput,
                           _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return placards.register_table_placard(conn, code, body)


# --------------------------------------------------------------------------- #
# 路径次序别名：/banquets/{code}/tables/{hall}/{table}/...
# --------------------------------------------------------------------------- #
@router.get("/banquets/{code}/tables/{hall}/{table}/review")
@router.get("/banquets/{code}/tables/{hall}/{table}/check")
def table_review_alias(code: str, hall: str, table: str, edition: int | None = None,
                       _actor=Depends(allow())):
    with transaction() as conn:
        return table_openings.review_table(conn, code, hall, table, edition)


@router.get("/banquets/{code}/tables/{hall}/{table}/opening")
def table_opening_alias(code: str, hall: str, table: str, _actor=Depends(allow())):
    with transaction() as conn:
        return table_openings.docket_for_table(conn, code, hall, table)


@router.post("/banquets/{code}/tables/{hall}/{table}/opening")
def sign_table_alias(code: str, hall: str, table: str, body: TableOpeningInput,
                      actor=Depends(allow("admin"))):
    with transaction() as conn:
        result = table_openings.sign_table(conn, code, hall, table, body, actor["username"])
    return _sign_response(result)


# --------------------------------------------------------------------------- #
# 单桌路径别名：厅通过 ?hall= 或请求体 hall 给出
# --------------------------------------------------------------------------- #
@router.get("/banquets/{code}/tables/{table}/opening")
def table_opening_short(code: str, table: str, hall: str | None = None,
                        _actor=Depends(allow())):
    if not hall:
        raise DomainError(400, "hall query parameter is required for /tables/{table}/opening")
    with transaction() as conn:
        return table_openings.docket_for_table(conn, code, hall, table)


@router.post("/banquets/{code}/tables/{table}/opening")
def sign_table_short(code: str, table: str, body: TableOpeningInput,
                     hall: str | None = None, actor=Depends(allow("admin"))):
    hall_ref = hall or body.hall
    if not hall_ref:
        raise DomainError(400, "hall is required via ?hall= or request body")
    with transaction() as conn:
        result = table_openings.sign_table(conn, code, hall_ref, table, body, actor["username"])
    return _sign_response(result)
