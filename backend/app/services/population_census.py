"""种群普查领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

普查必须按「执行普查 -> 确认结果」的顺序办理。只有执行过普查的本轮记录才能
生成确认凭据；确认凭据使用同一份普查记录里的调查方法和目击数量，缺结果与
真实的 0 只是两种不同情况。次日重查是下一个轮次，本轮凭据不会被它挪用。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

EXECUTE_ACTIONS = {"执行普查", "开始普查", "录入普查结果", "完成普查"}
CONFIRM_ACTIONS = {"确认结果", "确认普查", "确认"}
RECHECK_ACTIONS = {"申请重查", "次日重查", "申请次日重查", "登记重查"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _coerce_count(value: Any) -> tuple[int | None, str | None]:
    """把目击数量转成整数；None/空串表示「缺少结果」，0 是真实的 0 只。"""
    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, int):
        return (value, None) if value >= 0 else (None, "目击数量不能为负数")
    if isinstance(value, float):
        if value < 0:
            return None, "目击数量不能为负数"
        return int(value), None
    text = str(value).strip()
    if text == "":
        return None, None
    try:
        number = int(text)
    except ValueError:
        try:
            number = int(float(text))
        except ValueError:
            return None, "目击数量必须是整数"
    if number < 0:
        return None, "目击数量不能为负数"
    return number, None


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


class PopulationCensusService(BaseModuleService):
    MODULE = "population_census"
    ENTITY = "普查记录"
    OPERATION_TERM = "执行普查"
    ACTION_HOLD = None
    LIST_FIELDS = ["普查区域", "目标物种", "调查方法", "目击数量", "置信区间", "普查人", "普查日期", "备注说明"]
    REQUIRED_FIELDS = ["普查区域", "目标物种", "调查方法"]
    STATUS_ORDER = ["待普查", "已普查", "已确认", "需重查"]
    ACTION_RULES = {"执行普查": "已普查", "确认结果": "已确认", "申请重查": "需重查"}
    NEGATIVE_ACTIONS = []

    # ------------------------------------------------------------------ 登记
    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry, missing = super()._create_entry(values)
        if entry is None:
            return entry, missing
        count, error = _coerce_count(values.get("目击数量"))
        if error:
            return None, [error]
        if count is not None:
            entry["目击数量"] = count
        entry["轮次"] = 1
        entry["执行记录"] = []
        entry["确认记录"] = []
        entry["本轮确认"] = None
        entry["次日重查"] = None
        entry["当前确认状态"] = "待执行普查"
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

        if action in EXECUTE_ACTIONS:
            return self._execute_census(entry, values)
        if action in CONFIRM_ACTIONS:
            return self._confirm_result(entry, values)
        if action in RECHECK_ACTIONS:
            return self._request_recheck(entry)
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        entry["status"] = target
        entry["pending"] = target not in ("已确认",)
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    # --------------------------------------------------------------- 执行普查
    def _execute_census(
        self, entry: dict[str, Any], values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        current_round = int(entry.get("轮次") or 1)
        recheck = entry.get("次日重查") or None
        if entry.get("status") == "需重查" and recheck and not recheck.get("是否已确认"):
            # 次日重查是新的轮次；上一轮凭据保留，但不再代表本轮。
            current_round = int(recheck.get("轮次") or (current_round + 1))
        elif entry.get("status") == "已普查" and self.confirmation_for_round(
            entry, current_round
        ) is None:
            # 本轮尚未确认时允许补充/重做执行，仍记在同一轮。
            pass
        elif entry.get("status") != "待普查":
            return None, "当前状态不能执行普查，请先申请重查或确认已有结果"
        entry["轮次"] = current_round

        method = _text(values.get("调查方法")) or _text(entry.get("调查方法"))
        if not method:
            return None, "缺少调查方法，无法执行普查"
        raw_count = values.get("目击数量")
        if raw_count in (None, "") and not entry.get("执行记录"):
            # 只有从未执行过普查的历史/导入记录，才把手填数量当作本轮数据；
            # 重查轮次没有录入数量就是「缺少结果」，不能沿用上一轮。
            raw_count = entry.get("目击数量")
        count, error = _coerce_count(raw_count)
        if error:
            return None, error

        # 执行普查时把同一份记录上的调查方法写回，确认动作会直接采用这份数据。
        entry["调查方法"] = method
        # 缺少结果时清除旧值，避免上一轮或手填的数量被误当成本轮目击数。
        entry["目击数量"] = count

        executions = [
            row for row in entry.get("执行记录") or []
            if int(row.get("轮次") or 0) != current_round
        ]
        executions.append({
            "执行凭据编号": f"EXEC-{entry['id']}-R{current_round}",
            "轮次": current_round,
            "调查方法": method,
            "目击数量": count,
            "执行时间": _now(),
            "执行人": _text(entry.get("普查人")),
        })
        executions.sort(key=lambda row: int(row.get("轮次") or 0))
        entry["执行记录"] = executions
        entry["确认记录"] = [
            row for row in entry.get("确认记录") or []
            if int(row.get("轮次") or 0) != current_round
        ]
        entry["确认凭据"] = entry["确认记录"]
        entry["本轮确认"] = None

        if recheck and int(recheck.get("轮次") or 0) == current_round:
            recheck = dict(recheck)
            recheck["状态"] = "已执行"
            recheck["执行时间"] = entry["执行记录"][-1]["执行时间"]
            recheck["是否已确认"] = False
            entry["次日重查"] = recheck

        entry["status"] = "已普查"
        entry["pending"] = True
        entry["abnormal"] = count is None
        entry["本轮确认"] = self.confirmation_for_round(entry, current_round)
        entry["当前确认状态"] = "缺少普查结果" if count is None else "待确认"
        return entry, "普查已执行，可确认结果" if count is not None else "普查已执行，但缺少目击数量"

    # --------------------------------------------------------------- 确认结果
    def _confirm_result(
        self, entry: dict[str, Any], values: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        current_round = int(entry.get("轮次") or 1)
        existing = self.confirmation_for_round(entry, current_round)

        if entry.get("status") == "待普查":
            return None, "尚未执行普查，不能确认结果；请先执行普查"
        if entry.get("status") == "需重查" and existing is None:
            return None, "次日重查尚未执行普查，不能确认结果"
        if entry.get("status") not in ("已普查", "已确认", "需重查"):
            return None, "当前状态不能确认普查结果"

        execution = self.execution_for_round(entry, current_round)
        if execution is None:
            return None, "缺少本轮执行普查记录，不能确认结果"

        # 确认动作采用同一份普查记录中的调查方法和目击数量；0 只也是有效结果。
        method = _text(entry.get("调查方法")) or _text(execution.get("调查方法"))
        count, error = _coerce_count(entry.get("目击数量"))
        if error:
            return None, error
        if count is None:
            count, error = _coerce_count(execution.get("目击数量"))
        if not method:
            return None, "缺少调查方法，不能确认结果"
        if count is None:
            entry["当前确认状态"] = "缺少普查结果"
            entry["abnormal"] = True
            return None, "缺少目击数量，不能确认结果；0 只需要录入 0"

        if existing is not None and existing.get("状态") == "已确认":
            # 恢复后重发确认：沿用已登记凭据，不新增可入账来源。
            recheck = entry.get("次日重查") or {}
            recheck_pending = (
                not recheck.get("是否已确认")
                and int(recheck.get("轮次") or 0) > current_round
            )
            entry["pending"] = recheck_pending
            entry["abnormal"] = False
            entry["本轮确认"] = existing
            if recheck_pending:
                # 次日重查仍是一个独立待办，重发本轮确认不能把它抹掉。
                entry["status"] = "需重查"
                entry["当前确认状态"] = "已申请次日重查"
            else:
                entry["status"] = "已确认"
                entry["当前确认状态"] = (
                    "已确认0只" if int(existing.get("目击数量") or 0) == 0 else "已确认"
                )
                self._mark_recheck_confirmed(entry, current_round, existing)
            return entry, f"{self.ENTITY}已确认（沿用原凭据 {existing.get('凭据编号')}）"

        credential = {
            "凭据编号": f"CENSUS-{entry['id']}-R{current_round}",
            "普查记录": entry["id"],
            "轮次": current_round,
            "调查方法": method,
            "目击数量": count,
            "实际数量": count,
            "执行凭据编号": execution.get("执行凭据编号"),
            "状态": "已确认",
            "确认时间": _now(),
            "确认人": _text(entry.get("普查人")),
        }
        confirmations = [
            row for row in entry.get("确认记录") or []
            if int(row.get("轮次") or 0) != current_round
        ]
        confirmations.append(credential)
        confirmations.sort(key=lambda row: int(row.get("轮次") or 0))
        entry["确认记录"] = confirmations
        entry["确认凭据"] = confirmations
        entry["本轮确认"] = credential
        entry["status"] = "已确认"
        entry["pending"] = False
        entry["abnormal"] = False
        entry["当前确认状态"] = "已确认0只" if count == 0 else "已确认"
        self._mark_recheck_confirmed(entry, current_round, credential)
        return entry, f"{self.ENTITY}已确认"

    # --------------------------------------------------------------- 申请重查
    def _request_recheck(
        self, entry: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, str]:
        current_round = int(entry.get("轮次") or 1)
        credential = self.confirmation_for_round(entry, current_round)
        if credential is None or credential.get("状态") != "已确认":
            return None, "本轮尚未确认，不能申请次日重查；请先确认结果"

        recheck = entry.get("次日重查") or None
        if recheck and int(recheck.get("轮次") or 0) > current_round:
            if recheck.get("状态") != "已确认":
                return entry, f"次日重查已登记，轮次 {recheck.get('轮次')} 待办理"
            entry["本轮确认"] = credential
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["当前确认状态"] = "次日重查已确认"
            return entry, f"次日重查轮次 {recheck.get('轮次')} 已确认"
        recheck = {
            "轮次": current_round + 1,
            "状态": "待普查",
            "申请时间": _now(),
            "是否已确认": False,
            "上一轮凭据编号": credential.get("凭据编号"),
        }
        entry["次日重查"] = recheck
        entry["status"] = "需重查"
        entry["pending"] = True
        entry["当前确认状态"] = "已申请次日重查"
        entry["abnormal"] = False
        entry["本轮确认"] = credential
        return entry, f"{self.ENTITY}已申请重查，次日轮次 {recheck.get('轮次')} 待办理"

    # ------------------------------------------------------------------ 工具
    def present(self, row: dict[str, Any]) -> dict[str, Any]:
        """列表/详情走只读副本，带出本轮确认状态，不写回仓库。"""
        view = dict(row)
        current_round = int(row.get("轮次") or 1)
        credential = self.confirmation_for_round(row, current_round)
        view["轮次"] = current_round
        view["本轮确认"] = credential
        view["次日重查"] = row.get("次日重查")
        if credential is not None and credential.get("状态") == "已确认":
            view["确认状态"] = (
                "已确认0只"
                if int(credential.get("目击数量") or 0) == 0
                else f"已确认（{credential.get('目击数量')}只）"
            )
        elif row.get("status") == "已确认":
            view["确认状态"] = "缺少普查凭据"
        elif row.get("status") == "已普查":
            view["确认状态"] = (
                "缺少普查结果" if row.get("目击数量") is None else "待确认"
            )
        elif row.get("status") == "需重查":
            view["确认状态"] = "次日重查待办"
        else:
            view["确认状态"] = "尚未执行普查"
        return view

    @staticmethod
    def execution_for_round(entry: dict[str, Any], round_no: int) -> dict[str, Any] | None:
        return next(
            (row for row in entry.get("执行记录") or []
             if int(row.get("轮次") or 0) == round_no),
            None,
        )

    @staticmethod
    def confirmation_for_round(entry: dict[str, Any], round_no: int) -> dict[str, Any] | None:
        return next(
            (row for row in entry.get("确认记录") or []
             if int(row.get("轮次") or 0) == round_no),
            None,
        )

    @staticmethod
    def _mark_recheck_confirmed(
        entry: dict[str, Any], round_no: int, credential: dict[str, Any],
    ) -> None:
        recheck = entry.get("次日重查") or None
        if recheck and int(recheck.get("轮次") or 0) == round_no:
            recheck = dict(recheck)
            recheck["状态"] = "已确认"
            recheck["是否已确认"] = True
            recheck["确认凭据编号"] = credential.get("凭据编号")
            recheck["确认时间"] = credential.get("确认时间")
            entry["次日重查"] = recheck
            entry["pending"] = False

    def domain_snapshot(self) -> dict[str, Any]:
        """按确认状态细分本轮凭据，方便年度编制区分三类来源。"""
        snapshot = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        confirmed = []
        confirmed_zero = []
        pending = []
        missing_source = []
        for row in rows:
            credentials = [
                item for item in row.get("确认记录") or []
                if item.get("状态") == "已确认"
            ]
            if credentials:
                confirmed.append(row.get("id"))
                if int(credentials[-1].get("目击数量") or 0) == 0:
                    confirmed_zero.append(row.get("id"))
            elif row.get("status") == "已普查" and row.get("执行记录"):
                pending.append(row.get("id"))
            elif row.get("status") == "已确认":
                # 只有状态、没有执行/确认凭据的历史记录不能作为年度来源。
                missing_source.append(row.get("id"))
        snapshot.update({
            "confirmed": confirmed,
            "confirmed_zero": confirmed_zero,
            "pending_confirmation": pending,
            "missing_source": missing_source,
        })
        return snapshot
