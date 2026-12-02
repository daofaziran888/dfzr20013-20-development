"""布置分区资料交换专用路由。

通用资源路由 /api/{module} 只承载同构 CRUD；复尺导入、更正、交付单幂等、
领料校验、返工重配和批次材料单导出都有独立领域语义，因此在此显式声明，
路由层只装配参数，业务判断全部落在 ZoneExchangeService。
"""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services.zone_exchange import ZoneExchangeError, zone_exchange_service

router = APIRouter(prefix="/api/zone_exchange", tags=["布置分区资料交换"])


class Result(BaseModel):
    ok: bool
    message: str
    data: dict[str, Any] | None = None


class UploadPayload(BaseModel):
    filename: str
    content: str = Field(description="复尺 CSV 原文：分区,测量项,实测尺寸,量具单位,复尺日期[,备注]")
    uploaded_by: str = ""


class CorrectionPayload(BaseModel):
    zone: str
    item: str
    value: float
    unit: str
    measured_on: str
    reason: str
    operator: str = ""


class IssuePayload(BaseModel):
    slip_id: int
    inventory_id: int
    quantity: int
    mode: Literal["相符直领", "现场锯短"]
    operator: str = ""
    cut_plan: str = ""


class ReworkPayload(BaseModel):
    issue_id: int
    action: Literal["返工锯改", "调领重配"]
    target_inventory_id: int | None = None
    reason: str
    operator: str = ""


def _fail(exc: ZoneExchangeError) -> Result:
    return Result(ok=False, message=str(exc))


@router.get("/snapshot", response_model=dict)
def snapshot() -> dict[str, Any]:
    """整模块快照：分区测量、交付单、库存、领料台账、返工单一屏可查。"""
    return zone_exchange_service.snapshot()


@router.post("/measurements/import", response_model=Result)
def import_measurements(payload: UploadPayload) -> Result:
    """场地人员上传实际复尺文件并导入，按分区生成/复用复尺交付单。"""
    try:
        data = zone_exchange_service.import_measurements(
            filename=payload.filename,
            content=payload.content,
            uploaded_by=payload.uploaded_by,
        )
    except ZoneExchangeError as exc:
        return _fail(exc)
    return Result(ok=True, message=data.pop("message"), data=data)


@router.post("/measurements/correction", response_model=Result)
def record_correction(payload: CorrectionPayload) -> Result:
    """场地方录入复尺更正；必须带独立说明，只影响后续领用。"""
    try:
        data = zone_exchange_service.record_correction(
            zone=payload.zone,
            item=payload.item,
            value=payload.value,
            unit=payload.unit,
            measured_on=payload.measured_on,
            reason=payload.reason,
            operator=payload.operator,
        )
    except ZoneExchangeError as exc:
        return _fail(exc)
    return Result(ok=True, message=data.pop("message"), data=data)


@router.post("/issues", response_model=Result)
def issue_material(payload: IssuePayload) -> Result:
    """布置工程按复尺交付单领料；服务端校验区位与尺寸。"""
    try:
        data = zone_exchange_service.issue_material(
            slip_id=payload.slip_id,
            inventory_id=payload.inventory_id,
            quantity=payload.quantity,
            mode=payload.mode,
            operator=payload.operator,
            cut_plan=payload.cut_plan,
        )
    except ZoneExchangeError as exc:
        return _fail(exc)
    return Result(ok=True, message=data["message"], data=data)


@router.post("/reworks", response_model=Result)
def create_rework(payload: ReworkPayload) -> Result:
    """已领错或尺寸失效的料安排返工锯改或调领重配，独立留痕。"""
    try:
        data = zone_exchange_service.create_rework(
            issue_id=payload.issue_id,
            action=payload.action,
            target_inventory_id=payload.target_inventory_id,
            reason=payload.reason,
            operator=payload.operator,
        )
    except ZoneExchangeError as exc:
        return _fail(exc)
    return Result(ok=True, message=data["message"], data=data)


@router.get("/batches/{batch_no}/export")
def export_batch(batch_no: str) -> StreamingResponse:
    """按复尺批次下载材料单（CSV），含要求尺寸、实际领用规格与返工重配。"""
    try:
        content = zone_exchange_service.export_batch_csv(batch_no)
    except ZoneExchangeError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return StreamingResponse(
        iter([content.encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="zone_exchange_{batch_no}.csv"'
        },
    )
