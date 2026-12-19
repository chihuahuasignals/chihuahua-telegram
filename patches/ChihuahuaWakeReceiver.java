package org.telegram.messenger;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/**
 * The 3-minute wake-up (ChihuahuaKeepAlive.scheduleWake). Declared in the manifest only in builds
 * with NOTIFICATIONS on; it may start a cold process, so the app is initialised first.
 */
public class ChihuahuaWakeReceiver extends BroadcastReceiver {

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!ChihuahuaConfig.NOTIFICATIONS || intent == null || !ChihuahuaKeepAlive.ACTION_WAKE.equals(intent.getAction())) {
            return;
        }
        try {
            ApplicationLoader.postInitApplication();
            ChihuahuaKeepAlive.onWake(context.getApplicationContext());
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }
}
