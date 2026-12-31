package app.serverpanel;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.NotificationManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.util.Log;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import com.google.firebase.messaging.FirebaseMessaging;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Locale;
import org.json.JSONException;
import org.json.JSONObject;

/** Shows the interface that the core serves on this phone. web/phone.js is the other side of App and Phone. */
public class MainActivity extends Activity {
    private static final int PICK = 1, SAVE = 2, ASK = 3;
    private static final String TAILSCALE = "com.tailscale.ipn";
    static MainActivity current;

    private WebView web;
    private String home = "", page = "", saving;
    private boolean loaded;
    private float top, bottom;
    private ValueCallback<Uri[]> picked;
    private Runnable asked;

    @Override
    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        current = this;
        WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        if (Build.VERSION.SDK_INT >= 29) getWindow().setNavigationBarContrastEnforced(false);
        if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) WebView.setWebContentsDebuggingEnabled(true); // for tests/android_e2e.js
        web = new WebView(this);
        web.setBackgroundColor(getColor(R.color.back));
        FrameLayout box = new FrameLayout(this);
        box.addView(web);
        setContentView(box);
        ViewCompat.setOnApplyWindowInsetsListener(box, (v, all) -> {
            Insets bars = all.getInsets(WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout()), keys = all.getInsets(WindowInsetsCompat.Type.ime());
            float d = getResources().getDisplayMetrics().density;
            box.setPadding(bars.left, 0, bars.right, keys.bottom);
            top = bars.top / d;
            bottom = keys.bottom > 0 ? 0 : bars.bottom / d;
            edges();
            return WindowInsetsCompat.CONSUMED;
        });

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setTextZoom(Math.min(s.getTextZoom(), 130));
        s.setUserAgentString(s.getUserAgentString() + " ServerPanelApp");
        web.addJavascriptInterface(new Bridge(), "App");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if (mine(r.getUrl())) return false;
                if ("https".equals(r.getUrl().getScheme())) go(new Intent(Intent.ACTION_VIEW, r.getUrl()));
                return true;
            }

            @Override
            public void onPageStarted(WebView v, String url, android.graphics.Bitmap icon) { edges(); }

            @Override
            public void onPageFinished(WebView v, String url) {
                edges();
                if (loaded || home.isEmpty()) return;
                loaded = true;
                if (!page.isEmpty()) call("Phone.open", page); // a notification tapped while the page was loading
            }

            @Override
            public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {
                box.removeView(web);
                web.destroy();
                web = null;
                recreate();
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> done, FileChooserParams p) {
                if (picked != null) picked.onReceiveValue(null);
                picked = done;
                // Every file, because Android has no types for .jar and it hides those files otherwise. The laptop checks them.
                Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*")
                        .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, p.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                try {
                    startActivityForResult(i, PICK);
                    return true;
                } catch (ActivityNotFoundException e) {
                    picked = null;
                    return false;
                }
            }
        });
        web.setDownloadListener((url, agent, disposition, type, length) -> {
            if (!mine(Uri.parse(url))) return;
            saving = url;
            String mark = "filename*=UTF-8''", name = disposition != null && disposition.contains(mark) ? Uri.decode(disposition.substring(disposition.indexOf(mark) + mark.length())) : "file";
            // "application/octet-stream" keeps the file's own ending
            startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("application/octet-stream").putExtra(Intent.EXTRA_TITLE, name), SAVE);
        });

        page = state != null ? state.getString("page", "") : page(getIntent());
        new Thread(() -> {
            String url = Core.start(getApplicationContext());
            runOnUiThread(() -> {
                if (web == null) return;
                if (url.isEmpty()) {
                    web.loadData("Server Panel could not start. Close it and open it again.", "text/plain", "utf-8");
                    return;
                }
                home = url;
                web.loadUrl(url + page);
                page = "";
            });
        }).start();
    }

    private boolean mine(Uri u) {
        Uri h = Uri.parse(home);
        return "http".equals(u.getScheme()) && h.getAuthority() != null && h.getAuthority().equals(u.getAuthority());
    }

    /** The page a notification leads to, such as #/laptop. */
    private static String page(Intent i) {
        Uri u = i.getData();
        return u != null && "serverpanel".equals(u.getScheme()) && u.getFragment() != null && u.getFragment().startsWith("/") ? "#" + u.getFragment() : "";
    }

    private void edges() {
        js(String.format(Locale.ROOT, "document.documentElement.style.setProperty('--top','%.1fpx');document.documentElement.style.setProperty('--bottom','%.1fpx')", top, bottom));
    }

    private void js(String code) { if (web != null) web.evaluateJavascript(code, null); }

    /** Calls a function of the page with one text. */
    void call(String function, String text) { runOnUiThread(() -> js(function + "&&" + function + "(" + JSONObject.quote(text) + ")")); }

    private void go(Intent i) {
        try {
            startActivity(i);
        } catch (ActivityNotFoundException e) {
            Log.w("ServerPanel", "Nothing opens " + i.getData());
        }
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        if (page(i).isEmpty()) return;
        page = page(i); // after Android had closed the app, this comes before the interface is there
        if (loaded) call("Phone.open", page);
    }

    @Override
    protected void onStart() {
        super.onStart();
        if (loaded) js("Phone.awake()");
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        String u = web == null ? null : web.getUrl();
        out.putString("page", u != null && u.contains("#") ? u.substring(u.indexOf('#')) : "");
    }

    @Override
    protected void onDestroy() {
        if (current == this) current = null;
        if (picked != null) picked.onReceiveValue(null);
        if (web != null) web.destroy();
        web = null;
        super.onDestroy();
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (web == null) return;
        web.evaluateJavascript("Phone.back()", r -> { if (!"true".equals(r)) moveTaskToBack(true); });
    }

    @Override
    protected void onActivityResult(int what, int result, Intent data) {
        super.onActivityResult(what, result, data);
        if (what == PICK && picked != null) {
            Uri[] files = null;
            if (result == RESULT_OK && data != null) {
                ClipData many = data.getClipData();
                if (many == null) files = new Uri[]{data.getData()};
                else {
                    files = new Uri[many.getItemCount()];
                    for (int i = 0; i < files.length; i++) files[i] = many.getItemAt(i).getUri();
                }
            }
            picked.onReceiveValue(files);
            picked = null;
        }
        if (what == SAVE && result == RESULT_OK && data != null && saving != null) save(saving, data.getData());
    }

    private void save(String url, Uri to) {
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        call("Phone.saving", "");
        new Thread(() -> {
            String error = "";
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                c.setRequestProperty("Cookie", CookieManager.getInstance().getCookie(url));
                try (InputStream in = c.getInputStream(); OutputStream out = getContentResolver().openOutputStream(to, "wt")) {
                    byte[] b = new byte[1 << 16];
                    for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
                } finally {
                    c.disconnect();
                }
            } catch (Exception e) {
                Log.w("ServerPanel", "Download", e);
                error = "The download was interrupted";
                try { android.provider.DocumentsContract.deleteDocument(getContentResolver(), to); } catch (Exception x) { /* half a file stays */ }
            }
            call("Phone.saved", error);
            runOnUiThread(() -> getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON));
        }).start();
    }

    @Override
    public void onRequestPermissionsResult(int what, String[] names, int[] results) {
        if (what == ASK && asked != null) asked.run();
        asked = null;
    }

    private void registered(String... pairs) {
        try {
            JSONObject o = new JSONObject();
            for (int i = 0; i < pairs.length; i += 2) o.put(pairs[i], pairs[i + 1]);
            call("Phone.registered", o.toString());
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    private void token() {
        if (!getSystemService(NotificationManager.class).areNotificationsEnabled()) {
            registered("error", "Notifications from Server Panel are turned off on this phone.", "code", "denied");
            return;
        }
        if (!Push.firebase(getApplicationContext())) {
            registered("error", "The Firebase files don't work. Choose new ones.", "code", "");
            return;
        }
        askGoogle(1);
    }

    /** Google's service is often busy or out of reach for a moment, so this asks three times. */
    private void askGoogle(int attempt) {
        FirebaseMessaging.getInstance().getToken().addOnCompleteListener(t -> {
            if (t.isSuccessful()) {
                registered("token", t.getResult(), "name", Build.MODEL, "old", Push.prefs(this).getString("token", ""));
                return;
            }
            Log.w("ServerPanel", "No address from Google", t.getException());
            String why = reason(t.getException());
            boolean away = why.contains("SERVICE_NOT_AVAILABLE") || why.contains("INTERNAL_SERVER_ERROR") || why.contains("InternalServerError");
            if (away && attempt < 3) web.postDelayed(() -> askGoogle(attempt + 1), attempt * 3000L);
            else registered("error", !away ? "Google refused to register this phone: " + why
                    : online() ? "Google's push service does not answer. Try again in a few minutes. (" + why + ")"
                    : "This phone has no internet right now, so Google can't register it. If websites open only with Tailscale off, look for an exit node in the Tailscale app. (" + why + ")", "code", "");
        });
    }

    /** Firebase wraps the real reason in several others. */
    private static String reason(Throwable e) {
        String why = "";
        for (int i = 0; e != null && i < 10; i++, e = e.getCause()) if (e.getMessage() != null) why = e.getMessage();
        return why;
    }

    /** Whether Android itself reached the internet over the current connection, which can be a VPN. */
    private boolean online() {
        ConnectivityManager m = getSystemService(ConnectivityManager.class);
        NetworkCapabilities c = m.getNetworkCapabilities(m.getActiveNetwork());
        return c != null && c.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED);
    }

    /** What the page can ask for. These run outside the main thread. */
    private class Bridge {
        /** White symbols in the status bar, or dark ones. The bottom bar follows the theme. */
        @JavascriptInterface
        public void bars(boolean white) {
            runOnUiThread(() -> WindowCompat.getInsetsController(getWindow(), getWindow().getDecorView()).setAppearanceLightStatusBars(!white));
        }

        @JavascriptInterface
        public void theme(boolean dark) {
            runOnUiThread(() -> WindowCompat.getInsetsController(getWindow(), getWindow().getDecorView()).setAppearanceLightNavigationBars(!dark));
        }

        /** "on", "off", or "none" if the app is not installed. */
        @JavascriptInterface
        @SuppressWarnings("deprecation")
        public String tailscale() {
            ConnectivityManager m = getSystemService(ConnectivityManager.class);
            for (Network n : m.getAllNetworks()) {
                NetworkCapabilities c = m.getNetworkCapabilities(n);
                LinkProperties p = m.getLinkProperties(n);
                if (c == null || p == null || !c.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) continue;
                for (LinkAddress a : p.getLinkAddresses()) {
                    byte[] b = a.getAddress().getAddress();
                    if (b.length == 4 && b[0] == 100 && (b[1] & 0xc0) == 64) return "on";
                }
            }
            return getPackageManager().getLaunchIntentForPackage(TAILSCALE) == null ? "none" : "off";
        }

        @JavascriptInterface
        public void openTailscale() {
            Intent i = getPackageManager().getLaunchIntentForPackage(TAILSCALE);
            runOnUiThread(() -> go(i != null ? i : new Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/apps/details?id=" + TAILSCALE))));
        }

        @JavascriptInterface
        public String paste() {
            ClipData d = getSystemService(ClipboardManager.class).getPrimaryClip();
            CharSequence t = d == null || d.getItemCount() == 0 ? null : d.getItemAt(0).coerceToText(MainActivity.this);
            return t == null ? "" : t.toString();
        }

        /** Keep the screen on during an upload, because Android pauses apps in the background. */
        @JavascriptInterface
        public void busy(boolean on) {
            runOnUiThread(() -> {
                if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            });
        }

        /** Get this phone's address at Google for the project. The answer goes to Phone.registered. */
        @JavascriptInterface
        public void push(String app, String key, boolean ask) {
            Push.prefs(MainActivity.this).edit().putString("app", app).putString("key", key).apply();
            runOnUiThread(() -> {
                if (ask && Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                    asked = MainActivity.this::token;
                    requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, ASK);
                } else token();
            });
        }

        /** The laptop knows this address now. */
        @JavascriptInterface
        public void pushDone(String token) { Push.prefs(MainActivity.this).edit().putString("token", token).apply(); }

        @JavascriptInterface
        public void notificationSettings() {
            runOnUiThread(() -> go(new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, getPackageName())));
        }

        @JavascriptInterface
        public void install() {
            try {
                Updater.install(MainActivity.this);
            } catch (Exception e) {
                Log.w("ServerPanel", "Update", e);
                call("Phone.installed", e.getMessage());
            }
        }
    }
}
