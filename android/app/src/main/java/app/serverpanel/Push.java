package app.serverpanel;

import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.util.Log;
import androidx.core.app.NotificationCompat;
import com.google.firebase.FirebaseApp;
import com.google.firebase.FirebaseOptions;
import org.json.JSONException;
import org.json.JSONObject;

/** Notifications from the laptop. They come through the person's own Firebase project, encrypted. */
class Push {
    static SharedPreferences prefs(Context c) { return c.getSharedPreferences("push", Context.MODE_PRIVATE); }

    static void channels(Context c) {
        NotificationManager m = c.getSystemService(NotificationManager.class);
        NotificationChannel servers = new NotificationChannel("servers", "Servers", NotificationManager.IMPORTANCE_DEFAULT),
                laptop = new NotificationChannel("laptop", "Laptop battery", NotificationManager.IMPORTANCE_HIGH),
                app = new NotificationChannel("app", "App", NotificationManager.IMPORTANCE_LOW);
        servers.setDescription("A server paused, went to sleep or woke up");
        laptop.setDescription("The battery is low or the charger is unplugged or plugged in");
        app.setDescription("The app was updated or needs you");
        m.createNotificationChannel(servers);
        m.createNotificationChannel(laptop);
        m.createNotificationChannel(app);
    }

    /** Starts Firebase with the saved project. Without one, nothing happens and nothing talks to Google. */
    static boolean firebase(Context c) {
        try {
            String saved = prefs(c).getString("app", null);
            if (saved == null) return false;
            JSONObject o = new JSONObject(saved);
            FirebaseOptions want = new FirebaseOptions.Builder().setApplicationId(o.getString("appId")).setApiKey(o.getString("apiKey"))
                    .setProjectId(o.getString("projectId")).setGcmSenderId(o.getString("senderId")).build();
            for (FirebaseApp a : FirebaseApp.getApps(c)) {
                if (a.getOptions().equals(want)) return true;
                a.delete();
            }
            FirebaseApp.initializeApp(c, want);
            return true;
        } catch (JSONException | RuntimeException e) {
            Log.e("ServerPanel", "Firebase did not start", e);
            return false;
        }
    }

    /** One message from the laptop. Its fields are listed at push_send in remote/agent.py. */
    static void show(Context c, String sealed) {
        String key = prefs(c).getString("key", null);
        if (key == null || sealed == null) return;
        try {
            JSONObject m = new JSONObject(Seal.open(key, sealed));
            String kind = m.getString("kind"), server = m.optString("server"), page = "#/s/" + Uri.encode(server);
            boolean plugged = kind.equals("plugged"), laptop = plugged || kind.equals("battery") || kind.equals("charger");
            NotificationCompat.Builder n = note(c, laptop ? "laptop" : "servers", m.getString("title"), m.optString("text"), laptop ? "#/laptop" : server.isEmpty() ? "#/notifications" : page)
                    .setWhen((long) (m.getDouble("at") * 1000)).setShowWhen(true).setCategory(laptop && !plugged ? NotificationCompat.CATEGORY_ALARM : NotificationCompat.CATEGORY_STATUS);
            if (laptop) {
                n.setPriority(NotificationCompat.PRIORITY_HIGH);
                if (!server.isEmpty() && !plugged) n.addAction(0, "Stop server", open(c, page + "/stop"));
                n.addAction(0, "Open", open(c, "#/laptop"));
            }
            NotificationManager shown = c.getSystemService(NotificationManager.class);
            if (plugged) { // these are over
                shown.cancel("battery ", 1);
                shown.cancel("charger ", 1);
            }
            shown.notify(kind + " " + (laptop ? "" : server), 1, n.build());
        } catch (Exception e) {
            Log.w("ServerPanel", "A message was not readable", e);
        }
    }

    static NotificationCompat.Builder note(Context c, String channel, String title, String text, String page) {
        return new NotificationCompat.Builder(c, channel).setSmallIcon(R.drawable.ic_notify).setColor(c.getColor(R.color.accent)).setContentTitle(title).setContentText(text)
                .setStyle(new NotificationCompat.BigTextStyle().bigText(text)).setContentIntent(open(c, page)).setAutoCancel(true)
                .setGroup(channel); // else Android folds them all into one, which hides the battery's buttons
    }

    /** Opens the app on one of its pages. The page is part of the address, so that every notification keeps its own. */
    private static PendingIntent open(Context c, String page) {
        Intent i = new Intent(c, MainActivity.class).setData(Uri.fromParts("serverpanel", "page", page.substring(1))).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        return PendingIntent.getActivity(c, 0, i, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
    }
}
