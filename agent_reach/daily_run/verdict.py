# -*- coding: utf-8 -*-
"""Verdict labels: 可做 / 观察 / 回避."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class VerdictResult:
    verdict: str
    confidence: str
    mss_final: float
    entry_price: Optional[float]
    stop_loss_price: Optional[float]
    invalidation: str
    reasoning: str
    downgrade_reasons: list[str] = field(default_factory=list)
    blocked: bool = False
    label_key: str = "watch"

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "confidence": self.confidence,
            "mss_final": self.mss_final,
            "entry_price": self.entry_price,
            "stop_loss_price": self.stop_loss_price,
            "invalidation": self.invalidation,
            "reasoning": self.reasoning,
            "downgrade_reasons": self.downgrade_reasons,
            "blocked": self.blocked,
            "label_key": self.label_key,
        }


def compute_mss(breakdown: dict[str, float], settings: dict[str, Any]) -> float:
    from agent_reach.daily_run.settings import effective_settings

    cfg = effective_settings(settings)
    weights = cfg.get("mss_weights", {})
    total = 0.0
    weight_sum = 0.0
    for key, weight in weights.items():
        if key in breakdown:
            total += float(breakdown[key]) * float(weight)
            weight_sum += float(weight)
    if weight_sum <= 0:
        return float(breakdown.get("total", 0))
    return round(total / weight_sum * (weight_sum if weight_sum < 1 else 1), 2)


def compute_verdict(snapshot: dict[str, Any], settings: dict[str, Any]) -> VerdictResult:
    """Compute trading label from MSS, technicals, and audit context."""
    labels = settings.get("verdict_labels", {})
    buy_label = labels.get("buy", "可做")
    watch_label = labels.get("watch", "观察")
    avoid_label = labels.get("avoid", "回避")

    from agent_reach.daily_run.harness_policy import threshold_default
    from agent_reach.daily_run.settings import effective_settings

    eff = effective_settings(settings)
    macro_veto = threshold_default(eff, "macro_veto")
    aggressive = threshold_default(eff, "aggressive_entry")
    high_pos = float(threshold_default(eff, "high_position_20d"))
    min_vol_ratio = float(threshold_default(eff, "min_volume_ratio"))
    max_vwap_dev = float(threshold_default(eff, "max_vwap_deviation_pct"))

    breakdown = snapshot.get("mss_breakdown") or {}
    mss = snapshot.get("mss_final")
    if mss is None:
        mss = compute_mss(breakdown, eff)
    mss = float(mss)

    price = _optional_float(snapshot.get("price"))
    ma20 = _optional_float(snapshot.get("ma20"))
    position_20d = _optional_float(snapshot.get("position_20d"))
    volume_ratio = _optional_float(snapshot.get("volume_ratio"))
    vwap_deviation = _optional_float(snapshot.get("vwap_deviation_pct"))
    change_pct = _optional_float(snapshot.get("change_pct"))

    downgrade: list[str] = []
    label_key = "watch"
    blocked = False
    confidence = "高"

    technical_complete = all(v is not None for v in (price, ma20, position_20d))

    if mss < macro_veto:
        label_key = "avoid"
        blocked = True
        reasoning = f"MSS {mss:.0f} 低于宏观一票否决线 {macro_veto:.0f}，禁止买入"
    elif not technical_complete:
        label_key = "watch"
        downgrade.append("缺少完整技术面数据（price/ma20/position_20d）")
        reasoning = f"MSS {mss:.0f}，但技术面数据不完整，仅观察"
        confidence = "中"
    elif mss < aggressive:
        label_key = "watch"
        reasoning = f"MSS {mss:.0f} 低于进攻阈值 {aggressive:.0f}，维持高现金观望"
        confidence = "中"
    else:
        label_key = "buy"
        reasoning = f"MSS {mss:.0f} 达进攻阈值，技术面共振允许条件性建仓"

    if position_20d is not None and position_20d > high_pos and mss < aggressive:
        if label_key == "buy":
            label_key = "watch"
        downgrade.append(f"20日价格位置 {position_20d:.0%} 偏高且 MSS 未达 {aggressive:.0f}")
        confidence = "中"

    if volume_ratio is None:
        if confidence == "高":
            confidence = "中"
        downgrade.append("缺少量比 volume_ratio")
    elif volume_ratio < min_vol_ratio:
        from agent_reach.daily_run.session_verdict_guards import format_volume_ratio_note

        note = format_volume_ratio_note(volume_ratio, change_pct, min_vol_ratio)
        if change_pct is not None and change_pct > 0:
            downgrade.append(note)
        elif label_key == "buy":
            label_key = "watch"
            downgrade.append(note)
        else:
            downgrade.append(note)

    if vwap_deviation is not None and abs(vwap_deviation) >= max_vwap_dev:
        if volume_ratio is not None and volume_ratio < min_vol_ratio:
            label_key = "avoid"
            blocked = True
            downgrade.append(f"VWAP 偏离 {vwap_deviation:.1%} 且量比不足")
        elif label_key == "buy":
            label_key = "watch"
            downgrade.append(f"VWAP 偏离 {vwap_deviation:.1%} 过大")

    if snapshot.get("audit_passed") is False:
        label_key = "watch" if label_key != "avoid" else "avoid"
        from agent_reach.daily_run.intraday_policy import intraday_audit_verdict_warn_only

        if not intraday_audit_verdict_warn_only(snapshot):
            blocked = True
        downgrade.append("数据审计未通过")
        confidence = "低"

    if not snapshot.get("structured_review_complete", True):
        if label_key == "buy":
            label_key = "watch"
        downgrade.append("未完成结构化复核")
        confidence = "低"

    from agent_reach.daily_run.berkshire.config import berkshire_enabled

    if berkshire_enabled(settings, key="info_richness_gate"):
        from agent_reach.daily_run.berkshire.info_richness import grade_info_richness

        richness = grade_info_richness(snapshot)
        if richness.get("blocks_aggressive") and label_key == "buy":
            label_key = "watch"
            downgrade.append(f"信息{richness.get('grade')}级：禁止激进建仓")
            if confidence == "高":
                confidence = "中"

    from agent_reach.daily_run.berkshire.investment_checklist import (
        apply_checklist_to_verdict_downgrade,
        evaluate_investment_checklist,
    )

    checklist = evaluate_investment_checklist(snapshot, settings=settings)
    apply_checklist_to_verdict_downgrade(downgrade, checklist=checklist)
    if checklist.get("block_buy") and label_key == "buy":
        label_key = "watch"
        if confidence == "高":
            confidence = "中"

    verdict_map = {"buy": buy_label, "watch": watch_label, "avoid": avoid_label}
    verdict = verdict_map[label_key]

    stop_loss = None
    entry = price
    if price is not None and ma20 is not None:
        from agent_reach.daily_run.harness_policy import runtime_float_default

        stop_pct = runtime_float_default(settings, "trading", "stop_loss_ma20_pct")
        stop_loss = round(min(ma20, price * (1 - stop_pct)), 2)

    invalidation = (
        f"MSS 跌破 {macro_veto:.0f} 或触发止损 "
        f"({stop_loss if stop_loss else 'MA20-4%'})"
    )

    return VerdictResult(
        verdict=verdict,
        confidence=confidence,
        mss_final=mss,
        entry_price=entry,
        stop_loss_price=stop_loss,
        invalidation=invalidation,
        reasoning=reasoning,
        downgrade_reasons=downgrade,
        blocked=blocked,
        label_key=label_key,
    )


def fuse_verdict_with_team(
    verdict: VerdictResult,
    snapshot: dict[str, Any],
    settings: dict[str, Any],
) -> VerdictResult:
    """Merge MSS verdict with Team supervisor, identifier block, and Buffett filter."""
    labels = settings.get("verdict_labels", {})
    buy_label = labels.get("buy", "可做")
    watch_label = labels.get("watch", "观察")
    avoid_label = labels.get("avoid", "回避")

    downgrade = list(verdict.downgrade_reasons)
    label_key = verdict.label_key
    blocked = verdict.blocked
    confidence = verdict.confidence
    reasoning = verdict.reasoning

    # Identifier block from team review
    team_review = snapshot.get("team_review") or {}
    if snapshot.get("identifier_blocked") or team_review.get("blocked"):
        if label_key == "buy":
            label_key = "watch"
        blocked = True
        reason = team_review.get("block_reason") or "专家鉴别 Agent 阻断"
        downgrade.append(reason)
        confidence = "低"

    # Team consensus label fusion
    consensus_label = snapshot.get("team_consensus_label") or team_review.get("consensus_label")
    if consensus_label:
        consensus_key = _label_to_key(consensus_label, labels)
        label_key = _merge_label_keys(label_key, consensus_key)
        if consensus_key == "avoid":
            blocked = True
        elif consensus_key == "watch" and label_key != "avoid":
            label_key = "watch"
        downgrade.append(f"Team 共识：{consensus_label}（{team_review.get('consensus_score', '—')} 分）")

    team_cfg = settings.get("team") or {}
    if team_review.get("counter_downgrade") and team_cfg.get("counter_thesis_downgrade", True) is not False:
        if label_key == "buy":
            label_key = "watch"
            counter = str(team_review.get("counter_thesis") or "反面检验触发")
            downgrade.append(f"Supervisor 反面检验降级：{counter[:96]}")
            if confidence == "高":
                confidence = "中"

    # Buffett hard veto when fundamentals present and fail
    buffett_blocked, buffett_notes = _check_buffett_filter(snapshot, settings)
    if buffett_blocked:
        if label_key == "buy":
            label_key = "watch"
        blocked = True
        downgrade.extend(buffett_notes)
        confidence = "低"

    # TSP Exchange Deviation Sentinel gate: downgrade buy if approaching limit
    tsp_blocked, tsp_notes = _check_tsp_deviation_filter(snapshot, settings)
    if tsp_blocked:
        if label_key == "buy":
            label_key = "watch"
        blocked = True
        downgrade.extend(tsp_notes)
        confidence = "低"

    verdict_map = {"buy": buy_label, "watch": watch_label, "avoid": avoid_label}
    return VerdictResult(
        verdict=verdict_map[label_key],
        confidence=confidence,
        mss_final=verdict.mss_final,
        entry_price=verdict.entry_price,
        stop_loss_price=verdict.stop_loss_price,
        invalidation=verdict.invalidation,
        reasoning=reasoning,
        downgrade_reasons=downgrade,
        blocked=blocked,
        label_key=label_key,
    )


def _label_to_key(label: str, labels: dict[str, str]) -> str:
    if label == labels.get("buy", "可做"):
        return "buy"
    if label == labels.get("avoid", "回避"):
        return "avoid"
    return "watch"


def _merge_label_keys(a: str, b: str) -> str:
    order = {"avoid": 0, "watch": 1, "buy": 2}
    return a if order.get(a, 1) <= order.get(b, 1) else b


def _check_buffett_filter(
    snapshot: dict[str, Any],
    settings: dict[str, Any],
) -> tuple[bool, list[str]]:
    bf = settings.get("buffett_filter", {})
    notes: list[str] = []
    blocked = False
    fields_present = 0
    failures = 0

    checks = [
        ("gross_margin", float(bf.get("min_gross_margin", 0.35)), lambda v, t: v >= t, "毛利率"),
        ("peg", float(bf.get("max_peg", 1.2)), lambda v, t: v < t, "PEG"),
        ("roe", float(bf.get("min_roe", 0.15)), lambda v, t: v >= t, "ROE"),
    ]
    for field, threshold, ok_fn, label in checks:
        val = _optional_float(snapshot.get(field))
        if val is None:
            continue
        fields_present += 1
        if not ok_fn(val, threshold):
            failures += 1
            notes.append(f"Buffett {label} 不达标（{val} vs 阈值 {threshold}）")

    if fields_present > 0 and failures > 0:
        blocked = True
    return blocked, notes


def _check_tsp_deviation_filter(
    snapshot: dict[str, Any],
    settings: dict[str, Any],
) -> tuple[bool, list[str]]:
    """Block buying if symbol 3-day return is in dangerous proximity to exchange limit."""
    tsp_cfg = dict((settings or {}).get("tsp_quant") or {})
    if not tsp_cfg.get("enabled", True) or not tsp_cfg.get("deviation_enabled", True):
        return False, []
    try:
        from agent_reach.daily_run.tsp.deviation_monitor import compute_exchange_deviation_risk
        # Ensure snapshot or nested quote/reference_price has candidate data
        risk = compute_exchange_deviation_risk(
            snapshot,
            warning_ratio=float(tsp_cfg.get("deviation_warning_ratio", 0.85)),
            block_ratio=float(tsp_cfg.get("deviation_block_buy_ratio", 0.90)),
        )
        if risk.get("blocked_buy"):
            return True, [f"TSP 交易所异动偏离监管风控：{risk.get('reason')}，禁止追高买入"]
    except Exception:
        pass
    return False, []


def _optional_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    return float(value)


def apply_intraday_macro_verdict_ceiling(
    evaluation: dict[str, Any],
    *,
    scans: list[dict[str, Any]],
    lookback_mss: float,
    settings: dict[str, Any],
) -> dict[str, Any]:
    """
    Cap or lift displayed verdict for macro/intraday gating (AR-23).

    Does not bypass buy gate, deploy caps, min_cash, sector_mss_mismatch, etc.
    """
    from agent_reach.daily_run.mss_forecast import (
        active_day_mss_forecast_upper,
        forecast_overrun_ceiling_lifted,
        macro_intraday_gating_active,
        mss_forecast_overrun_cfg,
    )

    cfg = mss_forecast_overrun_cfg(settings)
    if not cfg["enabled"]:
        return {}

    gating = macro_intraday_gating_active(settings)
    lifted = forecast_overrun_ceiling_lifted(scans, settings)
    if not gating and not lifted:
        return {}

    labels = settings.get("verdict_labels", {})
    buy_label = labels.get("buy", "可做")
    watch_label = labels.get("watch", "观察")

    verdict = evaluation.get("verdict")
    report = evaluation.get("report") or {}
    if not isinstance(verdict, VerdictResult):
        return {}

    label_key = verdict.label_key
    downgrade = list(verdict.downgrade_reasons)
    meta: dict[str, Any] = {
        "gating_active": gating,
        "ceiling_lifted": lifted,
        "lookback_mss": round(float(lookback_mss), 2),
    }
    upper = active_day_mss_forecast_upper(settings)
    if upper is not None:
        meta["forecast_upper"] = round(float(upper), 1)

    from agent_reach.daily_run.harness_policy import macro_veto_default

    macro_veto = macro_veto_default(settings)

    if gating and not lifted and label_key == "buy":
        label_key = "watch"
        downgrade.append("宏观/盘中门禁：verdict 上限「观察」（未达 forecast 上沿超限连击）")
        meta["ceiling"] = watch_label
    elif lifted and label_key == "watch":
        if float(lookback_mss) >= macro_veto:
            label_key = "buy"
            note = (
                f"AR-23：Lookback MSS {lookback_mss:.1f} 连续≥预测上沿"
                f"{f' {upper:.1f}' if upper is not None else ''}+{cfg['overrun_pts']:.0f}，"
                "verdict 上限升至「可做」（买入门禁仍生效）"
            )
            downgrade.append(note)
            meta["ceiling"] = buy_label
        else:
            meta["ceiling"] = watch_label
    else:
        meta["ceiling"] = buy_label if label_key == "buy" else watch_label

    if label_key == verdict.label_key and verdict.verdict == (
        buy_label if label_key == "buy" else watch_label
    ):
        return meta

    verdict_map = {"buy": buy_label, "watch": watch_label, "avoid": labels.get("avoid", "回避")}
    new_verdict = VerdictResult(
        verdict=verdict_map[label_key],
        confidence=verdict.confidence,
        mss_final=verdict.mss_final,
        entry_price=verdict.entry_price,
        stop_loss_price=verdict.stop_loss_price,
        invalidation=verdict.invalidation,
        reasoning=verdict.reasoning,
        downgrade_reasons=downgrade,
        blocked=verdict.blocked,
        label_key=label_key,
    )
    evaluation["verdict"] = new_verdict
    report["verdict"] = new_verdict.verdict
    report["downgrade_reasons"] = downgrade
    evaluation["report"] = report
    return meta
