# MejaPOS (cloud restaurant POS)

A separate product from the Khulafa voice app in the repo root. It shares no code or
database with it, so the voice app keeps running unchanged.

- `/` cloud dashboard (owner / manager), `/till` till (staff PIN), `/q/<token>` customer QR page, `/manual` user manual
- `android/` the Android app: till shell + print bridge to ESC/POS printers (LAN port 9100 or Bluetooth)
- Voice / other systems send orders with `POST /api/v1/orders` (see dashboard > Settings > Voice & online orders)

## Run

    pip install -r requirements.txt
    uvicorn cloudpos.app:app --host 0.0.0.0 --port 8000

## Environment variables

| Name | What |
|---|---|
| `CLOUDPOS_DATABASE_URL` | Postgres URL. Unset: local file `cloudpos.db` (testing only). |
| `CLOUDPOS_SECRET` | Long random text. Required in production (protects staff PIN lookups). |
| `CLOUDPOS_SIGNUP_CODE` | If set, a new restaurant can only sign up with this invite code. |
| `CLOUDPOS_PUBLIC_URL` | Public address, used inside table QR codes. |
| `CLOUDPOS_RESEND_API_KEY` + `CLOUDPOS_MAIL_FROM` | Report e-mails through Resend, or |
| `CLOUDPOS_SMTP_HOST` / `_PORT` / `_USER` / `_PASS` + `CLOUDPOS_MAIL_FROM` | through any SMTP mailbox. |
| `CLOUDPOS_BRAND` | Product name shown by `/healthz` (screens say MejaPOS). |

Run one server process (login attempt limits are kept in memory).

## Tests

    python -m pytest tests/test_cloudpos.py -q -o addopts=""
    JSON_JAR=<org.json jar> cloudpos/android/test/run.sh     # Android print logic on a JVM

## Not done yet

Real-device test of the Android app and real printers; Bluetooth printing (compiled only);
online payment; e-invoice (LHDN); stock; refunds of paid bills; offline mode.
