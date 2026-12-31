package app.serverpanel;

import android.app.Application;

public class App extends Application {
    @Override
    public void onCreate() {
        super.onCreate();
        Push.channels(this);
        Push.firebase(this);
    }
}
