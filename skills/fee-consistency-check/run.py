from app.core.evidence import Evidence


async def run(ctx):
    from app.skills.registry import SkillResult

    order = ctx.order
    fees = order.get("fees") or []
    total = round(sum(f.get("amount", 0) for f in fees), 2)
    paid = round(order.get("pay_amount", 0), 2)
    if abs(total - paid) < 0.01:
        return SkillResult("fee-consistency-check", True, ["费用项之和与实付金额一致"])
    items = "、".join(f"{f['item']}={f['amount']}" for f in fees)
    msg = f"费用项之和 {total} 与实付金额 {paid} 不一致，差额 {round(paid - total, 2)}；费用项：{items}"
    return SkillResult(
        "fee-consistency-check", False, [msg],
        [Evidence(id="", kind="skill_finding", summary=msg)],
    )
