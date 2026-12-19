package my.mejapos.till;

import android.app.Activity;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

/** First start (or after unpairing): connect this device to the restaurant's MejaPOS with a pairing code. */
public class SetupActivity extends Activity {
    EditText server, code;
    Button connect;
    TextView error;
    volatile boolean alive = true;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        if (App.paired(this)) { goTill(); return; }
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        LinearLayout col = Ui.column(this);
        scroll.addView(col);
        col.addView(Ui.text(this, "MejaPOS", 30, Ui.TEXT, true));
        col.addView(Ui.text(this, "Connect this device to your restaurant. Get the 6-digit pairing code from your MejaPOS back office.", 16, Ui.DIM, false));
        col.addView(Ui.text(this, "Server address", 15, Ui.TEXT, true));
        server = Ui.field(this, App.DEFAULT_SERVER, InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        String known = App.server(this);
        server.setText(known.isEmpty() ? App.DEFAULT_SERVER : known);
        col.addView(server);
        col.addView(Ui.text(this, "Leave it as " + App.DEFAULT_SERVER + " - this is not the shop name. The pairing code tells it which shop.", 13, Ui.DIM, false));
        col.addView(Ui.text(this, "Pairing code", 15, Ui.TEXT, true));
        code = Ui.field(this, "6 digits", InputType.TYPE_CLASS_NUMBER);
        code.setFilters(new InputFilter[]{new InputFilter.LengthFilter(6)});
        col.addView(code);
        connect = Ui.button(this, "Connect", Ui.TEAL);
        col.addView(connect);
        error = Ui.text(this, "", 16, Ui.RED, false);
        col.addView(error);
        setContentView(scroll);
        Ui.fit(this, scroll);
        connect.setOnClickListener(v -> tryPair());
    }

    void tryPair() {
        final String url = App.cleanServer(server.getText().toString());
        final String pin = code.getText().toString().trim();
        if (url.isEmpty()) { error.setText("Type the server address: " + App.DEFAULT_SERVER); return; }
        if (!pin.matches("[0-9]{6}")) { error.setText("The pairing code is 6 digits."); return; }
        error.setText("");
        connect.setEnabled(false);
        connect.setText("Connecting…");
        new Thread(new Runnable() {
            @Override public void run() {
                String problem = null, token = "", outlet = "";
                int deviceId = 0;
                try {
                    String body = new JSONObject().put("code", pin).put("device_name", Build.MODEL == null ? "Android" : Build.MODEL).toString();
                    Http.Response r = Http.postJson(url + "/api/bridge/pair", null, body);
                    if (r.code == 200) {
                        JSONObject o = new JSONObject(r.body);
                        token = o.optString("device_token", "");
                        deviceId = o.optInt("device_id", 0);
                        outlet = o.optString("outlet_name", "");
                        if (token.isEmpty()) problem = "This address did not answer like a MejaPOS server. Check the server address.";
                    } else {
                        problem = detail(r.body);
                        if (problem.isEmpty()) problem = "The server refused (HTTP " + r.code + "). Check the server address and the code.";
                    }
                } catch (org.json.JSONException e) {
                    problem = "This address did not answer like a MejaPOS server. Check the server address.";
                } catch (Exception e) {
                    problem = "Could not reach the server. Check the address and the internet connection.\n(" + e.getMessage() + ")";
                }
                final String fProblem = problem, fToken = token, fOutlet = outlet;
                final int fId = deviceId;
                runOnUiThread(new Runnable() {
                    @Override public void run() {
                        if (!alive) return;
                        if (fProblem != null) {
                            error.setText(fProblem);
                            connect.setEnabled(true);
                            connect.setText("Connect");
                            return;
                        }
                        App.pair(SetupActivity.this, url, fToken, fId, fOutlet);
                        goTill();
                    }
                });
            }
        }, "pair").start();
    }

    /** FastAPI errors: {"detail":"text"} or {"detail":[{"msg":"text"}, ...]}. */
    static String detail(String body) {
        try {
            Object d = new JSONObject(body).opt("detail");
            if (d instanceof String) return (String) d;
            if (d instanceof JSONArray && ((JSONArray) d).length() > 0) {
                JSONObject first = ((JSONArray) d).optJSONObject(0);
                if (first != null) return first.optString("msg", "");
            }
        } catch (Exception e) { }
        return "";
    }

    void goTill() {
        startActivity(new Intent(this, TillActivity.class));
        finish();
    }

    @Override
    protected void onDestroy() { alive = false; super.onDestroy(); }
}
