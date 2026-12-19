package my.mejapos.till;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.ConnectException;
import java.net.InetSocketAddress;
import java.net.NoRouteToHostException;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * Sends raw ESC/POS bytes to a network printer (raw TCP, usually port 9100).
 * Plain Java on purpose (no Android imports) so it can be tested on a normal JVM.
 * Never call from the main thread.
 */
public final class EscPosLan {
    /** How long the connection is kept open after the last byte so the printer takes everything. */
    static final int LINGER_MS = 300;
    /** A printer that stops reading (paper out, cover open) must not block the queue for ever. */
    static final int WRITE_TIMEOUT_MS = 20000;

    private EscPosLan() { }

    public static void send(String host, int port, byte[] data, int timeoutMs) throws IOException {
        send(host, port, data, timeoutMs, WRITE_TIMEOUT_MS);
    }

    public static void send(String host, int port, byte[] data, int connectTimeoutMs, final int writeTimeoutMs) throws IOException {
        if (host == null || host.trim().isEmpty()) throw new IOException("Printer has no IP address set");
        if (port <= 0 || port > 65535) throw new IOException("Printer port is not valid: " + port);
        if (data == null || data.length == 0) throw new IOException("Nothing to print (empty data)");
        host = host.trim();
        final Socket s = new Socket();
        final AtomicBoolean timedOut = new AtomicBoolean(false);
        Thread dog = null;
        try {
            try {
                s.connect(new InetSocketAddress(host, port), connectTimeoutMs);
            } catch (IOException e) {
                throw new IOException(describe(e, host, port), e);
            }
            s.setTcpNoDelay(true);
            dog = new Thread(new Runnable() {
                @Override public void run() {
                    try { Thread.sleep(writeTimeoutMs); } catch (InterruptedException e) { return; }
                    timedOut.set(true);
                    try { s.close(); } catch (IOException e) { }
                }
            }, "print-watchdog");
            dog.setDaemon(true);
            dog.start();
            try {
                OutputStream out = s.getOutputStream();
                out.write(data);
                out.flush();
                // Say "that was all", then give the printer a moment to take it before closing.
                s.shutdownOutput();
                s.setSoTimeout(LINGER_MS);
                InputStream in = s.getInputStream();
                byte[] junk = new byte[256];
                long end = System.currentTimeMillis() + LINGER_MS;
                try {
                    while (System.currentTimeMillis() < end && in.read(junk) >= 0) { }
                } catch (SocketTimeoutException e) {
                    // normal: the printer keeps its side open
                }
                long left = end - System.currentTimeMillis();
                if (left > 0) Thread.sleep(left);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IOException("Printing was interrupted");
            } catch (IOException e) {
                if (timedOut.get()) throw new IOException("Printer at " + host + ":" + port
                    + " stopped taking data (paper out or cover open?)");
                throw new IOException("Connection to printer at " + host + ":" + port + " broke while sending: " + e.getMessage(), e);
            }
            if (timedOut.get()) throw new IOException("Printer at " + host + ":" + port + " stopped taking data (paper out or cover open?)");
        } finally {
            if (dog != null) dog.interrupt();
            try { s.close(); } catch (IOException e) { }
        }
    }

    static String describe(IOException e, String host, int port) {
        String at = host + ":" + port;
        if (e instanceof SocketTimeoutException) return "Printer at " + at + " did not answer (switched off, or on a different network?)";
        if (e instanceof ConnectException) return "Printer at " + at + " refused the connection (wrong IP or port?)";
        if (e instanceof NoRouteToHostException) return "No route to printer at " + at + " (is this device on the shop Wi-Fi?)";
        if (e instanceof UnknownHostException) return "Printer address not found: " + host;
        return "Cannot connect to printer at " + at + ": " + e.getMessage();
    }
}
