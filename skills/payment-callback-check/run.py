from app.core.evidence import Evidence


async def run(ctx):
    from app.skills.registry import SkillResult

    order = ctx.order
    if order.get("status") != "UNPAID":
        return SkillResult("payment-callback-check", True, ["订单不是待支付状态，无需检查"])
    logs = await ctx.call_tool(
        "search_logs", {"order_no": order["order_no"], "keyword": "pay_callback", "minutes": 240}
    )
    if not isinstance(logs, list) or not logs:
        return SkillResult("payment-callback-check", True, ["未发现支付回调日志"])
    top = logs[0]
    msg = f"发现支付回调日志：[{top.get('level')}] {top.get('service')}：{top.get('message')}"
    ev = Evidence(id="", kind="log", summary=msg, trace_id=top.get("trace_id"))
    return SkillResult("payment-callback-check", top.get("level") != "ERROR", [msg], [ev])
