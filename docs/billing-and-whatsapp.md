# Billing (Razorpay), WhatsApp OTP and the welcome e-mail

## Account states
| State | Meaning | Can do |
|---|---|---|
| `PENDING` | Self-signed-up, not paid yet | Sign in, see profile and **Plan & Payment** |
| `ACTIVE` | Paid, or activated by an HQ admin | Everything |
| `SUSPENDED` | Suspended in HQ | Profile and billing page only; payment never lifts a suspension |

While `PENDING` or `SUSPENDED`, the API answers `403` (header `X-ZCloud-Error: billing_required` or
`account_suspended`) to: creating agents (`/workflow/create/*`, duplicate), creating/starting/resuming/redialing
campaigns, creating runs, and starting live calls. Accounts created by an HQ admin start `ACTIVE`.

## Plans (HQ only)
`/hq-admin` -> **Plans**: name, price (paise/cents internally), currency (INR/USD), validity days, monthly minutes.
There is no public pricing page. In **Clients**, "Billing plan" assigns the plan a client will pay for; leave it on
"Client chooses" and they pick from the active plans after signing in. The charged amount always comes from the
database, never from the browser.

## Razorpay setup
1. Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` (API) and optionally `NEXT_PUBLIC_RAZORPAY_KEY_ID` (UI).
2. Dashboard -> Webhooks: URL `<BACKEND_API_ENDPOINT>/api/v1/billing/razorpay/webhook`, a secret of your choice
   (`RAZORPAY_WEBHOOK_SECRET`), events `payment.captured` and `order.paid`.
3. Flow: `POST /api/v1/billing/razorpay/create-order` -> Checkout -> `POST /billing/razorpay/verify` (browser) and
   the webhook (safety net). Both are idempotent: the plan is granted once, `billing.activated` is published once and
   the welcome e-mail is sent once. Webhook signature = HMAC-SHA256(secret, raw body) in `X-Razorpay-Signature`.
4. Renewals extend from the current expiry; a mismatching paid amount is ignored.

## WhatsApp OTP (phone sign-in and password reset)
Set `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_OTP_TEMPLATE_NAME` (an approved Meta
*authentication* template; `WHATSAPP_OTP_TEMPLATE_LANGUAGE`, `WHATSAPP_OTP_TEMPLATE_HAS_BUTTON` if it has no
copy-code button). Without them every phone endpoint answers `503 ... not configured` and the UI says so.
A user links a number once under **Plan & Payment** (verified by a code); after that the login page's WhatsApp tab
and `/auth/reset-password` work. Codes: 6 digits, stored hashed, 10 minutes, single use, 5 attempts, 60 s resend
cooldown, 5 codes/hour/number. Unknown numbers get the same reply as known ones.

## Welcome e-mail
Sent via SMTP (`SMTP_*`, from `SMTP_FROM`, e.g. zclouddigitech@gmail.com) when a PENDING client is activated
(Razorpay or HQ) and when HQ onboards a client. Without SMTP it is skipped and logged; the HQ onboarding response
reports `welcome_email_sent`. Event `billing.activated` (`source`: `razorpay`, `hq`, `hq_onboarding`) goes to the HQ
event bus for n8n.
