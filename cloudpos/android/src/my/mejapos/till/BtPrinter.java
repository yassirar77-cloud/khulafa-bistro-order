package my.mejapos.till;

import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothSocket;
import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Build;

import java.io.IOException;
import java.io.OutputStream;
import java.util.Locale;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;

/** Sends raw ESC/POS bytes to a Bluetooth (serial port profile) printer. Never call from the main thread. */
final class BtPrinter {
    static final UUID SPP = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB");
    static final String PERMISSION = "android.permission.BLUETOOTH_CONNECT";
    static final int TIMEOUT_MS = 25000;

    private BtPrinter() { }

    static boolean permitted(Context c) {
        return Build.VERSION.SDK_INT < 31 || c.checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED;
    }

    static void send(Context ctx, String mac, byte[] data) throws IOException {
        if (!permitted(ctx)) {
            App.needBt = true;
            throw new IOException("Bluetooth is not allowed for MejaPOS on this device. Open MejaPOS > Printing status > Allow Bluetooth printers");
        }
        mac = mac == null ? "" : mac.trim().toUpperCase(Locale.US);
        if (!BluetoothAdapter.checkBluetoothAddress(mac)) throw new IOException("Printer Bluetooth address is not valid: \"" + mac + "\"");
        BluetoothAdapter adapter = BluetoothAdapter.getDefaultAdapter();
        if (adapter == null) throw new IOException("This device has no Bluetooth");
        final AtomicBoolean timedOut = new AtomicBoolean(false);
        final BluetoothSocket[] sock = new BluetoothSocket[1];
        Thread dog = new Thread(new Runnable() {
            @Override public void run() {
                try { Thread.sleep(TIMEOUT_MS); } catch (InterruptedException e) { return; }
                timedOut.set(true);
                close(sock[0]);
            }
        }, "bt-watchdog");
        dog.setDaemon(true);
        try {
            if (!adapter.isEnabled()) throw new IOException("Bluetooth is switched off on this device");
            BluetoothDevice dev = adapter.getRemoteDevice(mac);
            dog.start();
            try {
                sock[0] = dev.createRfcommSocketToServiceRecord(SPP);
                sock[0].connect();
            } catch (IOException first) {
                close(sock[0]);
                if (timedOut.get()) throw first;
                try {
                    sock[0] = dev.createInsecureRfcommSocketToServiceRecord(SPP);   // many low-cost printers only accept this
                    sock[0].connect();
                } catch (IOException second) {
                    throw new IOException("Cannot connect to Bluetooth printer " + mac
                        + " (switched on, in range, and paired in Android Bluetooth settings?)");
                }
            }
            OutputStream out = sock[0].getOutputStream();
            for (int off = 0; off < data.length; off += 512) out.write(data, off, Math.min(512, data.length - off));
            out.flush();
            Thread.sleep(Math.min(4000, 500 + data.length / 10));    // Bluetooth has no "all sent": closing early cuts the ticket
            if (timedOut.get()) throw new IOException("timeout");
        } catch (SecurityException e) {
            App.needBt = true;
            throw new IOException("Bluetooth is not allowed for MejaPOS on this device. Open MejaPOS > Printing status > Allow Bluetooth printers");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new IOException("Printing was interrupted");
        } catch (IOException e) {
            if (timedOut.get()) throw new IOException("Bluetooth printer " + mac + " did not answer in time");
            throw e;
        } finally {
            dog.interrupt();
            close(sock[0]);
        }
    }

    static void close(BluetoothSocket s) {
        try { if (s != null) s.close(); } catch (Exception e) { }
    }
}
