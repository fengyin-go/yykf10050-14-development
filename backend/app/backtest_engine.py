"""候选分类器批量回测引擎。

两个候选模型都是本地、确定性的规则分级器，与 ``app.model.classify`` 同属
“条款原文关键词风险分级”路线：

* ``CAND-A`` 候选分类器甲：基线词表 + 去重命中计数 + 类目 argmax（与线上
  旧分类器同一套词表，便于对照原始风险输出）；
* ``CAND-B`` 候选分类器乙：扩展加权词表 + 出现次数累计 + 否定词窗口，
  输出分值与命中依据更细。

回测只接受可核对的条款原文；空原文由领域服务在调用引擎前判为失败，
引擎本身不对空文本产出等级。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# 风险等级由低到高，与 app.model.classify 的类目词汇保持一致。
LEVELS = ["低", "中", "高"]
LEVEL_RANK = {"低": 0, "中": 1, "高": 2}
GRADE_SCALE = "低 < 中 < 高"

# 候选甲：与 app.model.RISK_KW 相同的基线词表。
BASE_LEXICON: dict[str, list[str]] = {
    "高": ["违约金", "解除权", "赔偿", "单方终止", "不可撤销", "连带责任", "无条件"],
    "中": ["修改", "变更", "调整", "延期", "补充", "协商", "另行约定"],
    "低": ["确认", "通知", "送达", "备案", "登记", "附件"],
}

# 候选乙：扩展词表与权重（按出现次数累计），覆盖验收、异议、保密、诉讼等情形。
EXTENDED_LEXICON: dict[str, dict[str, int]] = {
    "高": {
        "违约金": 3,
        "解除权": 3,
        "解除合同": 3,
        "单方终止": 3,
        "赔偿": 2,
        "连带责任": 3,
        "无限连带": 3,
        "不可撤销": 2,
        "无条件": 2,
        "逾期付款": 2,
    },
    "中": {
        "质量异议": 2,
        "异议": 1,
        "保密": 2,
        "商业秘密": 2,
        "不可抗力": 2,
        "延期交付": 2,
        "另行约定": 2,
        "修改": 1,
        "变更": 1,
        "调整": 1,
        "延期": 1,
        "补充": 1,
        "协商": 1,
        "诉讼": 1,
        "仲裁": 1,
    },
    "低": {
        "附件": 1,
        "确认": 1,
        "通知": 1,
        "送达": 1,
        "备案": 1,
        "登记": 1,
        "验收": 1,
        "结算": 1,
        "沟通": 1,
        "联系人": 1,
    },
}

# 否定词：命中词前一个字是否定词时不计入（如“无违约金”）。
NEGATORS = ("无", "不", "未", "非")


@dataclass(frozen=True)
class CandidateProfile:
    code: str
    name: str
    version: str
    kind: str
    description: str


CANDIDATE_PROFILES: dict[str, CandidateProfile] = {
    "CAND-A": CandidateProfile(
        code="CAND-A",
        name="候选分类器甲",
        version="candidate-risk-a-1.0",
        kind="基线词表·去重计数",
        description="沿用线上旧词表的候选基线，按风险类目命中词数取最高等级。",
    ),
    "CAND-B": CandidateProfile(
        code="CAND-B",
        name="候选分类器乙",
        version="candidate-risk-b-2.1",
        kind="扩展加权词表·否定处理",
        description="扩展条款风险词表并按权重累计，识别否定表述，输出更细的判断依据。",
    ),
}


def _positive_occurrences(text: str, word: str) -> int:
    """统计 ``word`` 在原文中的肯定出现次数（紧邻否定词的命中不计）。"""
    count = 0
    start = 0
    while True:
        index = text.find(word, start)
        if index < 0:
            break
        prefix = text[max(0, index - 1):index]
        if not any(neg in prefix for neg in NEGATORS):
            count += 1
        start = index + len(word)
    return count


def _classify_a(text: str) -> dict[str, Any]:
    """候选甲：完全对齐 app.model.classify 的计数与并列优先（高>中>低）。"""
    scores: dict[str, int] = {}
    basis: list[dict[str, Any]] = []
    for grade in LEVELS[::-1] if False else ("高", "中", "低"):  # 保持词表插入顺序
        words = BASE_LEXICON[grade]
        hits = [word for word in words if word in text]
        if hits:
            scores[grade] = len(hits)
            for word in hits:
                basis.append({"word": word, "grade": grade, "count": text.count(word)})
    if not scores:
        return {
            "grade": None,
            "label": "未知",
            "score": 0,
            "confidence": 0.0,
            "matched": basis,
            "basis_text": "未命中任何风险关键词，无法给出等级",
        }
    grade = max(scores, key=scores.get)
    total = sum(scores.values())
    confidence = round(scores[grade] / total, 3)
    evidence = "；".join(f"{item['grade']}风险词「{item['word']}」×{item['count']}" for item in basis)
    return {
        "grade": grade,
        "label": f"{grade}风险",
        "score": scores[grade],
        "confidence": confidence,
        "matched": basis,
        "basis_text": f"命中{grade}类风险词 {scores[grade]} 个（共 {total} 个）：{evidence}",
    }


def _classify_b(text: str) -> dict[str, Any]:
    """候选乙：加权出现次数 + 否定窗口，按类目总分取最高等级。"""
    scores: dict[str, int] = {}
    basis: list[dict[str, Any]] = []
    for grade in ("高", "中", "低"):
        grade_score = 0
        for word, weight in EXTENDED_LEXICON[grade].items():
            occurrences = _positive_occurrences(text, word)
            if occurrences:
                gained = weight * occurrences
                grade_score += gained
                basis.append({
                    "word": word,
                    "grade": grade,
                    "count": occurrences,
                    "weight": weight,
                    "score": gained,
                })
        if grade_score:
            scores[grade] = grade_score
    if not scores:
        return {
            "grade": None,
            "label": "未知",
            "score": 0,
            "confidence": 0.0,
            "matched": basis,
            "basis_text": "未命中任何加权风险词，无法给出等级",
        }
    # 并列时按 高>中>低 的业务保守原则取较高风险。
    grade = max(LEVELS, key=lambda g: (scores.get(g, 0), LEVEL_RANK[g]))
    total = sum(scores.values())
    confidence = round(scores[grade] / total, 3)
    top = [item for item in basis if item["grade"] == grade]
    evidence = "；".join(
        f"「{item['word']}」×{item['count']}（权重{item['weight']}，+{item['score']}）"
        for item in sorted(top, key=lambda x: -x["score"])
    )
    return {
        "grade": grade,
        "label": f"{grade}风险",
        "score": scores[grade],
        "confidence": confidence,
        "matched": basis,
        "basis_text": f"{grade}类加权得分 {scores[grade]}（总分 {total}）：{evidence}",
    }


def classify_candidate(model_code: str, text: str) -> dict[str, Any]:
    """对一条可核对原文运行指定候选模型，返回结构化预测。"""
    profile = CANDIDATE_PROFILES.get(model_code)
    if profile is None:
        raise ValueError(f"未知候选模型：{model_code}")
    if not isinstance(text, str) or not text.strip():
        # 防御性兜底：领域服务应在调用前拦截空原文。
        return {
            "grade": None,
            "label": "原文缺失",
            "score": 0,
            "confidence": 0.0,
            "matched": [],
            "basis_text": "条款原文为空，模型不产出等级",
        }
    result = _classify_a(text) if model_code == "CAND-A" else _classify_b(text)
    result["model_code"] = model_code
    result["model_name"] = profile.name
    result["model_version"] = profile.version
    return result


def compare_grade(candidate_grade: str | None, original_grade: str | None) -> str | None:
    """对照候选结果与已办理合同的原始风险输出，返回 一致/升级/降级。"""
    if not candidate_grade or not original_grade:
        return None
    if candidate_grade not in LEVEL_RANK or original_grade not in LEVEL_RANK:
        return "一致" if candidate_grade == original_grade else None
    delta = LEVEL_RANK[candidate_grade] - LEVEL_RANK[original_grade]
    if delta > 0:
        return "升级"
    if delta < 0:
        return "降级"
    return "一致"
