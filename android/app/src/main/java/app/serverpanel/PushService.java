package app.serverpanel;

import android.app.NotificationManager;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

public class PushService extends FirebaseMessagingService {
    @Override
    public void onMessageReceived(RemoteMessage m) { Push.show(this, m.getData().get("m")); }

    /** Google gave this phone a new address. The laptop learns it when the app signs in the next time. */
    @Override
    public void onNewToken(String token) {
        String known = Push.prefs(this).getString("token", null);
        if (known != null && !known.equals(token))
            getSystemService(NotificationManager.class).notify("app", 1, Push.note(this, "app", "Open Server Panel once",
                    "Google gave this phone a new address. Notifications stop until the laptop knows it.", "#/notifications").build());
    }
}
