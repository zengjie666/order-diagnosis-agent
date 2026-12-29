---
scenario: 超时未发货
order_status: PAID
id: shipping_timeout
version: v1
required_steps:
- kind: skill
  name: status-timeline-check
- kind: tool
  name: search_logs
  args:
    keyword: fulfillment-service
    minutes: 4320
allowed_tools:
- get_order
- get_logistics
- search_logs
- get_mq_delivery
- get_mq_consumption
- get_trace
- read_code
---
# 超时未发货

## 现象
订单已支付，超过承诺发货时间仍未发货，用户催促或触发赔付任务。

## 排查步骤
1. 查看订单支付时间与承诺发货时限，计算是否已超时。
2. 查看履约与分单日志，确认是否分单失败或库存占用异常。
3. 若有赔付任务，确认赔付规则是否已触发。

## 处理方案
- 分单失败：重新触发分单，并通知履约同学跟进。
- 库存异常：联系库存同学确认后，决定发货或取消并退款。
- 已满足赔付规则：确认赔付任务执行，记录结果。
