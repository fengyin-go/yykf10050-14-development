"""候选分类器批量回测领域服务。

业务口径（与验收脚本一一对应）：

1. 多选八条已复核原文作为整组输入，同时回测两个候选模型；
2. 每个「样例 × 模型」是一个回测项：空原文直接失败并保留退出原因，
   失败项不计入一致；成功项对照已办理合同的原始风险输出判定
   一致 / 升级（变高）/ 降级（变低）；
3. 单个失败项允许单独续做，续做只重算被选中的项，成功项的等级与
   采用来源保持不变；空原文项再次执行仍保留同一退出原因；
4. 对账（reconcile）基于当前材料状态实时生成差异清单口径：合同被标记
   材料失效的样例排除出升降级统计，并提示需要重新生成可用样本清单；
5. 模型验收选用持久化差异清单后只写验收记录与模型验收状态，绝不回写
   risk_result 已发布评估的在线等级，来源可追溯。

持久化沿用 ``app.store`` 的按模块 JSON 集合：回测运行以聚合文档
（内含 items）存于 ``bt_run``，差异清单、验收记录、可用样本清单各占集合。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.backtest_data import FIXTURE_MODULES, MERGE_MODULES
from app.backtest_engine import (
    CANDIDATE_PROFILES,
    LEVEL_RANK,
    classify_candidate,
    compare_grade,
)
from app.services.base import BaseModuleService
from app.services.contract import apply_material_action
from app.store import store

EMPTY_TEXT_REASON: dict[str, str] = {
    "code": "EMPTY_SOURCE_TEXT",
    "message": "条款原文为空，缺少可核对的评估原文，回测项退出：原文缺失",
}

MATERIAL_INVALID_NOTICE = (
    "检测到关联合同已标记材料失效，相关样例已从升降级统计中排除；"
    "原可用样本清单已过期，需要重新生成可用样本清单后再验收。"
)
ALL_VALID_NOTICE = "清单内样例的评估原文与合同材料均可核对，可直接选用该差异清单进行模型验收。"


class BacktestError(ValueError):
    """业务校验错误：路由层统一转为 ok=False 的回执。"""


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def resolve_ref(rows: list[dict[str, Any]], ref: Any, code_fields: tuple[str, ...] = ()) -> dict[str, Any] | None:
    """按主键 id 或业务编号解析记录；ref 可为 int / 数字串 / 编号字符串。"""
    if ref is None or isinstance(ref, bool):
        return None
    if isinstance(ref, int):
        return next((row for row in rows if row.get("id") == ref), None)
    text = str(ref).strip()
    if not text:
        return None
    if text.isdigit():
        hit = next((row for row in rows if row.get("id") == int(text)), None)
        if hit is not None:
            return hit
    for field in code_fields:
        hit = next((row for row in rows if str(row.get(field, "")) == text), None)
        if hit is not None:
            return hit
    return next((row for row in rows if str(row.get("id", "")) == text), None)


def item_stats(items: list[dict[str, Any]]) -> dict[str, int]:
    """按验收口径统计回测项：失败与排除绝不计入一致。"""
    stats = {
        "total": len(items),
        "success": 0,
        "failed": 0,
        "excluded": 0,
        "consistent": 0,
        "upgraded": 0,
        "downgraded": 0,
        "countable": 0,
    }
    for item in items:
        if item.get("status") == "失败":
            stats["failed"] += 1
        elif item.get("status") == "已排除" or item.get("excluded"):
            stats["excluded"] += 1
        else:
            stats["success"] += 1
            diff = item.get("diff_type")
            if diff == "一致":
                stats["consistent"] += 1
            elif diff == "升级":
                stats["upgraded"] += 1
            elif diff == "降级":
                stats["downgraded"] += 1
    stats["countable"] = stats["consistent"] + stats["upgraded"] + stats["downgraded"]
    return stats


class BacktestService:
    """批量回测、对账差异清单与模型验收的领域服务（单例见模块末尾）。"""

    def __init__(self) -> None:
        self.ensure_fixtures()

    # ------------------------------------------------------------------ #
    # 基线数据
    # ------------------------------------------------------------------ #
    def ensure_fixtures(self) -> None:
        """把八条样例、两个模型及关联合同/评估/候选模型按 id 幂等 upsert。

        种子只在首次建库时整体写入；对已经存在的 sqlite 仓库，这里保证
        回测场景基线记录可用且为最新版本。
        """
        for module, rows in {**FIXTURE_MODULES, **MERGE_MODULES}.items():
            if not rows:
                continue
            with store.edit(module):
                records = store.rows(module)
                by_id = {row.get("id"): row for row in records}
                for fixture in rows:
                    fid = fixture.get("id")
                    if fid in by_id:
                        records[records.index(by_id[fid])] = dict(fixture)
                    else:
                        records.append(dict(fixture))

    def catalog(self) -> dict[str, Any]:
        return {
            "ok": True,
            "samples": self.samples(),
            "models": self.models(),
            "contracts": [
                row for row in store.rows("contract")
                if str(row.get("合同编号", "")).startswith("BT-C-")
            ],
            "evaluations": [
                row for row in store.rows("risk_result")
                if str(row.get("评估编号", "")).startswith("RISK-BT-")
            ],
            "candidate_risk_models": [
                row for row in store.rows("risk_model") if row.get("候选标记")
            ],
            "level_scale": "低 < 中 < 高",
        }

    def samples(self) -> list[dict[str, Any]]:
        return sorted(store.rows("bt_sample"), key=lambda r: int(r.get("id", 0)))

    def models(self) -> list[dict[str, Any]]:
        return sorted(store.rows("candidate_model"), key=lambda r: int(r.get("id", 0)))

    def get_run(self, run_id: int | str) -> dict[str, Any] | None:
        return resolve_ref(store.rows("bt_run"), run_id, ("回测编号",))

    def list_runs(self) -> list[dict[str, Any]]:
        return sorted(store.rows("bt_run"), key=lambda r: int(r.get("id", 0)), reverse=True)

    def list_diff_lists(self) -> list[dict[str, Any]]:
        return sorted(store.rows("bt_diff_list"), key=lambda r: int(r.get("id", 0)), reverse=True)

    def get_diff_list(self, ref: int | str) -> dict[str, Any] | None:
        return resolve_ref(store.rows("bt_diff_list"), ref, ("清单编号",))

    def list_acceptances(self) -> list[dict[str, Any]]:
        return sorted(store.rows("bt_acceptance"), key=lambda r: int(r.get("id", 0)), reverse=True)

    # ------------------------------------------------------------------ #
    # 整组批量回测
    # ------------------------------------------------------------------ #
    def create_run(
        self,
        sample_refs: list[Any] | None = None,
        model_refs: list[Any] | None = None,
        group_name: str | None = None,
        actor: str = "批量审核工作台",
    ) -> dict[str, Any]:
        samples = self._resolve_samples(sample_refs)
        models = self._resolve_models(model_refs)

        existing = store.rows("bt_run")
        run_id = max((int(row.get("id", 0)) for row in existing), default=0) + 1
        run_no = f"BT-RUN-{run_id:04d}"
        created_at = now_text()

        run: dict[str, Any] = {
            "id": run_id,
            "回测编号": run_no,
            "名称": group_name or f"整组回测：{len(samples)} 条已复核原文 × {len(models)} 个候选模型",
            "group_name": group_name or "",
            "status": "已完成",
            "进度": "0/0",
            "created_at": created_at,
            "creator": actor,
            "sample_ids": [s["id"] for s in samples],
            "sample_codes": [s["样本编号"] for s in samples],
            "model_ids": [m["id"] for m in models],
            "model_codes": [m["模型代码"] for m in models],
            "models": [
                {
                    "id": m["id"],
                    "模型代码": m["模型代码"],
                    "模型名称": m["模型名称"],
                    "模型版本": m["模型版本"],
                }
                for m in models
            ],
            "items": [],
            "summary": {},
            "口径说明": "仅使用可核对的评估原文与复核标签；失败项不计入一致；材料失效合同排除统计。",
        }

        item_seq = 0
        for sample in samples:
            for model in models:
                item_seq += 1
                item = self._build_item(run_id, item_seq, sample, model, created_at)
                run["items"].append(item)

        run["进度"] = f"{len(run['items'])}/{len(run['items'])}"
        run["summary"] = self._summarize(run)

        with store.edit("bt_run"):
            store.rows("bt_run").append(run)
        return run

    def _resolve_samples(self, refs: list[Any] | None) -> list[dict[str, Any]]:
        all_samples = self.samples()
        if refs is None:
            return all_samples
        if not refs:
            raise BacktestError("请至少选择一条已复核原文作为整组输入")
        resolved: list[dict[str, Any]] = []
        missing: list[Any] = []
        for ref in refs:
            row = resolve_ref(all_samples, ref, ("样本编号",))
            if row is None:
                missing.append(ref)
            elif row not in resolved:
                resolved.append(row)
        if missing:
            raise BacktestError(f"以下已复核原文不存在或未复核：{missing}")
        return resolved

    def _resolve_models(self, refs: list[Any] | None) -> list[dict[str, Any]]:
        all_models = self.models()
        if refs is None:
            return [m for m in all_models if m.get("status") == "启用"]
        if not refs:
            raise BacktestError("请至少选择一个候选分类器")
        resolved: list[dict[str, Any]] = []
        missing: list[Any] = []
        for ref in refs:
            row = resolve_ref(all_models, ref, ("模型代码", "模型名称"))
            if row is None:
                # 兼容直接传风险模型模块里的候选记录 id（101/102）。
                risk_row = resolve_ref(store.rows("risk_model"), ref, ("模型版本",))
                if risk_row is not None and risk_row.get("模型代码"):
                    row = resolve_ref(all_models, risk_row["模型代码"], ("模型代码",))
            if row is None:
                missing.append(ref)
            elif row not in resolved:
                resolved.append(row)
        if missing:
            raise BacktestError(f"以下候选模型不存在或未启用：{missing}")
        return resolved

    def _linked_contract(self, ref_obj: dict[str, Any]) -> dict[str, Any] | None:
        # 同时接受回测样例（合同id/合同编号）与回测项（contract_id/contract_code）。
        contract_id = ref_obj.get("合同id", ref_obj.get("contract_id"))
        contract_code = ref_obj.get("合同编号", ref_obj.get("contract_code"))
        return (
            resolve_ref(store.rows("contract"), contract_id, ("合同编号",))
            or resolve_ref(store.rows("contract"), contract_code, ("合同编号",))
        )

    def _linked_evaluation(self, sample: dict[str, Any]) -> dict[str, Any] | None:
        return (
            resolve_ref(store.rows("risk_result"), sample.get("评估id"), ("评估编号",))
            or resolve_ref(store.rows("risk_result"), sample.get("评估编号"), ("评估编号",))
        )

    def _build_item(
        self,
        run_id: int,
        item_id: int,
        sample: dict[str, Any],
        model: dict[str, Any],
        created_at: str | None = None,
    ) -> dict[str, Any]:
        """执行单个 样例×模型 回测项；材料状态与线上评估均实时读取。"""
        contract = self._linked_contract(sample)
        evaluation = self._linked_evaluation(sample)
        text = sample.get("条款原文") or ""
        original_grade = sample.get("原始等级") or (evaluation or {}).get("风险等级")
        material_status = (contract or {}).get("材料状态", "材料有效")

        item: dict[str, Any] = {
            "id": item_id,
            "item_key": f"BT-RUN-{run_id:04d}-{item_id}",
            "run_id": run_id,
            "sample_id": sample.get("id"),
            "sample_code": sample.get("样本编号"),
            "contract_id": (contract or {}).get("id", sample.get("合同id")),
            "contract_code": sample.get("合同编号"),
            "evaluation_id": (evaluation or {}).get("id", sample.get("评估id")),
            "evaluation_no": sample.get("评估编号"),
            "model_id": model.get("id"),
            "model_code": model.get("模型代码"),
            "model_name": model.get("模型名称"),
            "model_version": model.get("模型版本"),
            "source_text": text,
            "label_grade": sample.get("复核标签"),
            "original_grade": original_grade,
            "evaluation_grade": (evaluation or {}).get("风险等级"),
            "original_source": sample.get("采用来源", ""),
            "adopted_by_online": bool((evaluation or {}).get("采用状态") == "线上已采用"),
            "material_status": material_status,
            "candidate_grade": None,
            "candidate_label": None,
            "score": None,
            "confidence": None,
            "basis": [],
            "basis_text": "",
            "label_match": None,
            "diff_type": None,
            "status": "成功",
            "excluded": False,
            "exclude_reason": None,
            "fail_reason": None,
            "exit_reason": None,
            "retry_count": 0,
            "retries": [],
            "created_at": created_at or now_text(),
            "updated_at": now_text(),
        }

        # 材料失效优先：该项不可核对，排除出统计（不是“一致”）。
        if material_status == "材料失效":
            item["status"] = "已排除"
            item["excluded"] = True
            item["exclude_reason"] = (
                f"关联合同 {item['contract_code']} 已标记材料失效，评估原文不可核对，该项排除"
            )
            item["exit_reason"] = item["exclude_reason"]
            return item

        # 空原文：确定性失败，退出原因固定，续做时原样保留。
        if not text.strip():
            item["status"] = "失败"
            item["fail_reason"] = dict(EMPTY_TEXT_REASON)
            item["exit_reason"] = EMPTY_TEXT_REASON["message"]
            item["basis_text"] = "条款原文为空，候选模型不执行分级"
            return item

        prediction = classify_candidate(model["模型代码"], text)
        candidate_grade = prediction.get("grade")
        item["candidate_grade"] = candidate_grade
        item["candidate_label"] = prediction.get("label")
        item["score"] = prediction.get("score")
        item["confidence"] = prediction.get("confidence")
        item["basis"] = prediction.get("matched", [])
        item["basis_text"] = prediction.get("basis_text", "")
        item["label_match"] = (
            candidate_grade == sample.get("复核标签") if candidate_grade else None
        )
        item["diff_type"] = compare_grade(candidate_grade, original_grade)
        return item

    def _summarize(self, run: dict[str, Any]) -> dict[str, Any]:
        items = run.get("items", [])
        by_model: list[dict[str, Any]] = []
        for model in run.get("models", []):
            model_items = [it for it in items if it.get("model_code") == model["模型代码"]]
            stats = item_stats(model_items)
            by_model.append({
                "model_id": model["id"],
                "model_code": model["模型代码"],
                "model_name": model["模型名称"],
                **stats,
            })
        return {"overall": item_stats(items), "by_model": by_model}

    # ------------------------------------------------------------------ #
    # 单项/选中项单独续做
    # ------------------------------------------------------------------ #
    def retry_items(
        self,
        run_id: int | str,
        item_ids: list[Any] | None = None,
        sample_refs: list[Any] | None = None,
        model_refs: list[Any] | None = None,
        actor: str = "批量审核工作台",
    ) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run is None:
            raise BacktestError(f"回测批次 {run_id} 不存在")
        targets = self._select_retry_items(run, item_ids, sample_refs, model_refs)
        if not targets:
            raise BacktestError("未选择需要单独续做的回测项")

        samples = {s["id"]: s for s in self.samples()}
        models = {m["id"]: m for m in self.models()}
        ts = now_text()

        with store.edit("bt_run"):
            rows = store.rows("bt_run")
            current = resolve_ref(rows, run["id"], ("回测编号",))
            assert current is not None
            index_by_key = {it["id"]: idx for idx, it in enumerate(current["items"])}
            for old in targets:
                idx = index_by_key[old["id"]]
                sample = samples.get(old["sample_id"]) or resolve_ref(self.samples(), old["sample_code"], ("样本编号",))
                model = models.get(old["model_id"]) or resolve_ref(self.models(), old["model_code"], ("模型代码",))
                if sample is None or model is None:
                    raise BacktestError(f"回测项 {old.get('item_key')} 关联的样例或模型已不存在")
                rebuilt = self._build_item(current["id"], old["id"], sample, model, old.get("created_at"))
                # 保留续做轨迹与原有采用信息；只重算被选中的项。
                rebuilt["retry_count"] = int(old.get("retry_count", 0)) + 1
                rebuilt["retries"] = list(old.get("retries", [])) + [{
                    "time": ts,
                    "actor": actor,
                    "action": "单独续做",
                    "status": rebuilt["status"],
                    "diff_type": rebuilt.get("diff_type"),
                    "exit_reason": rebuilt.get("exit_reason"),
                }]
                rebuilt["original_source"] = old.get("original_source", rebuilt["original_source"])
                rebuilt["original_grade"] = old.get("original_grade", rebuilt["original_grade"])
                rebuilt["evaluation_no"] = old.get("evaluation_no", rebuilt["evaluation_no"])
                rebuilt["updated_at"] = ts
                current["items"][idx] = rebuilt
            current["summary"] = self._summarize(current)
            current["updated_at"] = ts
        return self.get_run(run["id"])  # type: ignore[return-value]

    def _select_retry_items(
        self,
        run: dict[str, Any],
        item_ids: list[Any] | None,
        sample_refs: list[Any] | None,
        model_refs: list[Any] | None,
    ) -> list[dict[str, Any]]:
        items = run.get("items", [])
        selected: list[dict[str, Any]] = []
        if item_ids:
            keys = {str(ref) for ref in item_ids}
            for item in items:
                if str(item.get("id")) in keys or str(item.get("item_key")) in keys:
                    selected.append(item)
        if sample_refs or model_refs:
            sample_codes: set[str] = set()
            sample_ids: set[Any] = set()
            for ref in sample_refs or []:
                row = resolve_ref(self.samples(), ref, ("样本编号",))
                if row:
                    sample_codes.add(str(row.get("样本编号")))
                    sample_ids.add(row.get("id"))
                else:
                    sample_codes.add(str(ref))
            model_codes: set[str] = set()
            model_ids: set[Any] = set()
            for ref in model_refs or []:
                row = resolve_ref(self.models(), ref, ("模型代码", "模型名称"))
                if row:
                    model_codes.add(str(row.get("模型代码")))
                    model_ids.add(row.get("id"))
                else:
                    model_codes.add(str(ref))
            for item in items:
                if sample_codes and str(item.get("sample_code")) not in sample_codes and item.get("sample_id") not in sample_ids:
                    continue
                if model_codes and str(item.get("model_code")) not in model_codes and item.get("model_id") not in model_ids:
                    continue
                if item not in selected:
                    selected.append(item)
        return selected

    # ------------------------------------------------------------------ #
    # 对账与差异清单
    # ------------------------------------------------------------------ #
    def reconcile(self, run_id: int | str, model_ref: Any = None) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run is None:
            raise BacktestError(f"回测批次 {run_id} 不存在")
        model = self._select_run_model(run, model_ref)
        return self._build_reconciliation(run, model)

    def _select_run_model(self, run: dict[str, Any], model_ref: Any) -> dict[str, Any]:
        run_models = run.get("models", [])
        if model_ref is None:
            return run_models[0]
        for rm in run_models:
            if str(model_ref) in {str(rm.get("id")), str(rm.get("模型代码")), str(rm.get("模型名称"))}:
                return rm
        raise BacktestError(f"回测批次 {run['回测编号']} 未包含候选模型 {model_ref}")

    def _build_reconciliation(self, run: dict[str, Any], model: dict[str, Any]) -> dict[str, Any]:
        code = model["模型代码"]
        raw_items = [it for it in run.get("items", []) if it.get("model_code") == code]
        view_items: list[dict[str, Any]] = []
        invalid_contracts: list[dict[str, str]] = []
        for item in raw_items:
            row = dict(item)
            contract = self._linked_contract(item)
            material = (contract or {}).get("材料状态", "材料有效")
            row["material_status"] = material
            if material == "材料失效" and not row.get("excluded"):
                row["status"] = "已排除"
                row["excluded"] = True
                row["exclude_reason"] = (
                    f"关联合同 {item['contract_code']} 已标记材料失效，对账时实时排除"
                )
                row["diff_type"] = None
            if material == "材料失效":
                invalid_contracts.append({
                    "合同编号": item.get("contract_code", ""),
                    "样本编号": item.get("sample_code", ""),
                    "材料状态": material,
                })
            view_items.append(row)

        stats = item_stats(view_items)
        regenerate = bool(invalid_contracts)
        differences = [
            it for it in view_items
            if it.get("status") == "成功" and it.get("diff_type") in ("升级", "降级")
        ]
        return {
            "run_id": run["id"],
            "run_no": run["回测编号"],
            "model": dict(model),
            "generated_at": now_text(),
            "items": view_items,
            "difference_items": differences,
            "stats": stats,
            "material_invalid_contracts": invalid_contracts,
            "regenerate_required": regenerate,
            "notice": MATERIAL_INVALID_NOTICE if regenerate else ALL_VALID_NOTICE,
        }

    def create_diff_list(self, run_id: int | str, model_ref: Any = None, actor: str = "风险模型验收") -> dict[str, Any]:
        recon = self.reconcile(run_id, model_ref)
        rows = store.rows("bt_diff_list")
        list_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        list_no = f"DIFF-{recon['run_no']}-{recon['model']['模型代码']}"
        diff_list = {
            "id": list_id,
            "清单编号": list_no,
            "status": "已生成",
            "run_id": recon["run_id"],
            "run_no": recon["run_no"],
            "model_id": recon["model"]["id"],
            "model_code": recon["model"]["模型代码"],
            "model_name": recon["model"]["模型名称"],
            "created_at": now_text(),
            "created_by": actor,
            "stats": recon["stats"],
            "regenerate_required": recon["regenerate_required"],
            "notice": recon["notice"],
            "material_invalid_contracts": recon["material_invalid_contracts"],
            "items": recon["items"],
            "difference_items": recon["difference_items"],
            "acceptance_id": None,
        }
        with store.edit("bt_diff_list"):
            store.rows("bt_diff_list").append(diff_list)
        return diff_list

    # ------------------------------------------------------------------ #
    # 可用样本清单重新生成
    # ------------------------------------------------------------------ #
    def available_sample_list(self, actor: str = "批量审核工作台") -> dict[str, Any]:
        usable: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []
        fingerprint_parts: list[str] = []
        for sample in self.samples():
            contract = self._linked_contract(sample)
            material = (contract or {}).get("材料状态", "材料未知") if contract else "合同缺失"
            has_text = bool((sample.get("条款原文") or "").strip())
            reasons: list[str] = []
            if material == "材料失效":
                reasons.append("关联合同材料失效")
            if not contract:
                reasons.append("关联合同不存在")
            if not has_text:
                reasons.append("条款原文缺失")
            fingerprint_parts.append(
                f"{sample.get('样本编号')}:{material}:{len(sample.get('条款原文') or '')}"
            )
            entry = {
                "样本编号": sample.get("样本编号"),
                "合同编号": sample.get("合同编号"),
                "复核标签": sample.get("复核标签"),
                "原始等级": sample.get("原始等级"),
                "条款原文": sample.get("条款原文"),
                "材料状态": material,
                "可核对": not reasons,
            }
            if reasons:
                entry["排除原因"] = "、".join(reasons)
                excluded.append(entry)
            else:
                usable.append(entry)

        import hashlib
        fingerprint = hashlib.sha1("|".join(fingerprint_parts).encode("utf-8")).hexdigest()[:12]
        rows = store.rows("bt_sample_list")
        list_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        sample_list = {
            "id": list_id,
            "清单编号": f"SL-{datetime.now().strftime('%Y%m%d%H%M%S')}-{fingerprint}",
            "generated_at": now_text(),
            "created_by": actor,
            "fingerprint": fingerprint,
            "total": len(self.samples()),
            "usable_count": len(usable),
            "excluded_count": len(excluded),
            "samples": usable,
            "excluded": excluded,
            "notice": (
                "已按当前材料状态与原文可核对性重新生成可用样本清单；"
                "被排除样例不得计入回测一致/升降级统计。"
                if excluded else "八条样例原文与材料均可用。"
            ),
        }
        with store.edit("bt_sample_list"):
            store.rows("bt_sample_list").append(sample_list)
        return sample_list

    # ------------------------------------------------------------------ #
    # 合同材料失效 / 更正（供回测入口与通用合同动作共用）
    # ------------------------------------------------------------------ #
    def set_contract_material(
        self,
        contract_ref: int | str,
        state: str,
        reason: str | None = None,
    ) -> dict[str, Any]:
        with store.edit("contract"):
            rows = store.rows("contract")
            entry = resolve_ref(rows, contract_ref, ("合同编号",))
            if entry is None:
                raise BacktestError(f"合同 {contract_ref} 不存在")
            if state == "材料失效":
                message = apply_material_action(entry, "标记材料失效", reason)
            elif state == "材料有效":
                stamp = now_text()
                note = (reason or "").strip() or "材料恢复有效，重新纳入可用样本清单"
                entry["材料状态"] = "材料有效"
                entry["material_invalid"] = False
                entry["材料失效原因"] = None
                entry.setdefault("材料记录", []).append(
                    {"time": stamp, "action": "材料恢复有效", "note": note}
                )
                message = f"合同 {entry.get('合同编号')} 已恢复材料有效"
            else:
                raise BacktestError(f"不支持的材料状态：{state}")
            entry["_material_message"] = message
            return dict(entry)

    # ------------------------------------------------------------------ #
    # 模型验收：选用差异清单 → 统计升降级 → 回查在线评估
    # ------------------------------------------------------------------ #
    def accept_model(
        self,
        model_ref: Any = None,
        diff_list_ref: Any = None,
        actor: str = "风险模型验收",
    ) -> dict[str, Any]:
        diff_list = self.get_diff_list(diff_list_ref) if diff_list_ref is not None else None
        if diff_list is None:
            raise BacktestError("请先在回测差异页生成并选用一份差异清单")

        code = diff_list.get("model_code")
        if model_ref is not None:
            wanted = self._resolve_model_code(model_ref)
            if wanted and wanted != code:
                raise BacktestError(
                    f"差异清单属于 {code}，与所选候选模型 {wanted} 不一致"
                )

        # 验收时按当前材料状态重新对账，确保失效合同被实时排除。
        run = self.get_run(diff_list["run_id"])
        recon = self._build_reconciliation(
            run,
            {"id": diff_list.get("model_id"), "模型代码": code,
             "模型名称": diff_list.get("model_name"), "模型版本": ""},
        ) if run is not None else None
        stats = recon["stats"] if recon else diff_list.get("stats", {})
        notice = recon["notice"] if recon else diff_list.get("notice", "")
        trace = self._grade_trace(diff_list, recon)

        rows = store.rows("bt_acceptance")
        acceptance_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        conclusion = self._conclusion(stats, recon.get("regenerate_required") if recon else diff_list.get("regenerate_required"))
        acceptance = {
            "id": acceptance_id,
            "验收编号": f"ACC-{acceptance_id:04d}",
            "accepted_at": now_text(),
            "actor": actor,
            "model_code": code,
            "model_name": diff_list.get("model_name"),
            "diff_list_id": diff_list["id"],
            "diff_list_no": diff_list["清单编号"],
            "run_id": diff_list["run_id"],
            "run_no": diff_list["run_no"],
            "stats": stats,
            "regenerate_required": bool(recon["regenerate_required"]) if recon else bool(diff_list.get("regenerate_required")),
            "notice": notice,
            "conclusion": conclusion,
            "grade_trace": trace,
            "online_grade_unchanged": all(t["grade_unchanged"] for t in trace) if trace else True,
        }
        with store.edit("bt_acceptance"):
            store.rows("bt_acceptance").append(acceptance)

        # 回写风险模型模块的验收状态（只写验收信息，不触碰 risk_result）。
        risk_models = store.rows("risk_model")
        target = next(
            (r for r in risk_models if r.get("候选标记") and r.get("模型代码") == code),
            None,
        )
        if target is not None:
            with store.edit("risk_model"):
                records = store.rows("risk_model")
                row = resolve_ref(records, target["id"])
                assert row is not None
                row["验收状态"] = "已验收"
                row["选用差异清单"] = diff_list["清单编号"]
                row["选用差异清单id"] = diff_list["id"]
                row["验收统计"] = stats
                row["验收结论"] = conclusion
                row["验收时间"] = acceptance["accepted_at"]

        with store.edit("bt_diff_list"):
            records = store.rows("bt_diff_list")
            row = resolve_ref(records, diff_list["id"])
            if row is not None:
                row["status"] = "已选用"
                row["acceptance_id"] = acceptance_id

        return acceptance

    def accept_via_action(self, risk_model_id: int, remark: str | None) -> tuple[dict[str, Any] | None, str]:
        """供 ``POST /api/risk_model/{id}/actions {"action":"模型验收"}`` 调用。"""
        risk_row = resolve_ref(store.rows("risk_model"), risk_model_id)
        if risk_row is None:
            return None, f"风险模型 {risk_model_id} 不存在"
        code = risk_row.get("模型代码")
        diff_ref: Any = (remark or "").strip() or None
        if diff_ref is None:
            candidates = [
                d for d in self.list_diff_lists() if d.get("model_code") == code
            ]
            if not candidates:
                return None, "请先在「批量回测」执行对账并生成差异清单，再选用差异清单执行模型验收"
            diff_ref = candidates[0]["id"]
        try:
            acceptance = self.accept_model(code, diff_ref, actor="风险模型动作验收")
        except BacktestError as exc:
            return None, str(exc)
        row = resolve_ref(store.rows("risk_model"), risk_model_id)
        stats = acceptance["stats"]
        message = (
            f"模型验收完成：选用差异清单 {acceptance['diff_list_no']}，"
            f"升级 {stats.get('upgraded', 0)}、降级 {stats.get('downgraded', 0)}、"
            f"一致 {stats.get('consistent', 0)}、失败 {stats.get('failed', 0)}、"
            f"排除 {stats.get('excluded', 0)}；关联已发布评估在线等级维持原值。"
        )
        return row, message

    def _resolve_model_code(self, ref: Any) -> str | None:
        if ref is None:
            return None
        row = resolve_ref(self.models(), ref, ("模型代码", "模型名称"))
        if row:
            return row.get("模型代码")
        risk_row = resolve_ref(store.rows("risk_model"), ref, ("模型版本",))
        if risk_row and risk_row.get("模型代码"):
            return risk_row["模型代码"]
        text = str(ref).strip()
        return text if text in CANDIDATE_PROFILES else None

    def _grade_trace(self, diff_list: dict[str, Any], recon: dict[str, Any] | None) -> list[dict[str, Any]]:
        source_items = (recon or {}).get("items") or diff_list.get("items") or []
        trace: list[dict[str, Any]] = []
        for item in source_items:
            evaluation = resolve_ref(
                store.rows("risk_result"),
                item.get("evaluation_id"),
                ("评估编号",),
            ) or resolve_ref(store.rows("risk_result"), item.get("evaluation_no"), ("评估编号",))
            current_grade = (evaluation or {}).get("风险等级")
            adopted_grade = item.get("original_grade")
            trace.append({
                "sample_code": item.get("sample_code"),
                "contract_code": item.get("contract_code"),
                "evaluation_id": (evaluation or {}).get("id", item.get("evaluation_id")),
                "evaluation_no": item.get("evaluation_no"),
                "adopted_grade": adopted_grade,
                "current_online_grade": current_grade,
                "grade_unchanged": str(current_grade or "") == str(adopted_grade or ""),
                "source": item.get("original_source", (evaluation or {}).get("采用状态", "")),
                "diff_type": item.get("diff_type"),
                "status": item.get("status"),
            })
        return trace

    def trace_evaluation(self, evaluation_ref: int | str) -> dict[str, Any]:
        evaluation = resolve_ref(store.rows("risk_result"), evaluation_ref, ("评估编号",))
        if evaluation is None:
            raise BacktestError(f"已发布评估 {evaluation_ref} 不存在")
        sample = next(
            (s for s in self.samples() if s.get("评估编号") == evaluation.get("评估编号")),
            None,
        )
        adopted_grade = (sample or {}).get("原始等级", evaluation.get("风险等级"))
        current_grade = evaluation.get("风险等级")
        return {
            "evaluation": evaluation,
            "evaluation_id": evaluation.get("id"),
            "evaluation_no": evaluation.get("评估编号"),
            "contract_no": evaluation.get("合同编号"),
            "adopted_grade": adopted_grade,
            "current_online_grade": current_grade,
            "grade_unchanged": str(current_grade or "") == str(adopted_grade or ""),
            "source": f"{evaluation.get('采用状态', '已发布')} · {evaluation.get('来源模型', '')} · {evaluation.get('发布版本', '')}",
            "message": "回测与验收只读取已发布评估，不回写在线等级；线上已采用等级保持原值且来源可追溯。",
        }

    def trace_run(self, run_id: int | str) -> dict[str, Any]:
        run = self.get_run(run_id)
        if run is None:
            raise BacktestError(f"回测批次 {run_id} 不存在")
        traces = [self.trace_evaluation(item["evaluation_no"]) for item in run.get("items", [])]
        return {
            "run_id": run["id"],
            "run_no": run["回测编号"],
            "traces": traces,
            "all_unchanged": all(t["grade_unchanged"] for t in traces),
            "message": "回测对照的全部已发布评估在线等级均维持原值。",
        }

    def _conclusion(self, stats: dict[str, int], regenerate: bool | None) -> str:
        parts = [
            f"按差异清单可核对样例统计：升级 {stats.get('upgraded', 0)} 项、"
            f"降级 {stats.get('downgraded', 0)} 项、一致 {stats.get('consistent', 0)} 项、"
            f"失败 {stats.get('failed', 0)} 项、排除 {stats.get('excluded', 0)} 项"
        ]
        if regenerate:
            parts.append("存在材料失效排除项，建议重新生成可用样本清单后复验；本次验收不改动线上等级")
        elif stats.get("failed"):
            parts.append("存在原文缺失失败项，失败项不计入一致，可单独续做后再复验")
        else:
            parts.append("差异清单口径完整，候选模型验收结果可计入升降级统计；线上已采用等级保持可追溯")
        return "；".join(parts)


class BacktestModuleService(BaseModuleService):
    """把 bt_run 聚合文档暴露到通用资源路由（/api/backtest）。"""

    MODULE = "bt_run"
    ENTITY = "批量回测批次"
    LIST_FIELDS = ["回测编号", "名称", "status", "进度", "created_at", "creator"]
    REQUIRED_FIELDS = ["回测编号"]
    STATUS_ORDER = ["执行中", "已完成", "部分失败"]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []


backtest_service = BacktestService()
backtest_module_service = BacktestModuleService()
