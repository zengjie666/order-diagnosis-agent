---
name: payment-callback-check
description: 订单显示待支付时，检查是否存在支付回调成功但状态未更新的日志，并返回 traceId
auto: false
---
# 支付回调检查

需要调用日志工具（search_logs）。仅当订单状态为待支付，且用户反馈“已付款”时使用。
用订单号加关键字 pay_callback 查日志，ERROR 优先、时间最新优先，返回 traceId 供后续查链路。
