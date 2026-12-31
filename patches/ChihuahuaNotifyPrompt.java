package org.telegram.ui;

import android.app.Activity;
import android.app.Dialog;
import android.content.SharedPreferences;

import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.ApplicationLoader;
import org.telegram.messenger.ChihuahuaConfig;
import org.telegram.messenger.ChihuahuaNotifyBlockers;
import org.telegram.messenger.FileLog;
import org.telegram.messenger.R;
import org.telegram.messenger.SharedConfig;
import org.telegram.ui.ActionBar.AlertDialog;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.Components.BulletinFactory;

import java.util.ArrayList;

/**
 * Opening the app says so when something keeps its notifications from showing, and one button puts
 * it right: what the app may change it changes, and for the rest it opens the phone's own screen
 * and looks again on the way back. "Not now" is respected for a week, unless something new turns up.
 * Only in the apps that notify.
 */
public class ChihuahuaNotifyPrompt {

    private static final String KEY_LATER = "notify_prompt_later";
    private static final String KEY_WHAT = "notify_prompt_what";
    private static final long QUIET_MS = 7 * 24 * 60 * 60 * 1000L;

    private static AlertDialog showing;
    /** He pressed the button: what is still left is offered as soon as he is back. */
    private static boolean fixing;
    private static Activity waiting;

    private static final Runnable look = () -> {
        final Activity activity = waiting;
        waiting = null;
        if (activity != null) {
            look(activity);
        }
    };

    /** From LaunchActivity.onResume. */
    public static void check(Activity activity) {
        if (!ChihuahuaConfig.NOTIFICATIONS || activity == null) {
            return;
        }
        later(activity, fixing ? 700 : 2500);
    }

    private static void later(Activity activity, long delay) {
        waiting = activity;
        AndroidUtilities.cancelRunOnUIThread(look);
        AndroidUtilities.runOnUIThread(look, delay);
    }

    private static void look(Activity activity) {
        if (activity.isFinishing() || ApplicationLoader.mainInterfacePaused || showing != null && showing.isShowing()
                || AndroidUtilities.needShowPasscode() || SharedConfig.isWaitingForPasscodeEnter) {
            return;             // the next time the app is opened
        }
        final ArrayList<ChihuahuaNotifyBlockers.Blocker> found = ChihuahuaNotifyBlockers.find(activity);
        final BaseFragment fragment = LaunchActivity.getLastFragmentIncludeMainTabs();
        if (found.isEmpty()) {
            if (fixing) {
                fixing = false;
                if (fragment != null && fragment.getParentActivity() != null) {
                    BulletinFactory.of(fragment).createSimpleBulletin(R.raw.contact_check, "Notifications are on").show();
                }
            }
            return;
        }
        final Dialog other = fragment == null ? null : fragment.getVisibleDialog();
        if (other != null && other.isShowing()) {
            if (other instanceof NotificationPermissionDialog) {
                notNow(found);  // Telegram is asking for the same thing
            } else {
                later(activity, 5000);
            }
            return;
        }
        if (!fixing && saidNotNow(found)) {
            return;
        }
        final StringBuilder text = new StringBuilder();
        for (ChihuahuaNotifyBlockers.Blocker b : found) {
            if (text.length() > 0) {
                text.append("\n\n");
            }
            text.append(b.text);
        }
        final boolean onlyBattery = found.size() == 1 && found.get(0).kind == ChihuahuaNotifyBlockers.BATTERY;
        try {
            final boolean[] pressed = new boolean[1];
            showing = new AlertDialog.Builder(activity)
                    .setTitle(onlyBattery ? "Notifications may come late" : "Notifications are blocked")
                    .setMessage(text)
                    .setPositiveButton("Fix it", (dialog, which) -> {
                        pressed[0] = true;
                        fix(activity, found);
                    })
                    .setNegativeButton("Not now", null)
                    .setOnDismissListener(dialog -> {
                        showing = null;
                        if (!pressed[0]) {
                            fixing = false;
                            notNow(found);
                        }
                    })
                    .show();
        } catch (Throwable e) {
            FileLog.e(e);
            showing = null;
        }
    }

    private static void fix(Activity activity, ArrayList<ChihuahuaNotifyBlockers.Blocker> found) {
        fixing = true;
        ChihuahuaNotifyBlockers.Blocker phone = null;
        for (ChihuahuaNotifyBlockers.Blocker b : found) {
            if (!b.onPhone()) {
                ChihuahuaNotifyBlockers.fix(b);
            } else if (phone == null) {
                phone = b;
            }
        }
        if (phone != null) {
            ChihuahuaNotifyBlockers.openPhoneSettings(activity, phone);     // check() goes on when he is back
        } else {
            later(activity, 700);
        }
    }

    private static String mark(ChihuahuaNotifyBlockers.Blocker b) {
        return " " + b.kind + ":" + b.account + " ";
    }

    /** Whether he said so within the week, and everything found now was there then. */
    private static boolean saidNotNow(ArrayList<ChihuahuaNotifyBlockers.Blocker> found) {
        final SharedPreferences prefs = ApplicationLoader.applicationContext.getSharedPreferences("chihuahua", Activity.MODE_PRIVATE);
        if (Math.abs(System.currentTimeMillis() - prefs.getLong(KEY_LATER, 0)) >= QUIET_MS) {
            return false;
        }
        final String then = prefs.getString(KEY_WHAT, "");
        for (ChihuahuaNotifyBlockers.Blocker b : found) {
            if (!then.contains(mark(b))) {
                return false;
            }
        }
        return true;
    }

    private static void notNow(ArrayList<ChihuahuaNotifyBlockers.Blocker> found) {
        final StringBuilder what = new StringBuilder();
        for (ChihuahuaNotifyBlockers.Blocker b : found) {
            what.append(mark(b));
        }
        ApplicationLoader.applicationContext.getSharedPreferences("chihuahua", Activity.MODE_PRIVATE).edit()
                .putLong(KEY_LATER, System.currentTimeMillis()).putString(KEY_WHAT, what.toString()).apply();
    }
}
