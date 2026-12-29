from app.core.evidence import Evidence


async def run(ctx):
    from app.skills.registry import SkillResult

    order = ctx.order
    displayed = order.get("displayed_status")
    if not displayed or displayed == order.get("status"):
        return SkillResult("page-display-check", True, ["没有发现可确认的展示差异"])
    finding = f"订单状态为 {order.get('status')}，模拟页面展示状态为 {displayed}"
    return SkillResult("page-display-check", False, [finding],
                       [Evidence("", "skill_finding", finding)])
