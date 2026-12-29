---
scenario: 订单费用金额不一致
order_status: ANY
id: fee_mismatch
version: v1
required_steps:
- kind: skill
  name: fee-consistency-check
allowed_tools:
- get_order
- search_logs
---
# 订单费用金额不一致

## 现象
订单实付金额与各费用项之和对不上，或用户反馈多扣、少扣。

## 排查步骤
1. 列出订单的费用项：费用项、支付方、收款方、金额、费率。
2. 核对各费用项金额之和与订单实付金额是否一致。
3. 对不一致的费用项，检查是否有退款、优惠或费率调整。

## 处理方案
- 费用项缺失或重复：按费用表修正，并走补偿或退差价流程。
- 费率配置错误：提交规则配置修正，并评估历史订单影响。
