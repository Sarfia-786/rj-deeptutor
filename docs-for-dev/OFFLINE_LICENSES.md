# Offline Pro and Team licenses

The billing API activates a signed license for the current account and stores its tier, expiration, and seat limit in `data/system/plans.json` under the runtime home. A dated license falls back to Free at expiration for ordinary accounts. Administrators retain their existing entitlement override. A lifetime license has no expiration. Activation needs no call to the issuer.

## Configure the verifier

For desktop and customer-operated installations, the issuer generates an Ed25519 key pair on its own machine. Distribute the public key with the installation. Keep the private key with the issuer.

```sh
umask 077
openssl genpkey -algorithm ED25519 -out issuer-private.pem
openssl pkey -in issuer-private.pem -pubout -out license-public.pem
```

Install `license-public.pem` under `data/system/` in the buyer's runtime home or set `DEEPTUTOR_LICENSE_PUBLIC_KEY_FILE` to its path in the API process. For Docker, mount the public file at `/app/data/system/license-public.pem`. The distribution operator supplies the trust key.

A centrally managed server can use HS256 instead. Generate a dedicated secret with `openssl rand -out license-hmac.key 32` and point `DEEPTUTOR_LICENSE_HMAC_KEY_FILE` at a protected copy. Anyone who holds that secret can issue licenses. Use this mode only where the issuer controls the verifier, and configure one verification mode per server.

## Issue a license

Get the buyer's `user_id` from `GET /api/billing/me` on their installation. From a source checkout with the server dependencies installed, run the issuer tool on the signing machine. It prints the signed license to standard output. Use the actual account ID and the purchased term and seat count.

```sh
python scripts/issue_offline_license.py --private-key issuer-private.pem \
  --user-id u_example --tier team --seats 12 --expires-at 2028-01-01T00:00:00Z
```

For a lifetime purchase, replace `--expires-at ...` with `--lifetime`. For a managed HMAC server, use `--hmac-key license-hmac.key` as the signing key option.

## Activate

Send the license to the buyer's API with their normal session. This example reads a JSON file containing `{"license_key":"<issued key>"}`.

```sh
curl --fail-with-body -X POST http://localhost:8001/api/billing/license/activate \
  -H "Authorization: Bearer $SESSION_TOKEN" -H 'Content-Type: application/json' \
  --data-binary @activation.json
```

A successful response contains the persisted `plan` with `source` set to `license_key`. The same account can reapply the key. When authentication is disabled, the backend uses its local admin account. The signature binds the license to an account ID. Separate offline installations that share an ID, such as `local-admin`, cannot enforce a global device count.

| HTTP status | Meaning |
| --- | --- |
| 200 | The account's signed plan was saved. |
| 400 | The license is invalid, expired, or belongs to a different account. |
| 401 | This installation requires a session. |
| 503 | The operator must configure a usable verification key. |

## Hosted Stripe billing

For hosted billing, set `DEEPTUTOR_STRIPE_SECRET_KEY`, `DEEPTUTOR_STRIPE_WEBHOOK_SECRET`, `DEEPTUTOR_STRIPE_PRO_PRICE_ID`, `DEEPTUTOR_STRIPE_TEAM_PRICE_ID`, and `DEEPTUTOR_STRIPE_APP_URL` in the API process. Use recurring prices and the public origin of the web app. Enable the customer portal in Stripe. Configure the signed webhook destination to deliver `checkout.session.completed`, `customer.subscription.updated`, and `customer.subscription.deleted` to `/api/billing/webhooks/stripe`.

An authenticated account can post `{"tier":"pro"}` or `{"tier":"team"}` to `/api/billing/checkout` and open the returned `url`. Use two distinct price IDs. Checkout links a single Stripe customer to the account before payment. Reopening the same plan reuses the pending link. Selecting the other plan expires that link first. After subscription confirmation, `POST /api/billing/portal` returns its management URL. The webhook stores event receipts and customer associations locally in `data/system/stripe.sqlite3`.

## Classroom seats

A Team account can create a classroom under **Settings → Classrooms** and invite instructors or members. The owner sponsors the seats, so learners can join with their existing accounts. Seats are pooled across the owner's classrooms. The owner counts once, each enrolled account counts once, and each unused invitation reserves one seat. Revoking an invitation or reaching its seven-day expiry releases the reservation. A Team license with a custom seat count uses that limit.

If the seat limit falls, the owner keeps a seat. The remaining seats go to distinct accounts in the order of their earliest current enrollment across the owner's classrooms. Members above the limit temporarily lose classroom access, including direct downloads. Their memberships remain intact and access resumes automatically when seats become available.

Owners and instructors can share documents from a locally managed knowledge base in their account library. Members can list and download shared documents. Removing the member revokes future downloads. Removing an instructor also revokes that instructor's shares and outstanding invitations. Classroom membership, invitations and share references are stored in `data/system/classrooms.sqlite3`.

## Referral rewards

Signed-in learners can share the code shown under Settings → Billing. Redeeming a
friend's code before the first tutor turn gives each account five extra turns
through midnight UTC. A successful sponsor can keep inviting learners but can
no longer redeem someone else's code. Renewals, plan tiers and seat limits keep
their usual billing rules.

`GET /api/billing/referral` returns the account's reusable code, eligibility,
successful invitation count, today's earned turns, and any prior receipt.
`POST /api/billing/referral/redeem` accepts `{"code": "..."}` and returns
the reward and its UTC deadline. Repeating the same redemption returns its
original receipt. The receipt and both quota credits commit together in the
local usage database.

## Personal model providers

Open Settings → Billing → Personal model providers, select OpenAI, OpenRouter,
or Groq, and enter the provider's model identifier and your own API key.
Select the saved model in the tutor's model picker. A Free account can use
one key per provider. Pro, Team and admin accounts can add multiple keys and
an optional economy model. Interactive turns use the primary model. Background
tasks such as titles and hints use the economy model while the paid entitlement
is active. The provider's existing round-robin and HTTP 429 retry logic handles
the active keys.

`GET /api/settings/byok` lists supported providers, model names and saved key
counts. `PUT /api/settings/byok/{provider}` accepts `model`, optional
`economy_model` and optional `keys`. Omitting keys preserves those already
saved. `DELETE /api/settings/byok/{provider}` revokes that selection. Keys
live in the owner's private secrets directory. Only a reference travels with
the chat. New requests after a downgrade use the primary model and first key.
