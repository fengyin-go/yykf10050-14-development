"""批量回测候选分类器的跨模块验收测试。

按验收脚本的顺序覆盖：
1. 八条已复核原文整组输入、两个候选模型，计数 1 条变高 / 1 条失败 / 其余一致；
2. 空原文项单独再次执行，退出原因保留，成功项等级与来源不变；
3. 对账期间把关联合同标记为材料失效，对账排除该项并提示重新生成可用样本清单；
4. 从模型验收选用差异清单，回查关联已发布评估，在线等级维持原值、来源可追溯；
5. 合同材料更正不改变已核定状态；风险模型动作入口同样可选用差异清单验收。
"""
from __future__ import annotations

import os

# 独立验收仓库，避免与开发库互相污染；必须在导入 app 之前设置。
_TEST_DB = "/tmp/workbench-backtest-acceptance.sqlite3"
os.environ["WORKBENCH_DB"] = _TEST_DB

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import store

client = TestClient(app)

EIGHT_SAMPLE_IDS = [1, 2, 3, 4, 5, 6, 7, 8]
TWO_MODEL_IDS = [1, 2]


@pytest.fixture(scope="module", autouse=True)
def _restore_material_after_module():
    """模块结束后把演练用的 BT-C-08 恢复为材料有效，避免污染共享仓库。"""
    yield
    with store.edit("contract"):
        rows = store.rows("contract")
        for row in rows:
            if row.get("合同编号") == "BT-C-08":
                row["材料状态"] = "材料有效"
                row["material_invalid"] = False
                row["材料失效原因"] = None
    with store.edit("risk_model"):
        for row in store.rows("risk_model"):
            if row.get("模型代码") in ("CAND-A", "CAND-B") and row.get("候选标记"):
                row["验收状态"] = "待验收"
                row["选用差异清单"] = None
                row["选用差异清单id"] = None
                row["验收统计"] = None
                row["验收结论"] = None
                row["验收时间"] = None


@pytest.fixture(scope="module")
def run_id() -> int:
    resp = client.post(
        "/api/backtest/runs",
        json={"sample_ids": EIGHT_SAMPLE_IDS, "model_ids": TWO_MODEL_IDS,
              "group_name": "验收脚本-八条整组"},
    )
    body = resp.json()
    assert resp.status_code == 200 and body["ok"], body
    return body["run"]["id"]


class TestBatchBacktestScenario:
    def test_catalog_has_eight_reviewed_texts_and_two_models(self):
        resp = client.get("/api/backtest/catalog")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["samples"]) == 8
        assert len(data["models"]) == 2
        assert {m["模型代码"] for m in data["models"]} == {"CAND-A", "CAND-B"}
        empty = [s for s in data["samples"] if not (s.get("条款原文") or "").strip()]
        assert len(empty) == 1 and empty[0]["样本编号"] == "BTS-03"
        # 八条原文都关联已办理合同与已发布评估来源。
        for sample in data["samples"]:
            assert sample["合同编号"].startswith("BT-C-")
            assert sample["采用来源"].startswith("线上已采用")

    def test_group_run_counts_one_upgrade_one_failure_six_consistent(self, run_id):
        resp = client.get(f"/api/backtest/runs/{run_id}")
        body = resp.json()
        assert body["ok"]
        run = body["run"]
        assert len(run["items"]) == 8 * 2
        for model_code in ("CAND-A", "CAND-B"):
            summary = next(m for m in run["summary"]["by_model"]
                           if m["model_code"] == model_code)
            assert summary["total"] == 8
            assert summary["consistent"] == 6, summary
            assert summary["upgraded"] == 1, summary
            assert summary["downgraded"] == 0, summary
            assert summary["failed"] == 1, summary
            assert summary["excluded"] == 0, summary
        upgrades = [it for it in run["items"] if it["diff_type"] == "升级"]
        assert {(it["sample_code"], it["candidate_grade"], it["original_grade"])
                for it in upgrades} == {("BTS-02", "高", "中")}
        failures = [it for it in run["items"] if it["status"] == "失败"]
        assert {it["sample_code"] for it in failures} == {"BTS-03"}
        assert all(it["fail_reason"]["code"] == "EMPTY_SOURCE_TEXT" for it in failures)
        assert all("原文缺失" in it["exit_reason"] for it in failures)
        # 复核标签与候选结果一致：变高项正是人工复核确认为高风险的样例。
        upgrade_item = upgrades[0]
        assert upgrade_item["label_grade"] == "高"
        assert upgrade_item["label_match"] is True

    def test_retry_empty_item_alone_keeps_reason_and_success_sources(self, run_id):
        run = client.get(f"/api/backtest/runs/{run_id}").json()["run"]
        empty = next(it for it in run["items"]
                     if it["sample_code"] == "BTS-03" and it["model_code"] == "CAND-A")
        success = next(it for it in run["items"]
                       if it["sample_code"] == "BTS-01" and it["model_code"] == "CAND-A")
        reason = empty["exit_reason"]
        source_snapshot = (
            success["candidate_grade"], success["original_grade"],
            success["original_source"], success["evaluation_no"],
        )

        # 未选择任何项时拒绝续做。
        bad = client.post(f"/api/backtest/runs/{run_id}/retry", json={}).json()
        assert bad["ok"] is False

        resp = client.post(
            f"/api/backtest/runs/{run_id}/retry",
            json={"item_ids": [empty["id"]]},
        )
        body = resp.json()
        assert body["ok"], body
        after = body["run"]
        retried = next(it for it in after["items"] if it["id"] == empty["id"])
        assert retried["status"] == "失败"
        assert retried["exit_reason"] == reason  # 退出原因保留
        assert retried["fail_reason"]["code"] == "EMPTY_SOURCE_TEXT"
        assert retried["retry_count"] == 1
        assert len(retried["retries"]) == 1
        assert retried["retries"][0]["exit_reason"] == reason

        untouched_success = next(
            it for it in after["items"]
            if it["sample_code"] == "BTS-01" and it["model_code"] == "CAND-A"
        )
        assert (
            untouched_success["candidate_grade"],
            untouched_success["original_grade"],
            untouched_success["original_source"],
            untouched_success["evaluation_no"],
        ) == source_snapshot  # 成功项等级和来源不变

        # 另一个模型的空原文项未被本次单项续做触及。
        other_empty = next(
            it for it in after["items"]
            if it["sample_code"] == "BTS-03" and it["model_code"] == "CAND-B"
        )
        assert other_empty["retry_count"] == 0

    def test_material_correction_on_approved_contract_keeps_status(self):
        resp = client.post(
            "/api/contract/102/actions",
            json={"action": "材料更正", "remark": "历史回测期间收到材料更正：补充签署页"},
        )
        body = resp.json()
        assert body["ok"], body
        assert body["entry"]["status"] == "已确认"
        assert body["entry"]["材料状态"] == "材料有效"
        assert int(body["entry"]["材料版本"]) >= 2
        assert any(rec["action"] == "材料更正" for rec in body["entry"]["材料记录"])

    def test_invalidate_contract_before_reconcile_then_exclude_or_regenerate(self, run_id):
        # 通过统一动作接口把 BT-C-08（BTS-08 关联合同）标为材料失效。
        resp = client.post(
            "/api/contract/108/actions",
            json={"action": "标记材料失效", "remark": "回测对账请求未返回前标记材料失效"},
        )
        body = resp.json()
        assert body["ok"], body
        assert body["entry"]["材料状态"] == "材料失效"

        recon = client.get(
            f"/api/backtest/runs/{run_id}/reconciliation", params={"model_id": "CAND-A"}
        ).json()
        assert recon["ok"]
        stats = recon["stats"]
        assert stats["excluded"] == 1
        assert stats["consistent"] == 5
        assert stats["upgraded"] == 1
        assert stats["failed"] == 1
        assert stats["countable"] == 6
        assert recon["regenerate_required"] is True
        assert "重新生成可用样本清单" in recon["notice"]
        invalid = recon["material_invalid_contracts"]
        assert [c["合同编号"] for c in invalid] == ["BT-C-08"]
        s08 = next(it for it in recon["items"] if it["sample_code"] == "BTS-08")
        assert s08["excluded"] is True and s08["status"] == "已排除"
        assert "材料失效" in s08["exclude_reason"]

        # 重新生成可用样本清单：空原文与材料失效各排除一条，仅剩 6 条可用。
        sl = client.get("/api/backtest/available-samples").json()["sample_list"]
        assert sl["total"] == 8
        assert sl["usable_count"] == 6
        assert sl["excluded_count"] == 2
        excluded_codes = {e["样本编号"] for e in sl["excluded"]}
        assert excluded_codes == {"BTS-03", "BTS-08"}

    def test_diff_list_acceptance_keeps_online_grade_traceable(self, run_id):
        # 选用 CAND-A 的对账结果生成持久化差异清单。
        dl_resp = client.post(
            f"/api/backtest/runs/{run_id}/diff-lists", json={"model_id": "CAND-A"}
        )
        dl = dl_resp.json()["diff_list"]
        assert dl["stats"]["excluded"] == 1
        assert dl["stats"]["upgraded"] == 1

        acc_resp = client.post(
            "/api/backtest/acceptance",
            json={"model_id": "CAND-A", "diff_list_id": dl["id"]},
        )
        acc_body = acc_resp.json()
        assert acc_body["ok"], acc_body
        acceptance = acc_body["acceptance"]
        assert acceptance["stats"]["upgraded"] == 1
        assert acceptance["stats"]["consistent"] == 5
        assert acceptance["stats"]["failed"] == 1
        assert acceptance["stats"]["excluded"] == 1
        assert acceptance["regenerate_required"] is True
        assert acceptance["online_grade_unchanged"] is True
        assert len(acceptance["grade_trace"]) == 8

        # 风险模型模块留下验收选用痕迹。
        rm = client.get("/api/risk_model/101").json()
        assert rm["验收状态"] == "已验收"
        assert rm["选用差异清单"] == dl["清单编号"]
        assert rm["选用差异清单id"] == dl["id"]
        assert rm["验收统计"]["upgraded"] == 1

        # 回查关联的已发布评估：在线等级维持原值（BT-C-08 仍为低风险）。
        ev08 = client.get("/api/risk_result/108").json()
        assert ev08["风险等级"] == "低"
        trace02 = client.get("/api/backtest/evaluations/RISK-BT-02").json()
        assert trace02["grade_unchanged"] is True
        assert trace02["adopted_grade"] == "中"
        assert trace02["current_online_grade"] == "中"
        assert "线上已采用" in trace02["source"]

        run_trace = client.get(f"/api/backtest/runs/{run_id}/trace").json()
        assert run_trace["all_unchanged"] is True
        assert len(run_trace["traces"]) == 16

        # 通用资源路由也能读到回测批次（/api/backtest/{id}）。
        generic = client.get(f"/api/backtest/{run_id}")
        assert generic.status_code == 200
        assert generic.json()["回测编号"].startswith("BT-RUN-")

    def test_risk_model_action_accepts_with_selected_diff_list(self, run_id):
        dl = client.post(
            f"/api/backtest/runs/{run_id}/diff-lists", json={"model_id": "CAND-B"}
        ).json()["diff_list"]
        resp = client.post(
            "/api/risk_model/102/actions",
            json={"action": "模型验收", "remark": str(dl["id"])},
        )
        body = resp.json()
        assert body["ok"], body
        assert body["entry"]["验收状态"] == "已验收"
        assert body["entry"]["选用差异清单"] == dl["清单编号"]
        # 验收动作回执明确计数且声明线上等级不变。
        assert "升级 1" in body["message"] and "在线等级维持原值" in body["message"]

        # 不存在的差异清单给出可读失败，而不是 500。
        bad = client.post(
            "/api/backtest/acceptance", json={"diff_list_id": 999999}
        ).json()
        assert bad["ok"] is False

    def test_batch_module_alias_entry_is_equivalent(self):
        # 前面的失效演练会把 BT-C-08 置为材料失效；别名测试先恢复材料有效，
        # 以保证八条样例的整组计数回到 6 一致 / 1 升级 / 1 失败 的基线口径。
        restore = client.post(
            "/api/backtest/material",
            json={"contract_id": 108, "state": "材料有效", "reason": "别名测试前恢复"},
        )
        assert restore.json()["ok"]

        # 批量审核路径下的等价入口 /api/batch/backtest/* 同样可用。
        catalog = client.get("/api/batch/backtest/catalog")
        assert catalog.status_code == 200 and len(catalog.json()["samples"]) == 8

        resp = client.post(
            "/api/batch/backtest",
            json={"sample_ids": ["BTS-01", "BTS-02", "BTS-03", "BTS-04",
                                 "BTS-05", "BTS-06", "BTS-07", "BTS-08"],
                  "model_ids": ["CAND-A", "CAND-B"]},
        )
        body = resp.json()
        assert resp.status_code == 200 and body["ok"], body
        for model in body["summary"]["by_model"]:
            assert (model["consistent"], model["upgraded"], model["failed"]) == (6, 1, 1)

        alias_run_id = body["run"]["id"]
        recon = client.get(
            f"/api/batch/backtest/runs/{alias_run_id}/reconciliation",
            params={"model_id": "CAND-B"},
        ).json()
        assert recon["stats"]["consistent"] == 6
        assert recon["stats"]["upgraded"] == 1
        assert recon["stats"]["failed"] == 1
