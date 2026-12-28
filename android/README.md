# Khulafa Cashier (Android)

A small Android app around the website's cashier screen (`/cashier`):
first start shows the branch picker (`/pilih`), then the cashier screen, full screen.
The screen never sleeps, the bell rings without a tap, and the table number is
spoken with the tablet's own text-to-speech (Malay voice if installed).

While another app is on screen (a bank app to check a QR payment, the POS), a small
background watcher (`OrderWatchService`) keeps checking for new orders: bell on the alarm
volume, the table number spoken, a notification that opens the cashier screen, and a
reminder every 30 s (20 times at most) while orders wait. It needs the notification
permission; on phones with aggressive battery savers set the app's battery use to
"unrestricted".

If the server refuses the PIN (3 times in a row), the watcher says so: a notification "PIN salah. Order TIDAK masuk",
the bell and the spoken words (3 times at most, 10 minutes apart). It clears itself once the PIN is accepted.

The finished app is served at `/download/khulafa-cashier.apk` (also on `/apps`).
The screens themselves come from the website, so updating the website updates the app;
a new app file is only needed to change the app shell itself.

Build (no Gradle): needs JDK, Android build-tools 35 and platform 35 from
dl.google.com/android/repository (`build-tools_r35_linux.zip`, `platform-35_r02.zip`), and a signing key.
Keep the same signing key for every new version, or tablets must uninstall the old app first.
The first key (versions 1.0 and 1.1) was lost; Khulafa Cashier 1.2 (28 Dec 2026) is signed with a new one, certificate SHA-256 `a264ed82…533fdf81`.

    SDK=/path/to/sdk KEYSTORE=/path/to/key.jks KEYPASS=... android/build.sh <version code> <version name>

## Aisha Cashier (restaurants that subscribe)

The same source builds a second, separate app for restaurants that subscribe to Aisha through BinaApp:
name "Aisha Cashier", its own icon, package `my.binaapp.aishacashier`, served at `/download/aisha-cashier.apk`.
Its first screen is `/mula`, which asks for the restaurant code; it never shows Khulafa's branch list, and
without a code it goes back to that screen. It opens the site at `aisha.binaapp.my` (a custom domain of the same
Render service; set `PUBLIC_URL=https://aisha.binaapp.my` there so the links sent to owners use it). What differs is in `flavors/aisha/res` only.

    FLAVOR=aisha SDK=/path/to/sdk KEYSTORE=/path/to/aisha-cashier.jks KEYPASS=... android/build.sh <version code> <version name>

It has its own signing key (not Khulafa Cashier's). The owner keeps that key file and its password.
