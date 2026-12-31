package app.serverpanel;

import android.app.Activity;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;

/** Installs the update that the core downloaded (downloadAPK in update.go). Android checks that it has the same signature. */
public class Updater extends BroadcastReceiver {
    static void install(Activity a) throws IOException {
        if (!a.getPackageManager().canRequestPackageInstalls()) {
            a.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + a.getPackageName())));
            throw new IOException("Android needs your permission first. Allow Server Panel to install apps, come back and press Update again.");
        }
        File apk = new File(a.getCacheDir(), "update.apk");
        PackageInstaller pi = a.getPackageManager().getPackageInstaller();
        for (PackageInstaller.SessionInfo s : pi.getMySessions()) pi.abandonSession(s.getSessionId());
        PackageInstaller.SessionParams p = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        p.setAppPackageName(a.getPackageName());
        try (PackageInstaller.Session s = pi.openSession(pi.createSession(p))) {
            try (InputStream in = Files.newInputStream(apk.toPath()); OutputStream out = s.openWrite("app", 0, apk.length())) {
                byte[] b = new byte[1 << 16];
                for (int n; (n = in.read(b)) > 0; ) out.write(b, 0, n);
                s.fsync(out);
            }
            s.commit(PendingIntent.getBroadcast(a, 0, new Intent(a, Updater.class), PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0)).getIntentSender());
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onReceive(Context c, Intent i) {
        if (Intent.ACTION_MY_PACKAGE_REPLACED.equals(i.getAction())) {
            new File(c.getCacheDir(), "update.apk").delete();
            String v = "";
            try { v = " " + c.getPackageManager().getPackageInfo(c.getPackageName(), 0).versionName; } catch (Exception e) { /* the name is enough */ }
            c.getSystemService(NotificationManager.class).notify("app", 1, Push.note(c, "app", "Server Panel" + v + " is installed", "Tap to open it.", "#/servers").build());
            return;
        }
        int status = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        MainActivity a = MainActivity.current;
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent ask = i.getParcelableExtra(Intent.EXTRA_INTENT);
            if (a != null && ask != null) a.startActivity(ask);
        } else if (a != null && status != PackageInstaller.STATUS_SUCCESS) {
            a.call("Phone.installed", status == PackageInstaller.STATUS_FAILURE_ABORTED ? "The update was cancelled. Nothing changed."
                    : status == PackageInstaller.STATUS_FAILURE_CONFLICT ? "Android refused the update: it is signed with another key than the installed app."
                    : "Android could not install the update: " + i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE));
        }
    }
}
