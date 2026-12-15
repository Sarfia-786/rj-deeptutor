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
