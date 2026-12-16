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

The finished app is served at `/download/khulafa-cashier.apk` (also on `/apps`).
The screens themselves come from the website, so updating the website updates the app;
a new app file is only needed to change the app shell itself.

Build (no Gradle): needs JDK, Android build-tools 35 and platform 35 from
dl.google.com/android/repository (`build-tools_r35_linux.zip`, `platform-35_r02.zip`), and a signing key.
Keep the same signing key for every new version, or tablets must uninstall the old app first.

    SDK=/path/to/sdk KEYSTORE=/path/to/key.jks KEYPASS=... android/build.sh <version code> <version name>
