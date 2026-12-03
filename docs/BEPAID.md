# bePaid pilot: sandbox only

Jarvis never accepts card numbers or creates payouts, refunds or debits.
All hosted checkout requests set `test: true` on the server. There is no live toggle.
Shop ID and Secret Key use HTTP Basic over HTTPS, not OAuth. Enter secrets only
in the Jarvis connection form. The Secret Key and the connection settings are
encrypted using Integration Engine's credential store.

1. Obtain test shop credentials, its public RSA key and (for ERIP only) the
   test service number from bePaid. The connection check uses bePaid's
   read-only BYN balance API; the shop must have access to it. If unavailable,
   confirm the shop's supported balance direction/parameters with bePaid.
2. Optionally set `JARVIS_BEPAID_WEBHOOK_ORIGIN=https://your-host.example` in the
   systemd environment. Expose only the necessary ingress through the reverse
   proxy and set a request-size limit. The app builds a dedicated callback from
   that origin. It validates HTTP Basic and the RSA signature on the untouched
   body before any state change. Without the origin, use the status action.
3. In Integration Engine, connect **bePaid (тест)**. In chat, request a test
   link with an explicit unique order ID, method (card or ERIP) and amount in
   BYN. The action is classified sensitive and requires approval. Open the
   resulting hosted page yourself with the provider's test data; Jarvis does
   not send the link or submit payment.
4. Run `bepaid_get_status` for a particular order, or `bepaid_list_orders` for
   the last 50 orders in the selected shop. The status is marked paid only
   for verified evidence matching the test flag, tracking ID, amount and BYN.
   Duplicate callbacks do not duplicate orders. Unrecognized or unsuccessful
   callbacks never mark a payment as successful.

A timeout while creating a link leaves the order in `reconciliation_required`.
Jarvis does not send another checkout for that shop/order ID. An operator must
reconcile the tracking ID in the merchant portal before any retry with a new
order ID. Handling failed checkouts beyond reporting their unpaid state, and live
enablement, are out of scope. The first authenticated test with bePaid is a separate deployment gate.

Reference: [credentials](https://docs.bepaid.by/ru/using_api/id_key/),
[checkout](https://docs.bepaid.by/ru/integration/widget/payment_token/),
[webhook verification](https://docs.bepaid.by/ru/using_api/webhooks/).
