package app.localpassword;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.graphics.PixelFormat;
import android.view.View;
import android.view.WindowManager;

/**
 * Draws over the whole screen and lets taps through, as an app allowed to display over other apps can.
 * It runs in the instrumentation APK's own process, which has no Kotlin library, so it is written in Java.
 */
public class OverlayFixtureReceiver extends BroadcastReceiver {
    static final String TITLE = "OverlayFixture";
    private static View shown;

    @Override
    public void onReceive(Context context, Intent intent) {
        Context app = context.getApplicationContext();
        WindowManager windows = app.getSystemService(WindowManager.class);
        if (shown != null) windows.removeView(shown);
        shown = null;
        if (!intent.getBooleanExtra("on", false)) return;
        View view = new View(app);
        view.setBackgroundColor(0x40FF0000);
        WindowManager.LayoutParams layout = new WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE | WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
                PixelFormat.TRANSLUCENT);
        layout.setTitle(TITLE);
        windows.addView(view, layout);
        shown = view;
    }
}
