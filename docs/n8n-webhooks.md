# Z Cloud Voice webhooks (n8n and other automation)

Z Cloud Voice publishes platform events and delivers them as **signed HTTPS webhooks**.
Register endpoints in **HQ Admin → Webhooks** (Super Admin or Full Admin). The signing secret
(`whsec_…`) is shown **once** when you create or rotate an endpoint.

## Events

`tenant.onboarded`, `billing.activated`, `billing.expiring`, `api.quota_low`, `call.completed`,
`demo.requested` (plus `webhook.test` from the Test button). Subscribe an endpoint to specific
events or to `*`.

## Request

`POST <your url>` with a JSON body:

```json
{ "id": 42, "type": "call.completed", "organization_id": 7, "created_at": "...", "data": { } }
```

Headers: `X-ZCloud-Event`, `X-ZCloud-Delivery`, `X-ZCloud-Timestamp` (unix seconds) and
`X-ZCloud-Signature: sha256=<hex>` where the hex is `HMAC_SHA256(secret, "<timestamp>.<raw body>")`.

Reject deliveries whose timestamp is more than 5 minutes old (replay protection). Return any
2xx to acknowledge; anything else is retried after 1 min, 5 min, 30 min, 2 h and 12 h
(6 attempts in total), then marked failed. Use `X-ZCloud-Delivery` to de-duplicate.

## n8n

Add a **Webhook** node (POST, Raw Body on), then a **Code** node:

```js
const crypto = require('crypto');
const secret = 'whsec_...';                       // from HQ Admin (store as an n8n credential)
const h = $input.first().json.headers;
const raw = $input.first().binary?.data ? Buffer.from($input.first().binary.data.data, 'base64').toString() : JSON.stringify($input.first().json.body);
const ts = h['x-zcloud-timestamp'];
if (Math.abs(Date.now() / 1000 - Number(ts)) > 300) throw new Error('stale webhook');
const expected = 'sha256=' + crypto.createHmac('sha256', secret).update(`${ts}.${raw}`).digest('hex');
if (!crypto.timingSafeEqual(Buffer.from(expected), Buffer.from(h['x-zcloud-signature'] || ''))) {
  throw new Error('bad signature');
}
return $input.all();
```

Verify against the **raw** body exactly as received; re-serialised JSON will not match.

## Self-hosted n8n on a private network

Private/loopback targets are blocked by default (SSRF guard). If n8n runs on the same host or a
private network, set `HQ_WEBHOOK_ALLOW_PRIVATE=true` on the API.
