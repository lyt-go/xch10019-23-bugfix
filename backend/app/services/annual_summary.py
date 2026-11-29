"""年度总结领域服务：年度试算只认实际执行并确认的普查凭据。

试算请求在编制阶段发生，它把普查模块里「本轮已确认」的凭据关联进报告，
不会改动报告上手填的数据总量；已发布的报告继续展示原手填总量，历次办理
和试算结果都留在历史记录里，可以按记录回看。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.services.population_census import PopulationCensusService
from app.store import store

TRIAL_ACTIONS = {"提交试算", "试算", "试算请求", "年度试算", "关联普查确认凭据", "普查试算"}
SUBMIT_ACTIONS = {"提交报告", "提交年度报告"}
CENSUS_ID_KEYS = (
    "普查记录", "普查记录编号", "普查记录ID", "普查编号", "来源普查", "来源普查记录",
    "census_id", "census_ids", "census", "source", "sources", "ids",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _census_ids(values: dict[str, Any]) -> list[int]:
    raw: Any = None
    for key in CENSUS_ID_KEYS:
        if values.get(key) not in (None, "", []):
            raw = values[key]
            break
    if raw is None:
        return []
    if isinstance(raw, dict):
        raw = raw.get("id") or raw.get("普查记录") or raw.get("编号")
    if isinstance(raw, (list, tuple, set)):
        items = list(raw)
    else:
        items = str(raw).replace("，", ",").split(",")
    ids: list[int] = []
    for item in items:
        if isinstance(item, dict):
            item = item.get("id") or item.get("普查记录") or item.get("编号")
        try:
            value = int(str(item).strip())
        except (TypeError, ValueError):
            continue
        if value not in ids:
            ids.append(value)
    return ids


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(str(value).strip()))
        except (TypeError, ValueError):
            return None


class AnnualSummaryService(BaseModuleService):
    MODULE = "annual_summary"
    ENTITY = "总结报告"
    OPERATION_TERM = "提交报告"
    ACTION_HOLD = None
    LIST_FIELDS = ["报告年份", "覆盖物种", "主要发现", "数据总量", "保护建议", "编制人", "报告状态", "备注说明"]
    REQUIRED_FIELDS = ["报告年份", "覆盖物种", "主要发现"]
    STATUS_ORDER = ["编制中", "已提交", "已审核", "已发布"]
    ACTION_RULES = {"提交报告": "已提交", "审核通过": "已审核", "发布报告": "已发布"}
    NEGATIVE_ACTIONS = []

    def __init__(self) -> None:
        self.census = PopulationCensusService()

    # ------------------------------------------------------------------ 登记
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        # 手填的数据总量原样保留；试算采用值和来源另行记录。
        entry["试算结果"] = None
        entry["试算来源"] = []
        entry["来源数量"] = 0
        entry["采用数值"] = None
        entry["试算状态"] = "未试算"
        entry["历史记录"] = []
        return entry, []

    # ------------------------------------------------------------------ 动作
    def _run_action(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        values = values or {}
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action in TRIAL_ACTIONS:
            return self._trial(entry, values)

        if action in SUBMIT_ACTIONS:
            # 提交报告前必须已经试算出可入账的普查凭据，不能凭空提交。
            trial_entry, message = self._trial(entry, values)
            if trial_entry is None:
                return None, message
            if int(trial_entry.get("来源数量") or 0) <= 0:
                return None, "没有可入账的普查确认凭据，不能提交年度报告"
            return self._advance(entry, "已提交", action)

        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        return self._advance(entry, target, action)

    def _advance(
        self, entry: dict[str, Any], target: str, action: str,
    ) -> tuple[dict[str, Any] | None, str]:
        previous = entry.get("status")
        entry["status"] = target
        entry["pending"] = target not in ("已发布",)
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        if target == "已发布":
            # 发布只锁定报告，不改动手填的数据总量。
            entry["报告状态"] = "已发布"
        entry.setdefault("历史记录", []).append({
            "动作": action,
            "原状态": previous,
            "新状态": target,
            "时间": _now(),
            "数据总量": entry.get("数据总量"),
            "试算状态": entry.get("试算状态"),
            "来源数量": entry.get("来源数量"),
            "采用数值": entry.get("采用数值"),
        })
        return entry, f"{self.ENTITY}已{action}"

    # ------------------------------------------------------------------ 试算
    def _trial(
        self, entry: dict[str, Any], values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        if entry.get("status") == "已发布":
            # 已发布报告锁定原手填总量和已关联凭据，不再接受新的试算。
            return None, "报告已发布，不能再提交试算；可按历史记录回看"
        ids = _census_ids(values)
        snapshot = self.collect_sources(ids)
        trial = {
            "试算时间": _now(),
            **snapshot,
        }
        entry["试算结果"] = trial
        entry["试算来源"] = snapshot["来源详情"]
        entry["来源数量"] = snapshot["来源数量"]
        entry["采用数值"] = snapshot["采用数值"]
        # 注意：这里刻意不写「数据总量」，手填总量保持原值。
        entry["试算状态"] = snapshot["试算状态"]
        entry["待办确认"] = snapshot["待办确认"]
        entry["次日重查待办"] = snapshot["次日重查待办"]
        entry["缺失来源"] = snapshot["缺失来源"]
        entry["关联普查凭据"] = [
            source["凭据编号"] for source in snapshot["来源详情"]
        ]
        entry.setdefault("历史记录", []).append({
            "动作": "提交试算",
            "时间": trial["试算时间"],
            "试算状态": snapshot["试算状态"],
            "来源数量": snapshot["来源数量"],
            "采用数值": snapshot["采用数值"],
            "数据总量": entry.get("数据总量"),
        })

        if snapshot["来源数量"] <= 0:
            # 试算失败也要留痕，便于恢复后核对这次中断之前办理到哪一步。
            return None, self._trial_failure_reason(snapshot)
        message = f"试算完成：来源 {snapshot['来源数量']} 条，采用数值 {snapshot['采用数值']}"
        if snapshot["次日重查待办"]:
            message += f"；另有 {len(snapshot['次日重查待办'])} 条次日重查待办"
        return entry, message

    @staticmethod
    def _trial_failure_reason(snapshot: dict[str, Any]) -> str:
        if snapshot["待办确认"]:
            return "存在尚未确认的普查结果，试算未取得普查凭据"
        if snapshot["次日重查待办"]:
            return "次日重查尚未确认，试算未取得新的普查凭据"
        return "没有实际执行并确认的普查来源，试算未取得普查凭据"

    # -------------------------------------------------------------- 只读展示
    def present(self, row: dict[str, Any]) -> dict[str, Any]:
        view = dict(row)
        # 数据总量始终是编制时手填的原值；试算采用值另列，避免二者混淆。
        view["数据总量"] = row.get("数据总量")
        view["试算来源数"] = int(row.get("来源数量") or 0)
        view["试算采用数值"] = row.get("采用数值")
        view["试算状态"] = row.get("试算状态") or "未试算"
        view["待办确认数"] = len(row.get("待办确认") or [])
        view["次日重查待办数"] = len(row.get("次日重查待办") or [])
        return view

    # -------------------------------------------------------------- 来源汇总
    def collect_sources(self, census_ids: list[int] | None = None) -> dict[str, Any]:
        rows = store.rows("population_census")
        known_ids = {int(row.get("id") or 0) for row in rows}
        missing_source: list[dict[str, Any]] = []
        if census_ids:
            wanted = set(census_ids)
            rows = [row for row in rows if int(row.get("id") or 0) in wanted]
            missing_source.extend(
                {
                    "普查记录": cid,
                    "状态": None,
                    "原因": "指定的普查记录不存在",
                }
                for cid in census_ids if cid not in known_ids
            )

        sources: list[dict[str, Any]] = []
        pending_confirmation: list[dict[str, Any]] = []
        recheck_pending: list[dict[str, Any]] = []
        seen_credentials: set[str] = set()

        for row in rows:
            row_id = row.get("id")
            credentials = [
                item for item in row.get("确认记录") or []
                if item.get("状态") == "已确认"
            ]
            executions = list(row.get("执行记录") or [])
            recheck = row.get("次日重查") or None
            recheck_round = int(recheck.get("轮次") or 0) if recheck else 0
            recheck_done = bool(recheck and recheck.get("是否已确认"))

            # 每条普查记录只取最新一轮已确认凭据作为本轮来源；
            # 更早轮次留作历史，不重复入账。
            credential = max(
                credentials, key=lambda item: int(item.get("轮次") or 0), default=None)
            if credential is not None:
                confirmed_round = int(credential.get("轮次") or 0)
                credential_no = str(credential.get("凭据编号") or "")
                execution = self.census.execution_for_round(row, confirmed_round)
                method = str(
                    credential.get("调查方法")
                    or (execution or {}).get("调查方法")
                    or ""
                ).strip()
                count = _as_int(credential.get("目击数量"))
                if count is None:
                    count = _as_int(credential.get("实际数量"))
                if (
                    execution is None
                    or method == ""
                    or count is None
                    or (credential_no and credential_no in seen_credentials)
                ):
                    missing_source.append({
                        "普查记录": row_id,
                        "轮次": confirmed_round or None,
                        "状态": row.get("status"),
                        "原因": "确认凭据缺少执行记录、调查方法或目击数量",
                    })
                else:
                    if credential_no:
                        seen_credentials.add(credential_no)
                    sources.append({
                        "凭据编号": credential_no or None,
                        "普查记录": row_id,
                        "轮次": confirmed_round or credential.get("轮次"),
                        "普查区域": row.get("普查区域"),
                        "目标物种": row.get("目标物种"),
                        "调查方法": method,
                        "目击数量": count,
                        "实际数量": count,
                        "确认状态": "已确认0只" if count == 0 else "已确认",
                        "确认时间": credential.get("确认时间"),
                    })

            # 已执行但本轮尚未确认的记录属于「还在办理的确认」，不能冒充来源；
            # 次日重查轮次单独记为待办，不占本轮凭据。
            for execution in executions:
                execution_round = int(execution.get("轮次") or 0)
                if execution_round == recheck_round:
                    continue
                confirmed_rounds = {int(item.get("轮次") or 0) for item in credentials}
                if execution_round not in confirmed_rounds:
                    pending_confirmation.append({
                        "普查记录": row_id,
                        "轮次": execution_round,
                        "状态": row.get("status"),
                        "执行凭据编号": execution.get("执行凭据编号"),
                        "调查方法": execution.get("调查方法"),
                        "目击数量": execution.get("目击数量"),
                        "原因": "已执行普查，等待确认结果",
                    })

            if not executions and not credentials:
                # 从未执行过普查：没有来源，也不能靠「已确认」状态顶上。
                status = row.get("status")
                if status == "已确认":
                    reason = "已确认状态缺少普查确认凭据"
                elif status == "已普查":
                    reason = "已普查状态缺少执行记录，不能作为来源"
                else:
                    reason = "尚未执行普查"
                missing_source.append({
                    "普查记录": row_id,
                    "状态": status,
                    "原因": reason,
                })

            if recheck and not recheck_done:
                recheck_pending.append({
                    "普查记录": row_id,
                    "轮次": recheck_round or None,
                    "状态": recheck.get("状态"),
                    "原因": "次日重查尚未确认",
                })

        sources.sort(key=lambda item: (
            int(item.get("普查记录") or 0), int(item.get("轮次") or 0)))
        adopted = sum(int(source["实际数量"]) for source in sources)
        if sources:
            status = "成功"
            if all(int(source["实际数量"]) == 0 for source in sources):
                status = "成功（已确认0只）"
        elif pending_confirmation:
            status = "有待办理的确认"
        elif recheck_pending:
            status = "次日重查待办"
        else:
            status = "没有普查来源"

        return {
            "试算状态": status,
            "来源数量": len(sources),
            "采用数值": adopted,
            "来源详情": sources,
            "待办确认": pending_confirmation,
            "次日重查待办": recheck_pending,
            "缺失来源": missing_source,
        }

    def domain_snapshot(self) -> dict[str, Any]:
        snapshot = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        snapshot.update({
            "trials": sum(1 for row in rows if row.get("试算状态") == "成功"),
            "pending_trials": sum(1 for row in rows if row.get("试算状态") in (
                "有待办理的确认", "次日重查待办", "没有普查来源")),
            "published": sum(1 for row in rows if row.get("status") == "已发布"),
        })
        return snapshot
