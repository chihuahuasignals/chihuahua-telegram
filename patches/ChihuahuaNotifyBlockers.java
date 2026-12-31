package org.telegram.messenger;

import android.app.Activity;
import android.app.NotificationChannel;
import android.app.NotificationChannelGroup;
import android.app.NotificationManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;

import java.util.ArrayList;

/**
 * The switches that keep notifications from showing although Telegram is connected and messages
 * come in: on the phone, in Telegram's own settings and in this app's. Each of them silences the
 * app without a word, so ChihuahuaNotifyPrompt says so when the app is opened and the Notification
 * check page lists them. Only in the apps that notify.
 */
public class ChihuahuaNotifyBlockers {

    /** The phone's own switch for this app. */
    public static final int PHONE = 1;
    /** No account in this app has its notifications on (Settings → Chihuahua). */
    public static final int NO_ACCOUNT = 2;
    /** Telegram's "Show notifications from: All accounts" is off, and another account notifies. */
    public static final int ONE_ACCOUNT = 3;
    /** Private chats are off for an account: by its own setting, or because their category was
     *  switched off on the phone, which Telegram turns into the same setting. */
    public static final int PRIVATE_CHATS = 4;
    /** The phone has the whole group of categories of an account's private chats switched off. */
    public static final int PHONE_CATEGORY = 5;
    /** Battery use is restricted: the phone may stop the app while it sleeps. */
    public static final int BATTERY = 6;

    public static class Blocker {
        public final int kind;
        public final int account;
        public final String text;

        Blocker(int kind, int account, String text) {
            this.kind = kind;
            this.account = account;
            this.text = text;
        }

        /** Only the phone's settings can change it; the app may not. */
        public boolean onPhone() {
            return kind == PHONE || kind == PHONE_CATEGORY || kind == BATTERY;
        }
    }

    /** What stands in the way right now, the most important first; empty when nothing does. */
    public static ArrayList<Blocker> find(Context ctx) {
        final ArrayList<Blocker> found = new ArrayList<>();
        if (!ChihuahuaConfig.NOTIFICATIONS || ctx == null || UserConfig.getActivatedAccountsCount() == 0) {
            return found;
        }
        try {
            final ArrayList<Integer> accounts = ChihuahuaKeepAlive.notifyingAccounts();
            if (!ChihuahuaKeepAlive.notificationsAllowed(ctx)) {
                found.add(new Blocker(PHONE, -1, "This phone has notifications switched off for " + LocaleController.getString(R.string.AppName) + "."));
            }
            if (accounts.isEmpty()) {
                found.add(new Blocker(NO_ACCOUNT, -1, "Notifications are switched off for every account in this app."));
            }
            if (!SharedConfig.showNotificationsForAllAccounts) {
                for (int a : accounts) {
                    if (a != UserConfig.selectedAccount) {
                        found.add(new Blocker(ONE_ACCOUNT, a, "Only the account that is open may notify, so " + ChihuahuaKeepAlive.accountName(a) + " may not."));
                        break;
                    }
                }
            }
            for (int a : accounts) {
                if (groupBlocked(ctx, a)) {
                    found.add(new Blocker(PHONE_CATEGORY, a, "This phone has private chats switched off for " + ChihuahuaKeepAlive.accountName(a) + "."));
                } else if (!privateChatsOn(ctx, a)) {
                    found.add(new Blocker(PRIVATE_CHATS, a, "Private chats are switched off for " + ChihuahuaKeepAlive.accountName(a) + "."));
                }
            }
            if (!ChihuahuaKeepAlive.batteryUnrestricted(ctx)) {
                found.add(new Blocker(BATTERY, -1, "Battery use is restricted, so the phone may stop the app while it sleeps."));
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
        return found;
    }

    private static NotificationManager manager(Context ctx) {
        return (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
    }

    private static boolean privateChatsOn(Context ctx, int account) {
        if (!NotificationsController.getInstance(account).isGlobalNotificationsEnabled(NotificationsController.TYPE_PRIVATE)) {
            return false;
        }
        if (Build.VERSION.SDK_INT >= 26) {
            // Switched off on the phone, and no message has come since: Telegram does not know yet.
            for (NotificationChannel channel : manager(ctx).getNotificationChannels()) {
                final String id = channel.getId();
                if (id != null && id.startsWith(account + "channel_private_") && !id.contains("_ia_")
                        && channel.getImportance() == NotificationManager.IMPORTANCE_NONE) {
                    return false;
                }
            }
        }
        return true;
    }

    private static boolean groupBlocked(Context ctx, int account) {
        if (Build.VERSION.SDK_INT < 28) {
            return false;
        }
        final NotificationChannelGroup group = manager(ctx).getNotificationChannelGroup("private" + account);
        return group != null && group.isBlocked();
    }

    /** Switches on what the app itself can: everything but the phone's own switches. */
    public static void fix(Blocker blocker) {
        try {
            if (blocker.kind == NO_ACCOUNT) {
                for (int a : ChihuahuaConfig.accountsInOrder()) {
                    if (UserConfig.getInstance(a).isClientActivated()) {
                        ChihuahuaConfig.setNotificationsEnabled(a, true);
                        ChihuahuaConfig.applyKeepConnected();
                        NotificationsController.getInstance(a).showNotifications();
                        break;
                    }
                }
            } else if (blocker.kind == ONE_ACCOUNT) {
                MessagesController.getGlobalNotificationsSettings().edit().putBoolean("AllAccounts", true).commit();
                SharedConfig.showNotificationsForAllAccounts = true;
                for (int a : ChihuahuaKeepAlive.notifyingAccounts()) {
                    NotificationsController.getInstance(a).showNotifications();
                }
            } else if (blocker.kind == PRIVATE_CHATS) {
                // Also drops the category, so the next message makes a fresh one that is switched on.
                NotificationsController.getInstance(blocker.account).setGlobalNotificationsEnabled(NotificationsController.TYPE_PRIVATE, 0);
                NotificationsController.getInstance(blocker.account).showNotifications();
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    /** Opens the phone's own screen for this one. */
    public static void openPhoneSettings(Activity activity, Blocker blocker) {
        final String app = activity.getPackageName();
        try {
            if (blocker.kind == BATTERY) {
                activity.startActivity(new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + app)));
                return;
            }
            final Intent intent = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
            intent.putExtra(Settings.EXTRA_APP_PACKAGE, app);
            activity.startActivity(intent);
        } catch (Throwable e) {
            FileLog.e(e);
            try {
                activity.startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + app)));
            } catch (Throwable ignore) {
            }
        }
    }

    /** "Private chats on · Groups on · Channels OFF", for the Notification check page. */
    public static String chatKinds(int account) {
        final NotificationsController c = NotificationsController.getInstance(account);
        return "Private chats " + word(c.isGlobalNotificationsEnabled(NotificationsController.TYPE_PRIVATE))
                + " · Groups " + word(c.isGlobalNotificationsEnabled(NotificationsController.TYPE_GROUP))
                + " · Channels " + word(c.isGlobalNotificationsEnabled(NotificationsController.TYPE_CHANNEL));
    }

    private static String word(boolean on) {
        return on ? "on" : "OFF";
    }

    /** The phone's Do Not Disturb: notifications are still listed then, but make no sound. */
    public static boolean doNotDisturb(Context ctx) {
        try {
            return Build.VERSION.SDK_INT >= 23 && manager(ctx).getCurrentInterruptionFilter() > NotificationManager.INTERRUPTION_FILTER_ALL;
        } catch (Throwable e) {
            return false;
        }
    }
}
