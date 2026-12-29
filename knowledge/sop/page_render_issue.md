---
scenario: 页面展示异常
order_status: ANY
id: page_render_issue
version: v1
required_steps:
- kind: skill
  name: page-display-check
- kind: tool
  name: read_code
  args:
    keyword: OrderPage
allowed_tools:
- get_order
- search_logs
- get_trace
- read_code
---
# 页面展示异常

## 现象
订单页面某个模块空白、数据显示错误或加载失败，但订单本身数据正常。

## 排查顺序
1. 先排查客户端逻辑：该模块的展示条件、字段取值与兜底逻辑。
2. 再看后端接口返回：用订单号和接口关键字查日志，拿到 traceId，核对返回值。
3. 最后判断问题归属：客户端问题、服务端问题，还是下游数据问题。

## 处理方案
- 客户端问题：转交客户端同学修复，附上接口返回作为依据。
- 服务端问题：定位报错节点后，转交对应服务负责人。
