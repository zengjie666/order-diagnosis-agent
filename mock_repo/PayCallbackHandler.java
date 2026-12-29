package demo.pay;

/** 示例代码：支付回调处理（虚构，用于演示“读代码取证”）。 */
public class PayCallbackHandler {

    public void handle(PayCallback cb) {
        if (!verifySign(cb)) {
            // 验签失败：回调被直接丢弃，订单状态不会更新
            throw new SignatureException("invalid sign, orderNo=" + cb.getOrderNo());
        }
        Order order = orderRepository.findByOrderNo(cb.getOrderNo());
        // 状态机只允许 UNPAID -> PAID，其他状态的回调会被拒绝
        stateMachine.fire(order, OrderEvent.PAY_SUCCESS);
    }

    private boolean verifySign(PayCallback cb) {
        String expected = signer.sign(cb.getParams(), channelSecret(cb.getChannel()));
        return expected.equals(cb.getSign());
    }
}
