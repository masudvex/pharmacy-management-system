"""Payment gateways.

mock         for testing: shows a fake pay page. NEVER use in production (PAYMENT_GATEWAY_MODE=live turns it off).
sslcommerz   cards, bKash/Nagad/others through SSLCommerz's hosted page.
bkash        bKash tokenized checkout (direct merchant account).
nagad        needs Nagad's merchant keys and RSA signing; not built yet.

Every gateway returns the same thing from start(): a URL to send the customer to.
Money is only marked paid after verify() confirms with the gateway server-to-server.
"""
from decimal import Decimal

import requests
from django.conf import settings

from apps.core.exceptions import BusinessError

TIMEOUT = 20


class GatewayError(BusinessError):
    def __init__(self, message):
        super().__init__(message, code="gateway")


def is_mock():
    return settings.PAYMENT_GATEWAY_MODE != "live"


def callback_url(path):
    return f"{settings.PUBLIC_URL.rstrip('/')}/api/v1/shop/pay/callback/{path}/"


# ------------------------------------------------------------------ SSLCommerz
def _ssl_base():
    return "https://sandbox.sslcommerz.com" if settings.SSLCOMMERZ_SANDBOX else "https://securepay.sslcommerz.com"


def ssl_start(payment, order):
    if not settings.SSLCOMMERZ_STORE_ID:
        raise GatewayError("Card payment is not set up yet (SSLCOMMERZ_STORE_ID missing).")
    data = {
        "store_id": settings.SSLCOMMERZ_STORE_ID, "store_passwd": settings.SSLCOMMERZ_STORE_PASSWORD,
        "total_amount": str(payment.amount), "currency": "BDT", "tran_id": payment.tran_id,
        "success_url": callback_url("sslcommerz/success"), "fail_url": callback_url("sslcommerz/fail"),
        "cancel_url": callback_url("sslcommerz/cancel"), "ipn_url": callback_url("sslcommerz/ipn"),
        "cus_name": order.ship_name, "cus_email": "noreply@example.com", "cus_add1": order.ship_address[:200],
        "cus_city": "Dhaka", "cus_postcode": "1000", "cus_country": "Bangladesh", "cus_phone": order.ship_phone,
        "shipping_method": "NO", "product_name": f"Order {order.code}", "product_category": "Pharmacy",
        "product_profile": "general", "num_of_item": order.lines.count(),
    }
    try:
        r = requests.post(f"{_ssl_base()}/gwprocess/v4/api.php", data=data, timeout=TIMEOUT)
        body = r.json()
    except (requests.RequestException, ValueError) as e:
        raise GatewayError(f"Could not reach the payment gateway: {e}")
    if body.get("status") != "SUCCESS" or not body.get("GatewayPageURL"):
        raise GatewayError(f"Gateway refused the payment: {body.get('failedreason', 'unknown reason')}")
    return body["GatewayPageURL"], body.get("sessionkey", ""), body


def ssl_verify(payment, params):
    """Ask SSLCommerz whether val_id is a real, paid transaction for this exact order and amount."""
    val_id = params.get("val_id")
    if not val_id:
        raise GatewayError("No validation id from the gateway.")
    try:
        r = requests.get(f"{_ssl_base()}/validator/api/validationserverAPI.php", params={
            "val_id": val_id, "store_id": settings.SSLCOMMERZ_STORE_ID,
            "store_passwd": settings.SSLCOMMERZ_STORE_PASSWORD, "format": "json"}, timeout=TIMEOUT)
        body = r.json()
    except (requests.RequestException, ValueError) as e:
        raise GatewayError(f"Could not verify with the gateway: {e}")
    ok = (body.get("status") in ("VALID", "VALIDATED") and body.get("tran_id") == payment.tran_id
          and body.get("currency", "BDT") in ("BDT",) and Decimal(str(body.get("amount", "0"))) == payment.amount)
    return ok, val_id, body


# ------------------------------------------------------------------ bKash
def _bkash_token():
    if not (settings.BKASH_BASE_URL and settings.BKASH_APP_KEY):
        raise GatewayError("bKash is not set up yet (BKASH_* settings missing).")
    try:
        r = requests.post(f"{settings.BKASH_BASE_URL}/tokenized/checkout/token/grant",
                          json={"app_key": settings.BKASH_APP_KEY, "app_secret": settings.BKASH_APP_SECRET},
                          headers={"username": settings.BKASH_USERNAME, "password": settings.BKASH_PASSWORD},
                          timeout=TIMEOUT)
        return r.json()["id_token"]
    except (requests.RequestException, KeyError, ValueError) as e:
        raise GatewayError(f"bKash login failed: {e}")


def _bkash_headers(token):
    return {"Authorization": token, "X-APP-Key": settings.BKASH_APP_KEY}


def bkash_start(payment, order):
    token = _bkash_token()
    try:
        r = requests.post(f"{settings.BKASH_BASE_URL}/tokenized/checkout/create", headers=_bkash_headers(token), json={
            "mode": "0011", "payerReference": order.ship_phone, "callbackURL": callback_url("bkash"),
            "amount": str(payment.amount), "currency": "BDT", "intent": "sale",
            "merchantInvoiceNumber": payment.tran_id}, timeout=TIMEOUT)
        body = r.json()
    except (requests.RequestException, ValueError) as e:
        raise GatewayError(f"Could not reach bKash: {e}")
    if not body.get("bkashURL"):
        raise GatewayError(f"bKash refused the payment: {body.get('statusMessage', 'unknown reason')}")
    return body["bkashURL"], body["paymentID"], body


def bkash_verify(payment, params):
    """Execute the payment after the customer approved it, then check amount and invoice."""
    payment_id = params.get("paymentID") or payment.gateway_ref
    if params.get("status") != "success":
        return False, payment_id, {"status": params.get("status")}
    token = _bkash_token()
    try:
        r = requests.post(f"{settings.BKASH_BASE_URL}/tokenized/checkout/execute", headers=_bkash_headers(token),
                          json={"paymentID": payment_id}, timeout=TIMEOUT)
        body = r.json()
    except (requests.RequestException, ValueError) as e:
        raise GatewayError(f"Could not confirm with bKash: {e}")
    ok = (body.get("statusCode") == "0000" and body.get("transactionStatus") == "Completed"
          and body.get("merchantInvoiceNumber") == payment.tran_id
          and Decimal(str(body.get("amount", "0"))) == payment.amount)
    return ok, body.get("trxID", payment_id), body


# ------------------------------------------------------------------ entry points
def available_methods():
    methods = ["COD"]
    if is_mock():
        return ["COD", "BKASH", "NAGAD", "CARD"]
    if settings.BKASH_APP_KEY:
        methods.append("BKASH")
    if settings.SSLCOMMERZ_STORE_ID:
        methods.append("CARD")  # SSLCommerz hosted page also offers bKash / Nagad / cards
    return methods


def start(payment, order):
    """Returns (redirect_url, gateway_ref, raw)."""
    if is_mock():
        return f"{settings.PUBLIC_URL.rstrip('/')}/pay/mock?tran_id={payment.tran_id}", "", {"mock": True}
    if payment.method == "BKASH":
        return bkash_start(payment, order)
    if payment.method == "CARD":
        return ssl_start(payment, order)
    raise GatewayError(f"{payment.get_method_display()} online payment is not available yet. Please choose another method.")


def verify(gateway, payment, params):
    if gateway == "sslcommerz":
        if params.get("status") not in ("VALID", "VALIDATED"):
            return False, "", {"status": params.get("status")}
        return ssl_verify(payment, params)
    if gateway == "bkash":
        return bkash_verify(payment, params)
    raise GatewayError("Unknown gateway.")
