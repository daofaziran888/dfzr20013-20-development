"""布置分区资料交换领域服务。

场地面审没有给布置班组接收场地复尺表的入口，本模块补上这条资料交换链路：

1. 场地人员上传实际复尺文件，服务端解析成分区测量记录（按分区、按测量项）。
2. 每个分区的一次测量生成且只生成一张「可领料」复尺交付单；同一分区同一次测量
   重传不会创建第二张可领料交付单（幂等）。
3. 布置工程按复尺交付单领料时，校验区位与尺寸；尺寸不符只允许两条合法出路：
   现场锯短（原板仍可合法加工）或调领成品（重配）。
4. 复尺更正只影响后续领用：已领料批次冻结实际领走的规格，旧交付单关闭，
   返工或补领必须带独立说明，另开返工/重配单，绝不静默改写历史。
5. 每个分区的尺寸、量具单位、复尺日期、来源文件都可追溯；尺寸数值与量具单位
   分两列存放，厘米和米不允许混进同一尺寸列。

存储复用通用仓库的 modules 表：zone_exchange 模块下保存一组带 type 的类型化记录，
所有写操作都在 store.edit 同一事务内完成。
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import date
from typing import Any

from app.store import store

MODULE = "zone_exchange"

# 支持的量具单位 -> 归一化到厘米的换算率。尺寸数值与单位始终分两列，
# 归一化值只用于匹配，不替代原始录入。
UNIT_TO_CM: dict[str, float] = {
    "厘米": 1.0,
    "cm": 1.0,
    "CM": 1.0,
    "毫米": 0.1,
    "mm": 0.1,
    "米": 100.0,
    "m": 100.0,
}

# 交付单状态
SLIP_OPEN = "可领料"
SLIP_CLOSED = "已更正关闭"
SLIP_DONE = "已领完"

# 领料方式
ISSUE_DIRECT = "相符直领"
ISSUE_CUT = "现场锯短"
ISSUE_REWORK = "返工重配"

RECORD_TYPES = (
    "file_upload",
    "measurement",
    "delivery_slip",
    "inventory",
    "issue_record",
    "rework_order",
)


class ZoneExchangeError(ValueError):
    """业务校验失败，消息直接展示给班组和场地人员。"""


class ZoneExchangeService:
    """布置分区资料交换的全部领域逻辑；路由层只做参数装配，不做业务判断。"""

    MODULE = MODULE

    # ------------------------------------------------------------------ 读取
    def _all(self) -> list[dict[str, Any]]:
        return store.rows(MODULE)

    def _by_type(self, record_type: str) -> list[dict[str, Any]]:
        return [row for row in self._all() if row.get("type") == record_type]

    def _find(self, record_type: str, record_id: int) -> dict[str, Any] | None:
        return next(
            (row for row in self._by_type(record_type) if row["id"] == record_id),
            None,
        )

    def _next_id(self, rows: list[dict[str, Any]]) -> int:
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def _next_batch_no(self, rows: list[dict[str, Any]], prefix: str) -> str:
        existing = [
            int(str(row["batch_no"]).split("-")[-1])
            for row in rows
            if str(row.get("batch_no", "")).startswith(prefix)
            and str(row["batch_no"]).split("-")[-1].isdigit()
        ]
        return f"{prefix}-{max(existing, default=0) + 1:03d}"

    def snapshot(self) -> dict[str, Any]:
        """整模块状态：分区测量、交付单、库存、领料台账、返工单一屏可查。"""
        measurements = self._by_type("measurement")
        slips = self._by_type("delivery_slip")
        inventory = self._by_type("inventory")
        issues = self._by_type("issue_record")
        reworks = self._by_type("rework_order")
        files = self._by_type("file_upload")
        return {
            "module": MODULE,
            "zones": sorted({m["zone"] for m in measurements}),
            "files": files,
            "measurements": measurements,
            "delivery_slips": slips,
            "inventory": inventory,
            "issue_records": issues,
            "rework_orders": reworks,
            "stats": {
                "分区数": len({m["zone"] for m in measurements}),
                "复尺文件数": len(files),
                "可领料交付单": sum(1 for s in slips if s["status"] == SLIP_OPEN),
                "已更正关闭交付单": sum(1 for s in slips if s["status"] == SLIP_CLOSED),
                "库存件数": len(inventory),
                "可发库存": sum(1 for i in inventory if i["status"] == "在库可发"),
                "已领料条数": len(issues),
                "返工重配单": len(reworks),
            },
        }

    # ------------------------------------------------------------ 复尺文件导入
    @staticmethod
    def _normalize_unit(unit: str) -> str:
        token = (unit or "").strip()
        if token not in UNIT_TO_CM:
            raise ZoneExchangeError(
                f"量具单位「{unit}」不受支持，仅支持厘米/毫米/米（cm/mm/m）"
            )
        # 统一回中文规范单位，避免同一列出现 cm 与 厘米 两种写法
        if token.lower() == "cm":
            return "厘米"
        if token.lower() == "mm":
            return "毫米"
        return "米" if token == "m" else token

    def _parse_upload(self, content: str) -> list[dict[str, Any]]:
        """解析复尺 CSV：分区,测量项,实测尺寸,量具单位,复尺日期[,备注]。

        尺寸数值与量具单位必须分两列；同一分区同一测量项的单位必须一致，
        厘米和米不能混进同一尺寸列。
        """
        text = (content or "").strip().lstrip("﻿")
        if not text:
            raise ZoneExchangeError("复尺文件内容为空，无法导入")
        reader = csv.reader(io.StringIO(text))
        rows = [row for row in reader if any(cell.strip() for cell in row)]
        if len(rows) < 2:
            raise ZoneExchangeError("复尺文件缺少表头或数据行，至少需要一行实测记录")
        header = [cell.strip() for cell in rows[0]]
        required = ["分区", "测量项", "实测尺寸", "量具单位", "复尺日期"]
        missing = [name for name in required if name not in header]
        if missing:
            raise ZoneExchangeError(f"复尺文件缺少列：{'、'.join(missing)}")
        index = {name: header.index(name) for name in required}
        parsed: list[dict[str, Any]] = []
        seen: dict[tuple[str, str], str] = {}
        for line_no, row in enumerate(rows[1:], start=2):
            try:
                zone = row[index["分区"]].strip()
                item = row[index["测量项"]].strip()
                raw_value = row[index["实测尺寸"]].strip()
                unit = self._normalize_unit(row[index["量具单位"]])
                measured_on = row[index["复尺日期"]].strip()
            except IndexError:
                raise ZoneExchangeError(f"第 {line_no} 行列数不足，无法解析")
            if not zone or not item:
                raise ZoneExchangeError(f"第 {line_no} 行缺少分区或测量项")
            try:
                value = float(raw_value)
                if value <= 0:
                    raise ValueError
            except ValueError:
                raise ZoneExchangeError(
                    f"第 {line_no} 行实测尺寸「{raw_value}」不是正数；"
                    "尺寸列只放数值，单位放在量具单位列，禁止把厘米和米写进同一列"
                )
            try:
                date.fromisoformat(measured_on)
            except ValueError:
                raise ZoneExchangeError(
                    f"第 {line_no} 行复尺日期「{measured_on}」应为 YYYY-MM-DD"
                )
            key = (zone, item)
            if key in seen and seen[key] != unit:
                raise ZoneExchangeError(
                    f"分区「{zone}」测量项「{item}」同列出现 {seen[key]} 与 {unit} "
                    "两种量具单位，厘米和米不能混用成同一列尺寸"
                )
            seen[key] = unit
            parsed.append(
                {
                    "zone": zone,
                    "item": item,
                    "value": value,
                    "unit": unit,
                    "value_cm": round(value * UNIT_TO_CM[unit], 4),
                    "measured_on": measured_on,
                    "remark": row[header.index("备注")].strip()
                    if "备注" in header and len(row) > header.index("备注")
                    else "",
                }
            )
        return parsed

    def import_measurements(
        self, *, filename: str, content: str, uploaded_by: str
    ) -> dict[str, Any]:
        """上传并导入复尺文件，返回本次导入结论（含更正/重传/新建判定）。"""
        filename = (filename or "").strip() or "未命名复尺文件.csv"
        digest = hashlib.sha256((content or "").encode("utf-8")).hexdigest()
        parsed = self._parse_upload(content)
        with store.edit(MODULE):
            rows = self._all()
            # 规则：同一分区同一次测量重传，不创建第二张可领料交付单。
            duplicate = next(
                (
                    f
                    for f in self._by_type("file_upload")
                    if f["file_hash"] == digest
                ),
                None,
            )
            file_id = self._next_id(rows)
            upload = {
                "id": file_id,
                "type": "file_upload",
                "filename": filename,
                "file_hash": digest,
                "uploaded_by": uploaded_by or "场地人员",
                "uploaded_on": date.today().isoformat(),
                "row_count": len(parsed),
                "duplicate_of": duplicate["id"] if duplicate else None,
            }
            rows.append(upload)

            batch_no = self._next_batch_no(rows, "RC")
            created_slips: list[dict[str, Any]] = []
            corrections: list[dict[str, Any]] = []
            replayed: list[dict[str, Any]] = []
            for line in parsed:
                # 找该分区+测量项的最近一次测量
                history = [
                    m
                    for m in self._by_type("measurement")
                    if m["zone"] == line["zone"] and m["item"] == line["item"]
                ]
                latest = max(history, key=lambda m: m["id"], default=None)
                if latest is not None and latest["value_cm"] == line["value_cm"]:
                    # 同值重传：只留上传痕迹，复用既有交付单，不新建可领料单。
                    replayed.append(
                        {
                            "zone": line["zone"],
                            "item": line["item"],
                            "existing_slip_id": latest["slip_id"],
                        }
                    )
                    continue

                measurement_id = self._next_id(rows)
                measurement = {
                    "id": measurement_id,
                    "type": "measurement",
                    "batch_no": batch_no,
                    "zone": line["zone"],
                    "item": line["item"],
                    "value": line["value"],
                    "unit": line["unit"],
                    "value_cm": line["value_cm"],
                    "measured_on": line["measured_on"],
                    "source_file_id": file_id,
                    "source_filename": filename,
                    "remark": line["remark"],
                    "supersedes_id": latest["id"] if latest else None,
                    "slip_id": None,
                }
                rows.append(measurement)

                # 更正：关闭同分区同测量项上一张仍可领料的交付单（已领记录冻结）。
                if latest is not None:
                    old_slip = next(
                        (
                            s
                            for s in self._by_type("delivery_slip")
                            if s["id"] == latest["slip_id"]
                        ),
                        None,
                    )
                    if old_slip and old_slip["status"] == SLIP_OPEN:
                        old_slip["status"] = SLIP_CLOSED
                        old_slip["closed_reason"] = (
                            f"被批次 {batch_no} 更正：{line['zone']}·{line['item']} "
                            f"由 {latest['value']}{latest['unit']} "
                            f"更正为 {line['value']}{line['unit']}"
                        )
                    corrections.append(
                        {
                            "zone": line["zone"],
                            "item": line["item"],
                            "from": f"{latest['value']}{latest['unit']}",
                            "to": f"{line['value']}{line['unit']}",
                            "previous_measurement_id": latest["id"],
                        }
                    )

                slip_id = self._next_id(rows)
                slip = {
                    "id": slip_id,
                    "type": "delivery_slip",
                    "slip_no": f"FCD-{slip_id:04d}",
                    "batch_no": batch_no,
                    "zone": line["zone"],
                    "item": line["item"],
                    "required_value": line["value"],
                    "required_unit": line["unit"],
                    "required_cm": line["value_cm"],
                    "measured_on": line["measured_on"],
                    "source_file_id": file_id,
                    "source_filename": filename,
                    "status": SLIP_OPEN,
                    "measurement_id": measurement_id,
                    "supersedes_slip_id": latest["slip_id"] if latest else None,
                    "closed_reason": "",
                }
                measurement["slip_id"] = slip_id
                rows.append(slip)
                created_slips.append(slip)

            return {
                "ok": True,
                "message": self._format_import_message(
                    filename, duplicate, created_slips, corrections, replayed
                ),
                "batch_no": batch_no,
                "file_id": file_id,
                "duplicate_upload": bool(duplicate),
                "created_slip_ids": [s["id"] for s in created_slips],
                "corrections": corrections,
                "replayed": replayed,
            }

    @staticmethod
    def _format_import_message(
        filename: str,
        duplicate: dict[str, Any] | None,
        created_slips: list[dict[str, Any]],
        corrections: list[dict[str, Any]],
        replayed: list[dict[str, Any]],
    ) -> str:
        parts = [f"复尺文件「{filename}」导入完成"]
        if duplicate:
            parts.append(
                f"检测到相同内容文件（上传记录 {duplicate['id']}），重传未重复建单"
            )
        if replayed:
            parts.append(f"{len(replayed)} 条同值测量复用原交付单")
        if corrections:
            parts.append(f"触发 {len(corrections)} 处更正，旧交付单已关闭、已领料规格冻结")
        parts.append(f"新建可领料交付单 {len(created_slips)} 张")
        return "；".join(parts)

    # ------------------------------------------------------------ 复尺更正手工录入
    def record_correction(
        self,
        *,
        zone: str,
        item: str,
        value: float,
        unit: str,
        measured_on: str,
        reason: str,
        operator: str,
    ) -> dict[str, Any]:
        """场地方录入复尺更正；必须带独立更正说明，影响范围仅限后续领用。"""
        zone = (zone or "").strip()
        item = (item or "").strip()
        reason = (reason or "").strip()
        if not zone or not item:
            raise ZoneExchangeError("更正必须指明分区和测量项")
        if not reason:
            raise ZoneExchangeError("复尺更正必须填写独立更正说明")
        try:
            numeric = float(value)
            if numeric <= 0:
                raise ValueError
        except (TypeError, ValueError):
            raise ZoneExchangeError("更正尺寸必须是正数数值，单位单独选择")
        try:
            date.fromisoformat(measured_on)
        except (TypeError, ValueError):
            raise ZoneExchangeError("复尺日期应为 YYYY-MM-DD")
        norm_unit = self._normalize_unit(unit)
        content = (
            "分区,测量项,实测尺寸,量具单位,复尺日期,备注\n"
            f"{zone},{item},{numeric},{norm_unit},{measured_on},"
            f"手工更正：{reason}\n"
        )
        filename = f"复尺更正-{zone}-{item}-{measured_on}.csv"
        result = self.import_measurements(
            filename=filename, content=content, uploaded_by=operator or "场地人员"
        )
        if not result["corrections"] and not result["created_slip_ids"]:
            raise ZoneExchangeError(
                "更正尺寸与现行复尺一致，未产生新版本；如确需重传请直接上传复尺文件"
            )
        result["message"] = f"更正已录入（说明：{reason}）。{result['message']}"
        return result

    # ------------------------------------------------------------ 领料（含校验）
    def issue_material(
        self,
        *,
        slip_id: int,
        inventory_id: int,
        quantity: int,
        mode: str,
        operator: str,
        cut_plan: str = "",
    ) -> dict[str, Any]:
        """布置工程按复尺交付单领料；校验区位与尺寸，记录实际领走规格。"""
        if mode not in (ISSUE_DIRECT, ISSUE_CUT):
            raise ZoneExchangeError(
                f"领料方式「{mode}」不合法，应为 {ISSUE_DIRECT} 或 {ISSUE_CUT}；"
                f"成品调领请走「{ISSUE_REWORK}」流程"
            )
        try:
            qty = int(quantity)
        except (TypeError, ValueError):
            raise ZoneExchangeError("领料数量必须是整数")
        if qty <= 0:
            raise ZoneExchangeError("领料数量必须大于 0")
        cut_plan = (cut_plan or "").strip()
        with store.edit(MODULE):
            slip = self._find("delivery_slip", slip_id)
            if slip is None:
                raise ZoneExchangeError(f"复尺交付单 {slip_id} 不存在")
            if slip["status"] != SLIP_OPEN:
                raise ZoneExchangeError(
                    f"交付单 {slip['slip_no']} 状态为「{slip['status']}」，不能再领料；"
                    "更正只影响后续领用，请使用最新可领料交付单"
                )
            stock = self._find("inventory", inventory_id)
            if stock is None:
                raise ZoneExchangeError(f"库存件 {inventory_id} 不存在")
            if stock["status"] != "在库可发":
                raise ZoneExchangeError(
                    f"库存件 {stock['part_no']} 当前状态「{stock['status']}」，不可发料"
                )
            available = int(stock["available_qty"])
            if qty > available:
                raise ZoneExchangeError(
                    f"库存件 {stock['part_no']} 可发数量仅 {available}，申请 {qty} 不足"
                )

            # 区位校验：库存件限定使用分区，必须与交付单分区相符。
            if stock["zone"] != slip["zone"]:
                raise ZoneExchangeError(
                    f"区位不符：交付单 {slip['slip_no']} 用于「{slip['zone']}」，"
                    f"库存件 {stock['part_no']} 归属「{stock['zone']}」，禁止跨区领料"
                )
            # 测量项/材料类别校验
            if stock["item"] != slip["item"]:
                raise ZoneExchangeError(
                    f"材料类别不符：交付单要求「{slip['item']}」，"
                    f"库存件为「{stock['item']}」"
                )

            stock_cm = float(stock["spec_cm"])
            required_cm = float(slip["required_cm"])
            fit = abs(stock_cm - required_cm) < 1e-6
            if mode == ISSUE_DIRECT:
                if not fit:
                    raise ZoneExchangeError(
                        f"尺寸不符：交付单要求 {slip['required_value']}{slip['required_unit']}"
                        f"（{required_cm:g} 厘米），库存件 {stock['part_no']} 为 "
                        f"{stock['spec_value']}{stock['spec_unit']}（{stock_cm:g} 厘米）；"
                        "不能按相符直领，请改走现场锯短或申请返工重配"
                    )
            else:  # 现场锯短：只允许大板锯短，不允许小板拉长
                if stock_cm < required_cm:
                    raise ZoneExchangeError(
                        f"尺寸不足：库存件 {stock['part_no']}（{stock_cm:g} 厘米）"
                        f"小于交付尺寸（{required_cm:g} 厘米），无法锯短补足，请调领成品"
                    )
                if not cut_plan:
                    raise ZoneExchangeError(
                        "现场锯短必须填写独立锯改说明（下料尺寸、切除量、班组确认人）"
                    )

            rows = self._all()
            issue_id = self._next_id(rows)
            issue = {
                "id": issue_id,
                "type": "issue_record",
                "issue_no": f"LL-{issue_id:04d}",
                "slip_id": slip_id,
                "slip_no": slip["slip_no"],
                "batch_no": slip["batch_no"],
                "zone": slip["zone"],
                "item": slip["item"],
                "inventory_id": inventory_id,
                "part_no": stock["part_no"],
                "grade": stock["grade"],
                # 冻结实际领走的规格，后续更正不改写本条
                "issued_spec_value": stock["spec_value"],
                "issued_spec_unit": stock["spec_unit"],
                "issued_spec_cm": stock_cm,
                "required_cm": required_cm,
                "quantity": qty,
                "mode": mode,
                "cut_plan": cut_plan,
                "operator": operator or "搭建班组",
                "issued_on": date.today().isoformat(),
            }
            rows.append(issue)
            stock["available_qty"] = available - qty
            if stock["available_qty"] == 0:
                stock["status"] = "已发完"

            remaining = self._slip_remaining(slip)
            if remaining <= 0:
                slip["status"] = SLIP_DONE
            return {
                "ok": True,
                "message": (
                    f"已按「{mode}」领用 {stock['part_no']} ×{qty}，"
                    f"实际规格 {issue['issued_spec_value']}{issue['issued_spec_unit']} 已冻结，"
                    f"交付单 {slip['slip_no']} 剩余可领 {max(remaining, 0)}"
                ),
                "issue": issue,
            }

    def _slip_remaining(self, slip: dict[str, Any]) -> int:
        """交付单剩余可领数量 = 计划数量 - 该单已领数量（含锯短/重配出库）。"""
        plan_qty = int(slip.get("plan_qty", 0))
        issued = sum(
            int(r["quantity"])
            for r in self._by_type("issue_record")
            if r["slip_id"] == slip["id"]
        ) + sum(
            int(r["quantity"])
            for r in self._by_type("rework_order")
            if r["slip_id"] == slip["id"] and r["status"] == "已重配出库"
        )
        return plan_qty - issued

    # ------------------------------------------------------------ 返工 / 重配
    def create_rework(
        self,
        *,
        issue_id: int,
        action: str,
        target_inventory_id: int | None,
        reason: str,
        operator: str,
    ) -> dict[str, Any]:
        """已领错或尺寸失效的料走独立返工/重配单，不改写原领料记录。

        action=返工锯改：对已领件现场返工，记录锯改后尺寸。
        action=调领重配：调领相符成品，原领件退回仓库或隔离，新件走重配出库。
        """
        reason = (reason or "").strip()
        if not reason:
            raise ZoneExchangeError("返工或补领必须填写独立说明")
        if action not in ("返工锯改", "调领重配"):
            raise ZoneExchangeError("返工类型应为「返工锯改」或「调领重配」")
        with store.edit(MODULE):
            original = self._find("issue_record", issue_id)
            if original is None:
                raise ZoneExchangeError(f"领料记录 {issue_id} 不存在")
            original_slip = self._find("delivery_slip", original["slip_id"])
            # 返工/重配的合格基准是该分区该测量项「最新一次」复尺交付单
            # （更正后现行尺寸），而不是已冻结的历史交付单。
            effective_slip = max(
                (
                    s
                    for s in self._by_type("delivery_slip")
                    if s["zone"] == original["zone"] and s["item"] == original["item"]
                ),
                key=lambda s: s["measurement_id"],
                default=None,
            )
            if effective_slip is None:
                raise ZoneExchangeError("该分区没有可用的复尺交付单作为返工基准")
            required_cm = float(effective_slip["required_cm"])
            rows = self._all()
            rework_id = self._next_id(rows)
            rework = {
                "id": rework_id,
                "type": "rework_order",
                "rework_no": f"FG-{rework_id:04d}",
                "issue_id": issue_id,
                "issue_no": original["issue_no"],
                "slip_id": original_slip["id"],
                "slip_no": original_slip["slip_no"],
                "effective_slip_id": effective_slip["id"],
                "effective_slip_no": effective_slip["slip_no"],
                "batch_no": original["batch_no"],
                "zone": original["zone"],
                "item": original["item"],
                "original_part_no": original["part_no"],
                "original_spec": (
                    f"{original['issued_spec_value']}{original['issued_spec_unit']}"
                ),
                "action": action,
                "reason": reason,
                "operator": operator or "搭建班组",
                "created_on": date.today().isoformat(),
                "status": "待处理",
                "replacement_part_no": "",
                "replacement_spec": "",
                "quantity": int(original["quantity"]),
            }

            if action == "返工锯改":
                # 原板合法锯短到现行交付尺寸，不产生新出库件
                if float(original["issued_spec_cm"]) < required_cm:
                    raise ZoneExchangeError(
                        "原领件尺寸已小于现行复尺尺寸，无法锯改，请改走调领重配"
                    )
                rework["status"] = "已返工"
                rework["finished_spec_cm"] = required_cm
                rework["finished_spec"] = f"{required_cm:g}厘米"
            else:
                if target_inventory_id is None:
                    raise ZoneExchangeError("调领重配必须指定目标成品库存件")
                target = self._find("inventory", target_inventory_id)
                if target is None:
                    raise ZoneExchangeError(f"目标库存件 {target_inventory_id} 不存在")
                if (
                    target["zone"] != effective_slip["zone"]
                    or target["item"] != effective_slip["item"]
                ):
                    raise ZoneExchangeError("重配件区位或材料类别与现行交付单不符")
                if abs(float(target["spec_cm"]) - required_cm) >= 1e-6:
                    raise ZoneExchangeError(
                        f"重配件 {target['part_no']} 尺寸 "
                        f"{target['spec_value']}{target['spec_unit']} 与现行交付单 "
                        f"{effective_slip['slip_no']} 要求 "
                        f"{effective_slip['required_value']}{effective_slip['required_unit']} 不符"
                    )
                qty = int(original["quantity"])
                if int(target["available_qty"]) < qty:
                    raise ZoneExchangeError(
                        f"重配件 {target['part_no']} 库存不足，需要 {qty}，"
                        f"可发 {target['available_qty']}"
                    )
                target["available_qty"] = int(target["available_qty"]) - qty
                if target["available_qty"] == 0:
                    target["status"] = "已发完"
                rework["status"] = "已重配出库"
                rework["replacement_part_no"] = target["part_no"]
                rework["replacement_spec"] = (
                    f"{target['spec_value']}{target['spec_unit']}"
                )
                rework["target_inventory_id"] = target["id"]
                # 原领件隔离待退，不动原领料台账的实际规格
                original_stock = self._find("inventory", original["inventory_id"])
                if original_stock is not None:
                    original_stock["status"] = "隔离待退"
            rows.append(rework)
            return {
                "ok": True,
                "message": (
                    f"返工单 {rework['rework_no']} 已开立（{action}），原领料 "
                    f"{original['issue_no']} 的实际规格保持不变"
                ),
                "rework": rework,
            }

    # ------------------------------------------------------------ 批次材料单导出
    def batch_material_rows(self, batch_no: str) -> list[dict[str, Any]]:
        """按复尺批次汇总材料单：交付要求 + 实际领用 + 返工重配，全部可追溯。"""
        slips = [s for s in self._by_type("delivery_slip") if s["batch_no"] == batch_no]
        if not slips:
            raise ZoneExchangeError(f"复尺批次 {batch_no} 不存在")
        issues = [
            r for r in self._by_type("issue_record") if r["batch_no"] == batch_no
        ]
        reworks = [
            r for r in self._by_type("rework_order") if r["batch_no"] == batch_no
        ]
        lines: list[dict[str, Any]] = []
        for slip in slips:
            slip_issues = [i for i in issues if i["slip_id"] == slip["id"]]
            slip_reworks = [r for r in reworks if r["slip_id"] == slip["id"]]
            lines.append(
                {
                    "复尺批次": batch_no,
                    "交付单号": slip["slip_no"],
                    "分区": slip["zone"],
                    "测量项": slip["item"],
                    "要求尺寸数值": slip["required_value"],
                    "量具单位": slip["required_unit"],
                    "要求尺寸(厘米)": slip["required_cm"],
                    "复尺日期": slip["measured_on"],
                    "来源文件": slip["source_filename"],
                    "交付单状态": slip["status"],
                    "计划数量": slip.get("plan_qty", ""),
                    "已领数量": sum(int(i["quantity"]) for i in slip_issues),
                    "实际领用规格": "；".join(
                        f"{i['part_no']} {i['issued_spec_value']}{i['issued_spec_unit']}"
                        f"×{i['quantity']}({i['mode']})"
                        for i in slip_issues
                    ),
                    "返工重配": "；".join(
                        f"{r['rework_no']} {r['action']} {r['reason']}"
                        for r in slip_reworks
                    ),
                }
            )
        return lines

    def export_batch_csv(self, batch_no: str) -> str:
        rows = self.batch_material_rows(batch_no)
        output = io.StringIO()
        output.write("﻿")
        header = list(rows[0].keys())
        writer = csv.DictWriter(output, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
        return output.getvalue()


zone_exchange_service = ZoneExchangeService()
