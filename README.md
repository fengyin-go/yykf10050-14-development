# 合同审查台

本地NLP模型根据合同条款段落判断风险级别与缺失条款，展示判断依据并将模糊条款交给人工复核。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 合同登记 | `contract` | 合同 | 合同编号、合同名称、签约主体 |
| 条款抽取 | `clause` | 条款 | 条款编号、条款内容、条款分类 |
| 风险模型 | `risk_model` | 风险模型 | 模型版本、训练样本、准确率值 |
| 风险评估 | `risk_result` | 风险评估 | 评估编号、条款编号、风险等级 |
| 人工复核 | `review` | 人工复核 | 复核编号、原评估结果、复核意见 |
| 条款模板 | `template` | 条款模板 | 模板名称、条款分类、标准表述 |
| 缺失条款 | `gap` | 缺失条款 | 合同编号、缺失类型、影响程度 |
| 签约主体 | `party` | 签约主体 | 主体名称、信用等级、历史纠纷 |
| 期限管理 | `deadline` | 期限 | 期限编号、起算日期、截止日期 |
| 修订记录 | `amendment` | 修订记录 | 修订编号、修订内容、修订原因 |
| 关键词库 | `keyword` | 关键词 | 关键词、风险权重、匹配模式 |
| 训练样本 | `train_data` | 训练样本 | 样本编号、条款原文、标注结果 |
| 版本比对 | `compare` | 版本比对 | 比对编号、源版本号、目标版本 |
| 法规库 | `statute` | 法规 | 法规编号、法规名称、发布单位 |
| 纠错反馈 | `feedback` | 纠错 | 纠错编号、原预测项、正确结果 |
| 义务矩阵 | `obligation` | 义务矩阵 | 义务编号、责任主体、义务内容 |
| 违约金条款 | `penalty` | 违约金 | 条款编号、触发条件、计算方式 |
| 历史合同 | `history` | 历史合同 | 合同编号、合同摘要、履行状态 |
| 批量审核 | `batch` | 批量审核 | 批次编号、合同数量、审核进度 |
| 审核报告 | `report` | 审核报告 | 报告编号、合同编号、风险汇总 |

## 候选分类器批量回测（批量审核扩展）

批量审核页内嵌「候选分类器批量回测」面板（独立路由 `/backtest`，左侧导航「批量回测」），
对八条已复核原文（`BTS-01~08`，集合 `bt_sample`）整组回测两个候选分类器
（`CAND-A` 基线词表模型、`CAND-B` 扩展加权模型，引擎见 `app/backtest_engine.py`），
并对照八条已办理合同（`BT-C-01~08`）的线上已采用评估（`RISK-BT-01~08`）。

验收口径（与 `backend/tests/test_backtest_scenario.py` 一致）：

- 八条 × 两个模型共 16 个回测项；每个模型下固定为 **一致 6、变高/升级 1（`BTS-02`：候选「高」 vs 线上「中」）、失败 1（`BTS-03` 空原文，退出码 `EMPTY_SOURCE_TEXT`）**。
- 失败项不计入一致；空原文项可按回测项单独「再次执行」，退出原因原样保留、`retry_count` 累加；只重算被选中的项，成功项的等级与采用来源不变。
- 合同可走通用动作接口 `POST /api/contract/{id}/actions`（`{"action":"材料更正"}` / `{"action":"标记材料失效","remark":...}`）。对账实时读取材料状态：`BT-C-08` 失效后，差异清单将 `BTS-08` 排除（一致变为 5、排除 1），并返回 `regenerate_required=true` 与「需要重新生成可用样本清单」提示；`GET /api/backtest/available-samples` 重新生成可用清单。
- 模型验收 `POST /api/backtest/acceptance` 选用持久化差异清单（`bt_diff_list`），按可核对样例统计升降级，回写 `risk_model` 的验收状态与选用清单，但**不回写 `risk_result`**；`GET /api/backtest/evaluations/RISK-BT-xx` 回查已发布评估，在线等级维持原值且带来源追溯。风险模型行也可通过 `POST /api/risk_model/101|102/actions`（`{"action":"模型验收","remark":"<差异清单id>"}`）完成验收。

主要接口（同时挂载 `/api/batch/backtest/*` 等价别名）：

| 方法与路径 | 作用 |
| --- | --- |
| `GET /api/backtest/catalog` | 八条样例、两个模型、关联合同/评估/候选模型目录 |
| `POST /api/backtest/runs` | 整组批量回测，体 `{sample_ids, model_ids}`（id 或业务编号均可） |
| `GET /api/backtest/runs/{id}` | 回测批次与全部回测项、分模型计数 |
| `POST /api/backtest/runs/{id}/retry` | 选中项单独续做，体 `{item_ids}` 或 `{sample_ids, model_ids}` |
| `GET /api/backtest/runs/{id}/reconciliation?model_id=CAND-A` | 对账差异视图（实时材料排除与重生成提示） |
| `POST /api/backtest/runs/{id}/diff-lists` | 生成持久化差异清单 |
| `GET /api/backtest/diff-lists`、`GET /api/backtest/diff-lists/{id}` | 差异清单列表/差异页明细 |
| `GET /api/backtest/available-samples` | 重新生成可用样本清单 |
| `POST /api/backtest/material` | 直接登记合同材料失效/恢复 |
| `POST /api/backtest/acceptance` | 选用差异清单执行模型验收 |
| `GET /api/backtest/runs/{id}/trace`、`GET /api/backtest/evaluations/{ref}` | 回查关联已发布评估与在线等级 |

回测数据集合 `bt_sample / candidate_model / bt_run / bt_diff_list / bt_acceptance / bt_sample_list`
与既有模块共用 `app/store.py` 的 SQLite 仓库；基线记录由 `app/backtest_data.py` 提供并在服务启动时幂等 upsert。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
