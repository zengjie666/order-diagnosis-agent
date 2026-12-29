from datetime import datetime

from app.core.evidence import Evidence

UNPAID_LIMIT_MIN = 30
SHIP_LIMIT_HOUR = 48


def _t(v):
    return datetime.fromisoformat(v) if v else None


async def run(ctx):
    from app.skills.registry import SkillResult

    o, now = ctx.order, ctx.now
    findings = []
    if o.get("status") == "UNPAID":
        age = (now - _t(o["created_at"])).total_seconds() / 60
        if age > UNPAID_LIMIT_MIN:
            findings.append(f"订单待支付已 {int(age)} 分钟，超过 {UNPAID_LIMIT_MIN} 分钟仍未关闭")
    if o.get("status") == "PAID" and not o.get("shipped_at"):
        hours = (now - _t(o["paid_at"])).total_seconds() / 3600
        if hours > SHIP_LIMIT_HOUR:
            findings.append(f"订单已支付 {int(hours)} 小时仍未发货，超过 {SHIP_LIMIT_HOUR} 小时")
    if not findings:
        return SkillResult("status-timeline-check", True, ["状态与时间节点正常"])
    return SkillResult(
        "status-timeline-check", False, findings,
        [Evidence(id="", kind="order_data", summary="；".join(findings))],
    )
