package uz.azima.app;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.os.Build;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.Locale;

/** Yangi versiyani fonda yuklab oladi, tayyor bo'lgach bitta tugma bilan o'rnatadi. Begona imzoli faylni Android o'zi rad etadi. */
class Updater {
    private static final String DONE = "uz.azima.app.INSTALLED";
    private static final long EVERY = 6 * 3600_000L, LATER = 24 * 3600_000L;
    private final Activity app;
    private final String site;
    private final SharedPreferences memory;
    private boolean busy, closed;
    private AlertDialog dialog;

    private final BroadcastReceiver result = new BroadcastReceiver() {
        @Override
        @SuppressWarnings("deprecation")
        public void onReceive(Context c, Intent i) {
            int status = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
            if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {  // tizim "Yangilansinmi?" deb so'raydi
                Intent ask = i.getParcelableExtra(Intent.EXTRA_INTENT);
                try {
                    if (ask != null) app.startActivity(ask);
                } catch (ActivityNotFoundException | SecurityException e) {
                    say("Yangilab bo'lmadi");
                }
            } else if (status != PackageInstaller.STATUS_SUCCESS && status != PackageInstaller.STATUS_FAILURE_ABORTED) {
                say("Yangilab bo'lmadi. Ilovani azima.uz dan qayta yuklab oling");
            }
        }
    };

    @SuppressLint("UnspecifiedRegisterReceiverFlag")
    Updater(Activity app, String site) {
        this.app = app;
        this.site = site;
        memory = app.getSharedPreferences("yangilash", Context.MODE_PRIVATE);
        IntentFilter f = new IntentFilter(DONE);
        if (Build.VERSION.SDK_INT >= 33) app.registerReceiver(result, f, Context.RECEIVER_NOT_EXPORTED);
        else app.registerReceiver(result, f);
    }

    void close() {
        closed = true;
        if (dialog != null) dialog.dismiss();
        app.unregisterReceiver(result);
    }

    private void say(String t) {
        Toast.makeText(app, t, Toast.LENGTH_LONG).show();
    }

    /** Vaqt sakrab ketgan bo'lsa ham (telefon soati) tekshirish to'xtab qolmaydi. */
    private boolean recent(String key, long span) {
        long ago = System.currentTimeMillis() - memory.getLong(key, 0);
        return ago >= 0 && ago < span;
    }

    void check() {
        if (busy || closed || (dialog != null && dialog.isShowing()) || recent("tekshirildi", EVERY) || recent("keyinroq", LATER)) return;
        busy = true;
        new Thread(() -> {
            try {
                JSONObject v = new JSONObject(new String(read(site + "/ilova/android/versiya", 64 * 1024), "UTF-8"));
                File apk = new File(app.getCacheDir(), "yangi.apk");
                if (v.getInt("code") <= mine()) {
                    apk.delete();
                    memory.edit().putLong("tekshirildi", System.currentTimeMillis()).apply();
                } else {
                    String sha = v.getString("sha256");
                    if (!apk.exists() || !sha.equals(hash(apk))) download(apk, sha);
                    app.runOnUiThread(() -> offer(apk, v.optString("version"), v.optString("notes")));
                }
            } catch (Exception e) {
                android.util.Log.w("Azima", "Yangilanish tekshirilmadi: " + e);  // internet yo'q: keyingi ochilishda
            } finally {
                app.runOnUiThread(() -> busy = false);
            }
        }).start();
    }

    @SuppressWarnings("deprecation")
    private long mine() throws Exception {
        PackageInfo p = app.getPackageManager().getPackageInfo(app.getPackageName(), 0);
        return p.versionCode;
    }

    private static InputStream open(String url) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(30000);
        if (c.getResponseCode() != 200) throw new IOException("HTTP " + c.getResponseCode());
        return c.getInputStream();
    }

    private static byte[] read(String url, int max) throws IOException {
        try (InputStream in = open(url)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] b = new byte[8192];
            for (int n; (n = in.read(b)) > 0 && out.size() < max; ) out.write(b, 0, n);
            return out.toByteArray();
        }
    }

    private void download(File to, String sha) throws Exception {
        try (InputStream in = open(site + "/ilova/android"); OutputStream out = new FileOutputStream(to)) {
            copy(in, out);
        }
        if (!sha.equals(hash(to))) {
            to.delete();
            throw new IOException("Fayl to'liq yuklanmadi");
        }
    }

    private static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] b = new byte[65536];
        for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
    }

    private static String hash(File f) throws Exception {
        MessageDigest d = MessageDigest.getInstance("SHA-256");
        try (InputStream in = new FileInputStream(f)) {
            byte[] b = new byte[65536];
            for (int n; (n = in.read(b)) > 0; ) d.update(b, 0, n);
        }
        StringBuilder s = new StringBuilder();
        for (byte x : d.digest()) s.append(String.format(Locale.ROOT, "%02x", x));
        return s.toString();
    }

    private void offer(File apk, String version, String notes) {
        if (closed || app.isFinishing() || (dialog != null && dialog.isShowing())) return;
        dialog = new AlertDialog.Builder(app)
                .setTitle("Yangi versiya tayyor: " + version)
                .setMessage((notes.isEmpty() ? "" : notes + "\n\n") + "Yangilash bir necha soniya oladi. Tugagach Azima'ni qayta oching.")
                .setPositiveButton("Yangilash", (d, w) -> install(apk))
                .setNegativeButton("Keyinroq", (d, w) -> later())
                .setOnCancelListener(d -> later())
                .show();
    }

    private void later() {
        memory.edit().putLong("keyinroq", System.currentTimeMillis()).apply();
    }

    private void install(File apk) {
        busy = true;
        new Thread(() -> {
            PackageInstaller pi = app.getPackageManager().getPackageInstaller();
            int id = -1;
            try {
                PackageInstaller.SessionParams p = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
                p.setAppPackageName(app.getPackageName());
                p.setSize(apk.length());
                if (Build.VERSION.SDK_INT >= 31) p.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED);
                id = pi.createSession(p);
                try (PackageInstaller.Session s = pi.openSession(id)) {
                    try (InputStream in = new FileInputStream(apk); OutputStream out = s.openWrite("azima", 0, apk.length())) {
                        copy(in, out);
                        s.fsync(out);
                    }
                    Intent i = new Intent(DONE).setPackage(app.getPackageName());
                    int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
                    s.commit(PendingIntent.getBroadcast(app, id, i, flags).getIntentSender());
                }
            } catch (Exception e) {
                android.util.Log.w("Azima", "O'rnatilmadi: " + e);
                if (id != -1) {
                    try {
                        pi.abandonSession(id);
                    } catch (RuntimeException ignored) {
                    }
                }
                app.runOnUiThread(() -> say("Yangilab bo'lmadi. Keyinroq qayta urinib ko'ring"));
            } finally {
                app.runOnUiThread(() -> busy = false);
            }
        }).start();
    }
}
