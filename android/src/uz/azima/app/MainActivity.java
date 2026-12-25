package uz.azima.app;

import android.annotation.SuppressLint;
import android.Manifest;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.GeolocationPermissions;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

/** https://azima.uz saytini ilova ko'rinishida ochadi. */
public class MainActivity extends Activity {
    private static final String HOST = "azima.uz";
    private static final String START = "https://" + HOST + "/kirish";  // kirgan odamni sayt o'z bo'limiga o'tkazadi
    private static final int PICK_FILE = 1, ASK_PLACE = 2;
    private static final String SHARE = "azima-share:";
    private static final String SHARE_JS = "if(!navigator.share)navigator.share=function(d){location.href='" + SHARE
            + "'+encodeURIComponent([d.title,d.text,d.url].filter(Boolean).join('\\n'));return Promise.resolve()}";

    private FrameLayout root;
    private WebView web;
    private ProgressBar bar;
    private LinearLayout offline;
    private String failedUrl;
    private ValueCallback<Uri[]> fileCallback;
    private Updater updater;
    private GeolocationPermissions.Callback placeCallback;
    private String placeOrigin;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        root = new FrameLayout(this);
        root.setBackgroundColor(getColor0());
        root.setOnApplyWindowInsetsListener((v, in) -> {  // yangi Android'da sahifa holat satri ostiga kirib ketmasin
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets i = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
                return WindowInsets.CONSUMED;
            }
            v.setPadding(in.getSystemWindowInsetLeft(), in.getSystemWindowInsetTop(), in.getSystemWindowInsetRight(), in.getSystemWindowInsetBottom());
            return in.consumeSystemWindowInsets();
        });
        setContentView(root);
        buildWeb();
        buildOverlay();
        updater = new Updater(this, "https://" + HOST);
        if (state == null || web.restoreState(state) == null) web.loadUrl(START);
    }

    private int getColor0() {
        return getColor(R.color.bg);
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void buildWeb() {
        web = new WebView(this);
        web.setBackgroundColor(getColor0());
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setTextZoom(100);
        s.setUserAgentString(s.getUserAgentString() + " AzimaApp/" + version());
        web.setWebViewClient(new Client());
        web.setWebChromeClient(new Chrome());
        root.addView(web, 0, new FrameLayout.LayoutParams(-1, -1));
    }

    private String version() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "1";
        }
    }

    private void buildOverlay() {
        float d = getResources().getDisplayMetrics().density;
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        root.addView(bar, new FrameLayout.LayoutParams(-1, (int) (4 * d), Gravity.TOP));

        offline = new LinearLayout(this);
        offline.setOrientation(LinearLayout.VERTICAL);
        offline.setGravity(Gravity.CENTER);
        offline.setBackgroundColor(getColor0());
        offline.setClickable(true);
        int p = (int) (32 * d);
        offline.setPadding(p, p, p, p);
        TextView title = new TextView(this);
        title.setText("Internet yo'q");
        title.setTextSize(24);
        title.setTextColor(Color.parseColor("#4F0C24"));
        title.setGravity(Gravity.CENTER);
        TextView text = new TextView(this);
        text.setText("Sahifa ochilmadi. Internetni tekshirib, qayta urinib ko'ring.");
        text.setTextSize(16);
        text.setTextColor(Color.parseColor("#7D646B"));
        text.setGravity(Gravity.CENTER);
        text.setPadding(0, p / 4, 0, p / 2);
        Button again = new Button(this);
        again.setText("Qayta urinish");
        again.setAllCaps(false);
        again.setTextColor(Color.WHITE);
        again.setBackgroundTintList(android.content.res.ColorStateList.valueOf(Color.parseColor("#7A1638")));
        again.setOnClickListener(v -> {
            String u = failedUrl == null ? START : failedUrl;
            failedUrl = null;
            web.loadUrl(u);
        });
        offline.addView(title);
        offline.addView(text);
        offline.addView(again, new LinearLayout.LayoutParams(-2, -2));
        offline.setVisibility(View.GONE);
        root.addView(offline, new FrameLayout.LayoutParams(-1, -1));
        bar.bringToFront();
    }

    private static boolean ours(String url) {
        if (url == null) return false;
        Uri u = Uri.parse(url);
        return "https".equals(u.getScheme()) && (HOST.equals(u.getHost()) || ("www." + HOST).equals(u.getHost()));
    }

    private static boolean pays(Uri u) {
        String h = u.getHost();
        return h != null && "https".equals(u.getScheme()) && (h.equals("my.click.uz") || h.equals("checkout.paycom.uz"));
    }

    /** Boshqa sayt yoki ilova (Telegram, telefon, xarita) tashqarida ochiladi. */
    private void openOutside(Uri u) {
        try {
            Intent i;
            if ("intent".equals(u.getScheme())) {  // sahifa ilovaning ichki oynalarini ocholmasin
                i = Intent.parseUri(u.toString(), Intent.URI_INTENT_SCHEME);
                i.setComponent(null);
                i.setSelector(null);
            } else {
                i = new Intent("tel".equals(u.getScheme()) ? Intent.ACTION_DIAL : Intent.ACTION_VIEW, u);
            }
            i.addCategory(Intent.CATEGORY_BROWSABLE);
            if ("tel".equals(u.getScheme())) i.removeCategory(Intent.CATEGORY_BROWSABLE);
            startActivity(i);
        } catch (ActivityNotFoundException | java.net.URISyntaxException | SecurityException e) {
            Toast.makeText(this, "Buni ochadigan ilova topilmadi", Toast.LENGTH_SHORT).show();
        }
    }

    private class Client extends WebViewClient {
        @Override
        public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
            Uri u = r.getUrl();
            String url = u.toString(), scheme = u.getScheme();
            if (!r.isForMainFrame()) return false;
            if (url.startsWith(SHARE)) {
                if (ours(v.getUrl())) {
                    Intent i = new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, Uri.decode(url.substring(SHARE.length())));
                    startActivity(Intent.createChooser(i, null));
                }
                return true;
            }
            // To'lov sahifasidan bank tasdig'iga o'tish ilova ichida qoladi, aks holda to'lov uzilib qoladi
            boolean paying = v.getUrl() != null && !ours(v.getUrl());
            if (ours(url) || pays(u) || (paying && "https".equals(scheme))) return false;
            openOutside(u);
            return true;
        }

        @Override
        public void onPageStarted(WebView v, String url, Bitmap icon) {
            bar.setVisibility(View.VISIBLE);
        }

        @Override
        public void onPageCommitVisible(WebView v, String url) {
            if (failedUrl == null) offline.setVisibility(View.GONE);
        }

        @Override
        public void onPageFinished(WebView v, String url) {
            bar.setVisibility(View.GONE);
            offline.setVisibility(failedUrl == null ? View.GONE : View.VISIBLE);
            if (ours(url)) v.evaluateJavascript(SHARE_JS, null);
            CookieManager.getInstance().flush();  // ilova yopilsa ham kirish saqlansin
        }

        @Override
        public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
            if (r.isForMainFrame()) {
                failedUrl = "GET".equals(r.getMethod()) ? r.getUrl().toString() : START;
                offline.setVisibility(View.VISIBLE);
            }
        }

        @Override
        public boolean onRenderProcessGone(WebView v, RenderProcessGoneDetail d) {  // xotira yetmasa ilova yopilib qolmasin
            root.removeView(v);
            v.destroy();
            buildWeb();
            web.loadUrl(START);
            return true;
        }
    }

    private class Chrome extends WebChromeClient {
        @Override
        public void onProgressChanged(WebView v, int p) {
            bar.setProgress(p);
        }

        /** «Turgan joyim» tugmasi: joylashuv faqat Azima sahifasiga beriladi. */
        @Override
        public void onGeolocationPermissionsShowPrompt(String origin, GeolocationPermissions.Callback cb) {
            if (!ours(origin)) {
                cb.invoke(origin, false, false);
            } else if (placeAllowed()) {
                cb.invoke(origin, true, false);
            } else {
                if (placeCallback != null) placeCallback.invoke(placeOrigin, false, false);
                placeCallback = cb;
                placeOrigin = origin;
                requestPermissions(new String[]{Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION}, ASK_PLACE);
            }
        }

        @Override
        public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams params) {
            if (fileCallback != null) fileCallback.onReceiveValue(null);
            fileCallback = cb;
            Intent i = new Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE).setType("image/*")
                    .putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
            try {
                startActivityForResult(i, PICK_FILE);
            } catch (ActivityNotFoundException e) {
                fileCallback = null;
                return false;
            }
            return true;
        }
    }

    @Override
    protected void onActivityResult(int code, int result, Intent data) {
        if (code != PICK_FILE || fileCallback == null) return;
        Uri[] out = null;
        if (result == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                out = new Uri[data.getClipData().getItemCount()];
                for (int i = 0; i < out.length; i++) out[i] = data.getClipData().getItemAt(i).getUri();
            } else if (data.getData() != null) {
                out = new Uri[]{data.getData()};
            }
        }
        fileCallback.onReceiveValue(out);
        fileCallback = null;
    }

    private boolean placeAllowed() {
        return checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) == PackageManager.PERMISSION_GRANTED
                || checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED;
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] names, int[] results) {
        if (code != ASK_PLACE || placeCallback == null) return;
        placeCallback.invoke(placeOrigin, placeAllowed(), false);
        placeCallback = null;
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) {
            failedUrl = null;
            web.goBack();
        } else {
            moveTaskToBack(true);
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    protected void onPause() {
        super.onPause();
        web.onPause();
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        updater.check();
    }

    @Override
    protected void onDestroy() {
        updater.close();
        super.onDestroy();
    }
}
