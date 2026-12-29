---
scenario: 支付成功但订单状态未更新
order_status: UNPAID
id: payment_callback_missing
version: v1
required_steps:
- kind: tool
  name: search_logs
  args:
    keyword: pay_callback
    minutes: 240
allowed_tools:
- get_order
- search_logs
- get_trace
- read_code
---
# 支付成功但订单状态未更新

## 现象
用户反馈已经付款，订单详情仍显示待支付，或者超时后被自动关闭。

## 排查步骤
1. 确认订单当前状态与创建时间，判断是否已被超时关单。
2. 用订单号加关键字 pay_callback 查询日志，优先看 ERROR 日志，再取时间最新的一条。
3. 拿到 traceId 后查看调用链，定位报错节点，常见在支付回调服务验签或状态机流转处。
4. 必要时读取回调处理代码，确认状态机是否拒绝了当前流转。

## 常见原因
- 回调验签失败，回调被丢弃。
- 订单已被超时关闭，状态机拒绝从已关闭流转到已支付。
- 回调重复到达，幂等逻辑误判。

## 处理方案
- 回调被丢弃：确认支付渠道已扣款后，走补偿接口重放回调。
- 已被关闭但已扣款：走退款流程，或按规则恢复订单，二选一并记录。
