package demo.page;

// Example display rules for the local demonstration.
public class OrderPage {
    public boolean showShipmentPanel(String status) {
        return "SHIPPED".equals(status);
    }
}
