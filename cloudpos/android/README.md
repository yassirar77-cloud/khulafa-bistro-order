# MejaPOS Android app (till + print bridge)

The app restaurants install on the till tablet. It does two things:

1. **Till**: shows `{server}/till` full screen (WebView, screen stays on).
2. **Print bridge**: the cloud server cannot reach the printers in the shop, so a foreground service
   (`PrintService`) asks the server for print jobs and sends the raw ESC/POS bytes to the printers:
   network printers over raw TCP (port 9100) and Bluetooth printers over the serial port profile.

Package `my.mejapos.till`, Android 7 (API 24) and newer, plain Java, no Gradle, no libraries.

## Build

Needs a JDK plus the Android build tools (35) and platform 35, unzipped anywhere under one folder.

    SDK=<folder with the unzipped build tools and platform> KEYSTORE=<mejapos-release.jks> KEYPASS=<password> \
      cloudpos/android/build.sh <version code> <version name>

Output: `cloudpos/static/download/mejapos.apk` (signed, `apksigner verify` is run by the script).
The key alias is `mejapos` (override with `KEYALIAS`). The version name must equal `BridgeCore.APP_VERSION`
(it is sent to the server as `app_version`); the script refuses to build when they differ.
**Keep the keystore safe and out of the repository**: an update only installs over the old app when it is
signed with the same key.

Icons: `python3 tools/make_icon.py` (Pillow) rewrites `res/mipmap-*/ic_launcher.png`.

## Test (on a normal computer, no Android)

    JSON_JAR=<org.json jar, e.g. json-20240303.jar from Maven Central> cloudpos/android/test/run.sh

Runs the real socket code (`EscPosLan`) and the real poll logic (`BridgeCore`, `Http`) against a fake
server and fake printers on localhost: bytes arrive unchanged, refused / silent / stuck printers fail
quickly, lost acknowledgements, no double printing, order per printer, 401, backoff.

## Files

| File | What |
|---|---|
| `EscPosLan.java` | bytes -> network printer. No Android imports. |
| `Http.java` | JSON POST with `HttpURLConnection` (10 s connect, 15 s read, redirects not followed). No Android imports. |
| `BridgeCore.java` | the poll / print / report logic and its stored state. `org.json` only. |
| `BtPrinter.java` | bytes -> Bluetooth printer. |
| `App.java` | pairing (server + device token in SharedPreferences), the one `BridgeCore`. |
| `PrintService.java` | foreground service: the loop thread, wake lock + Wi-Fi lock, notifications. |
| `SetupActivity`, `TillActivity`, `StatusActivity` | the three screens. |

## Contract with the server

**Pair** (setup screen): `POST {server}/api/bridge/pair`

    {"code":"123456","device_name":"<Build.MODEL>"}
    200 -> {"device_token":"...","device_id":1,"outlet_name":"..."}
    other -> {"detail":"..."}   (shown to the user; a FastAPI validation list shows its first "msg")

**Poll** (service, repeating): `POST {server}/api/bridge/poll`, header `Authorization: Bearer <device_token>`

    {"app_version":"1.0","results":[{"job_id":123,"ok":true,"error":""}]}
    200 -> {"jobs":[{"job_id":123,"kind":"kot","title":"KOT #12 Table 5",
                     "printer":{"id":1,"name":"Kitchen","conn":"lan","host":"192.168.1.50","port":9100,"bt_mac":""},
                     "data_b64":"<base64 of raw ESC/POS bytes>"}],
            "poll_seconds":2}
    401 -> device token revoked: the app forgets the pairing, stops the service, shows the setup screen

What the app does with it:

- `conn` `lan`: TCP to `host:port`, 4 s connect timeout. `conn` `bluetooth`: serial port profile to `bt_mac`
  (the printer must be paired in Android's Bluetooth settings; Android 12+ needs the "Nearby devices" permission,
  asked on the till screen when first needed and by a button on the status screen).
- Jobs for one printer print one at a time in the order of `jobs`; different printers print side by side.
  When a printer fails, the later jobs for that printer **in the same answer** are reported failed without
  being tried (so a later ticket never prints ahead of an earlier one, and a dead printer costs one timeout, not one per ticket).
- Every result is written to storage first and sent in the next poll's `results`. It is removed only after
  that poll returned 200 **with a JSON body that has a `jobs` array** (a Wi-Fi login page is not the server).
  So the server can receive the same result more than once: treat results as idempotent.
- The last 200 job ids that printed OK are remembered. If the server hands one of them out again, it is not
  printed again, only reported `ok:true` again. A job reported `ok:false` that is handed out again is printed.
- After a batch the app polls again after 0.25 s to deliver the results; otherwise it waits `poll_seconds`
  (clamped to 1..30). Errors: wait 2 s, 5 s, then 10 s between tries.
- Pairing again or unpairing clears the stored results, printed ids and the print list (job ids belong to one pairing).

`window.MejaBridge` in the till page: `isApp()` -> `true`; `status()` -> JSON string
`{"paired":true,"lastPollOk":true,"lastPollAt":<epoch ms>,"queued":<jobs printing now + results not yet confirmed>,"lastError":""}`;
`openSettings()` opens the status screen. The WebView's user agent ends with `MejaPOSApp/1.0`.

## Limits to know

- "OK" means the printer accepted all bytes. A raw-socket printer does not tell the app that the paper ran out
  after it took the data.
- If the app is killed in the instant between the printer taking the bytes and the result being stored, that
  ticket can print a second time when the server hands it out again. A ticket is never dropped without a result.
- If a connection breaks half way through a ticket, the job is reported failed; a retry prints the whole ticket again.
- There is no start-on-boot: the service starts when the app is opened. On phones with aggressive battery
  saving, set the app to "unrestricted" battery use.
