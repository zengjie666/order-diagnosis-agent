"""模拟数据：订单、物流、日志、链路。全部为虚构，不涉及任何真实业务数据。"""
from __future__ import annotations

from datetime import datetime, timedelta


def _iso(dt: datetime) -> str:
    return dt.replace(microsecond=0).isoformat()


def make_orders(now: datetime | None = None) -> dict[str, dict]:
    now = now or datetime.now()
    base_fees = [
        {"item": "商品费", "payer": "buyer", "payee": "seller", "amount": 1000.0, "rate": None},
        {"item": "运费", "payer": "buyer", "payee": "platform", "amount": 20.0, "rate": None},
        {"item": "服务费", "payer": "buyer", "payee": "platform", "amount": 30.0, "rate": 0.03},
    ]
    person = {
        "buyer_name": "张三", "buyer_phone": "13800001234", "buyer_email": "zhangsan@example.com",
        "receiver_address": "上海市浦东新区某某路 100 号",
    }
    orders = {
        "202612240001": {   # 正常订单
            "order_no": "202612240001", "status": "SHIPPED", "pay_amount": 1050.0, "currency": "CNY",
            "created_at": _iso(now - timedelta(hours=30)), "paid_at": _iso(now - timedelta(hours=29)),
            "shipped_at": _iso(now - timedelta(hours=20)), "fees": base_fees, **person,
        },
        "202612240002": {   # 已付款但仍待支付（回调验签失败）
            "order_no": "202612240002", "status": "UNPAID", "pay_amount": 560.0, "currency": "CNY",
            "created_at": _iso(now - timedelta(hours=3)), "paid_at": None, "shipped_at": None,
            "fees": [{"item": "商品费", "payer": "buyer", "payee": "seller", "amount": 560.0, "rate": None}],
            **person,
        },
        "202612240003": {   # 已支付超 48 小时未发货
            "order_no": "202612240003", "status": "PAID", "pay_amount": 300.0, "currency": "CNY",
            "created_at": _iso(now - timedelta(hours=75)), "paid_at": _iso(now - timedelta(hours=74)),
            "shipped_at": None,
            "fees": [{"item": "商品费", "payer": "buyer", "payee": "seller", "amount": 300.0, "rate": None}],
            **person,
        },
        "202612240004": {   # 费用项之和与实付不一致
            "order_no": "202612240004", "status": "PAID", "pay_amount": 800.0, "currency": "CNY",
            "created_at": _iso(now - timedelta(hours=5)), "paid_at": _iso(now - timedelta(hours=5)),
            "shipped_at": None,
            "fees": [
                {"item": "商品费", "payer": "buyer", "payee": "seller", "amount": 750.0, "rate": None},
                {"item": "运费", "payer": "buyer", "payee": "platform", "amount": 30.0, "rate": None},
            ],
            **person,
        },
    }

    orders["202612240005"] = {**orders["202612240001"], "order_no": "202612240005",
                              "display_issue": "页面模块未显示", "displayed_status": "PAID"}
    for suffix in ("006", "007", "008"):
        no = "202612240" + suffix
        orders[no] = {**orders["202612240003"], "order_no": no}
    orders["202612240009"] = {
        **orders["202612240002"], "order_no": "202612240009", "pay_amount": 680.0,
        "fees": [{"item": "商品费", "payer": "buyer", "payee": "seller", "amount": 680.0, "rate": None}],
    }
    for no in ("202612240010", "202612240011"):
        orders[no] = {**orders["202612240003"], "order_no": no}
    orders["202612240012"] = {
        **orders["202612240004"], "order_no": "202612240012", "pay_amount": 1280.0,
        "fees": [{"item": "商品费", "amount": 1250.0}, {"item": "运费", "amount": 25.0}],
    }
    orders["202612240013"] = {
        **orders["202612240001"], "order_no": "202612240013",
        "display_issue": "物流模块显示待发货", "displayed_status": "PAID",
    }
    orders["202612240014"] = {
        **orders["202612240004"], "order_no": "202612240014", "pay_amount": 500.0,
        "fees": [{"item": "商品费", "amount": 500.0}, {"item": "服务费", "amount": 30.0}],
    }
    return orders


def make_logistics(order_no: str) -> dict:
    return {
        "order_no": order_no, "carrier": "示例快递", "tracking_no": "SF" + order_no[-8:],
        "promised_ship_hours": 48,
        "events": [{"ts": "示例时间", "desc": "已揽收"}, {"ts": "示例时间", "desc": "运输中"}],
    }


def make_logs(now: datetime | None = None) -> dict[str, list[dict]]:
    now = now or datetime.now()

    def log(mins_ago, level, service, message, trace_id):
        return {"ts": _iso(now - timedelta(minutes=mins_ago)), "level": level,
                "service": service, "message": message, "trace_id": trace_id}

    return {
        "202612240002": [
            log(178, "INFO", "pay-gateway", "pay_callback received channel=alipay status=SUCCESS", "trace-pay-0002"),
            log(177, "ERROR", "pay-callback-service",
                "pay_callback failed: SignatureException invalid sign, phone=13800001234", "trace-pay-0002"),
            log(60, "INFO", "order-service", "query order status=UNPAID", "trace-qry-0002"),
        ],
        "202612240003": [
            log(2800, "INFO", "fulfillment-service", "fulfillment check started", "trace-ful-0003"),
            log(2, "ERROR", "fulfillment-consumer", "message consumption failed for msg-202612240003", "trace-mq-0003"),
        ],
        "202612240009": [
            log(25, "INFO", "pay-gateway", "pay_callback received: payment success", "trace-pay-0009"),
            log(24, "ERROR", "order-service", "pay_callback state transition rejected: order already closed", "trace-pay-0009"),
        ],
        "202612240010": [
            log(2500, "INFO", "fulfillment-service", "fulfillment check started", "trace-ful-0010"),
            log(2499, "ERROR", "fulfillment-service", "fulfillment message delivery failed", "trace-ful-0010"),
        ],
        "202612240011": [
            log(2500, "INFO", "fulfillment-service", "fulfillment message delivered", "trace-ful-0011"),
            log(5, "ERROR", "fulfillment-consumer", "message processing failed: inventory allocation unavailable", "trace-mq-0011"),
        ],
        "202612240013": [
            log(10, "INFO", "order-service", "order response status=SHIPPED", "trace-page-0013"),
        ],
    }


def make_traces() -> dict[str, dict]:
    stack = (
        "demo.pay.SignatureException: invalid sign\n"
        "    at demo.pay.PayCallbackHandler.handle(PayCallbackHandler.java:9)\n"
        "    at demo.pay.CallbackController.notify(CallbackController.java:31)\n"
        "Caused by: java.security.InvalidKeyException: secret mismatch\n"
        "    at demo.pay.Signer.sign(Signer.java:52)\n"
        "    at demo.pay.PayCallbackHandler.verifySign(PayCallbackHandler.java:20)"
    )
    traces = {
        "trace-mq-0003": {"trace_id": "trace-mq-0003", "spans": [
            {"span_id": "m1", "parent_id": None, "service": "fulfillment-consumer",
             "operation": "consume", "duration_ms": 40, "status": "ERROR",
             "error": {"type": "ProcessingError", "message": "message processing failed", "stack": ""}}]},
        "trace-pay-0002": {
            "trace_id": "trace-pay-0002",
            "spans": [
                {"span_id": "s1", "parent_id": None, "service": "pay-gateway", "operation": "POST /notify",
                 "duration_ms": 180, "status": "OK"},
                {"span_id": "s2", "parent_id": "s1", "service": "order-service", "operation": "checkOrder",
                 "duration_ms": 12, "status": "OK"},
                {"span_id": "s3", "parent_id": "s1", "service": "pay-callback-service", "operation": "handle",
                 "duration_ms": 150, "status": "ERROR",
                 "error": {"type": "SignatureException", "message": "invalid sign", "stack": stack}},
                {"span_id": "s4", "parent_id": "s3", "service": "pay-callback-service", "operation": "verifySign",
                 "duration_ms": 3, "status": "ERROR",
                 "error": {"type": "InvalidKeyException", "message": "secret mismatch", "stack": stack}},
                {"span_id": "s5", "parent_id": "s1", "service": "audit-service", "operation": "record",
                 "duration_ms": 9, "status": "OK"},
            ],
        }
    }
    for trace_id, service, operation, message in (
        ("trace-pay-0009", "order-service", "applyPayment", "order already closed"),
        ("trace-ful-0010", "fulfillment-service", "publish", "message delivery failed"),
        ("trace-mq-0011", "fulfillment-consumer", "consume", "inventory allocation unavailable"),
    ):
        traces[trace_id] = {"trace_id": trace_id, "spans": [
            {"span_id": "s1", "parent_id": None, "service": service, "operation": operation,
             "duration_ms": 35, "status": "ERROR",
             "error": {"type": "BusinessError", "message": message, "stack": ""}}]}
    return traces


