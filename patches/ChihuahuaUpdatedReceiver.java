package org.telegram.messenger;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** An update of this app was installed: plan a clean-up of what the version before it left behind. */
public class ChihuahuaUpdatedReceiver extends BroadcastReceiver {

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent != null && Intent.ACTION_MY_PACKAGE_REPLACED.equals(intent.getAction())) {
            ChihuahuaCleaner.afterUpdate();
        }
    }
}
