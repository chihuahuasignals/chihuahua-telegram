package org.telegram.messenger;

import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import org.telegram.tgnet.ConnectionsManager;
import org.telegram.tgnet.TLRPC;
import org.telegram.ui.Components.ForegroundDetector;

import java.util.ArrayList;

/**
 * What an app without notifications does once it leaves the screen: finish what is under way, then
 * nothing.
 *
 * These apps used to stay connected for every account around the clock, although they never notify.
 * With dozens of accounts per app, all in the same few dozen busy groups, that meant every post of
 * every group arriving once per account, day and night, and being written to that account's
 * database: most of the space the apps took, and most of the work that made a phone with many of
 * them slow (every one of them also started itself, with all its accounts, when the phone did).
 *
 * Now the accounts are connected while the app is open, so the unread counts in the account list
 * stay live, and let go a few seconds after it leaves the screen. Two things may finish first, with
 * the keep-alive service holding the app awake meanwhile: the groups a new login still has to join,
 * and whatever is being sent or downloaded. "Keep every account connected" in Settings → Chihuahua
 * (off unless switched on) brings the old behaviour back.
 *
 * The apps that notify never call this, except to ask whether anything is being transferred.
 */
public class ChihuahuaBackground {

    /** Before Android freezes an app that left the screen (10 seconds), but not at every glance away. */
    private static final long QUIET_AFTER_MS = 7000;
    private static final long CHECK_EVERY_MS = 5000;
    /** A transfer that takes longer than this in the background is not waited for. */
    private static final long TRANSFER_MAX_MS = 15 * 60 * 1000L;
    /** Accounts connect one after the other rather than all in the same instant. */
    private static final long LIVE_STEP_MS = 400;

    private static final Handler handler = new Handler(Looper.getMainLooper());
    private static final Runnable check = ChihuahuaBackground::evaluate;

    /** Which accounts have their background connection switched on right now. */
    private static final boolean[] live = new boolean[UserConfig.MAX_ACCOUNT_COUNT];
    private static int liveRound;
    /** Every account has been let go since the app was last on screen. */
    private static boolean quiet;
    private static long leftAt;
    /** The app left the screen with something still to finish. */
    private static boolean finishing;
    private static boolean serviceRequested;

    private static boolean mine() {
        return !ChihuahuaConfig.NOTIFICATIONS && ApplicationLoader.applicationContext != null;
    }

    static boolean visible() {
        final ForegroundDetector detector = ForegroundDetector.getInstance();
        return detector != null && detector.isForeground();
    }

    /** ConnectionsManager.isPushConnectionEnabled in these apps: what a starting app should do. */
    public static boolean wantsConnection() {
        return ChihuahuaConfig.keepConnected() || visible();
    }

    // ---- coming and going (main thread, from ChihuahuaCleaner's listener) --------------------

    static void onForeground() {
        if (!mine()) {
            return;
        }
        handler.removeCallbacks(check);
        finishing = false;
        goLive();
        evaluate();
    }

    static void onBackground() {
        if (!mine() || ChihuahuaConfig.keepConnected()) {
            return;
        }
        leftAt = SystemClock.elapsedRealtime();
        // A service can only be started within a few seconds of leaving the screen, so now.
        if (ChihuahuaConfig.autoJoinBusy() || transferring()) {
            finishing = true;
            startService();
        }
        handler.removeCallbacks(check);
        handler.postDelayed(check, QUIET_AFTER_MS);
    }

    /** LaunchActivity.onResume and the switch in Settings. */
    static void apply() {
        if (!mine()) {
            return;
        }
        final boolean stay = ChihuahuaConfig.keepConnected();
        // Telegram's own settings, so its notification screen and a cold start agree with this.
        setFlag(MessagesController.getGlobalNotificationsSettings(), "pushService", stay);
        setFlag(MessagesController.getGlobalNotificationsSettings(), "pushConnection", stay);
        for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
            if (UserConfig.getInstance(a).isClientActivated()) {
                setFlag(MessagesController.getNotificationsSettings(a), "pushService", stay);
                setFlag(MessagesController.getNotificationsSettings(a), "pushConnection", stay);
            }
        }
        startWithPhone(stay);
        if (stay) {
            goLive();
            startService();
        } else if (visible()) {
            goLive();
            evaluate();
        }
    }

    /** An account logged in: it joins the live ones without waiting for the next visit. */
    static void onLogin(int account) {
        if (mine() && wantsConnection() && account >= 0 && account < live.length) {
            live[account] = false; // the slot may still be marked for whoever logged out of it
            setLive(account, true);
        }
    }

    /** The joiner started or ended. */
    static void onJoining() {
        if (mine()) {
            handler.post(check);
        }
    }

    // ---- what is still to finish --------------------------------------------------------------

    /** Something is on its way in or out right now, for any account. */
    static boolean transferring() {
        try {
            for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
                if (!UserConfig.getInstance(a).isClientActivated()) {
                    continue;
                }
                if (SendMessagesHelper.getInstance(a).chihuahuaSending()) {
                    return true;
                }
                final ArrayList<MessageObject> files = new ArrayList<>(DownloadController.getInstance(a).downloadingFiles);
                for (int i = 0; i < files.size(); i++) {
                    final TLRPC.Document document = files.get(i) == null ? null : files.get(i).getDocument();
                    // The list also holds downloads that were interrupted days ago.
                    if (document != null && FileLoader.getInstance(a).isLoadingFile(FileLoader.getAttachFileName(document))) {
                        return true;
                    }
                }
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
        return false;
    }

    /** The app left the screen and is still finishing something; the clean-up waits for it. */
    static boolean working() {
        return mine() && !ChihuahuaConfig.keepConnected() && !visible() && finishing;
    }

    private static void evaluate() {
        handler.removeCallbacks(check);
        if (!mine() || ChihuahuaConfig.keepConnected()) {
            return;
        }
        final boolean visible = visible();
        final boolean joining = ChihuahuaConfig.autoJoinBusy();
        final boolean moving = !visible && transferring()
                && SystemClock.elapsedRealtime() - leftAt < TRANSFER_MAX_MS;
        if (!visible) {
            // Joining, sending and downloading open their own connections as they need them.
            goQuiet();
        }
        if (joining || moving) {
            if (visible) {
                // Already running when the app is left, so joining carries on without a gap.
                startService();
            }
            finishing = !visible;
            handler.postDelayed(check, CHECK_EVERY_MS);
            return;
        }
        finishService();
        if (finishing) {
            finishing = false;
            ChihuahuaCleaner.schedule(60 * 1000L);
        }
    }

    // ---- connections --------------------------------------------------------------------------

    private static void setLive(int account, boolean on) {
        if (account < 0 || account >= live.length || live[account] == on) {
            return;
        }
        live[account] = on;
        try {
            ConnectionsManager.getInstance(account).setPushConnectionEnabled(on);
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    private static void goLive() {
        quiet = false;
        final int round = ++liveRound;
        long delay = 0;
        for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
            if (live[a] || !UserConfig.getInstance(a).isClientActivated()) {
                continue;
            }
            final int account = a;
            delay += LIVE_STEP_MS;
            handler.postDelayed(() -> {
                if (round == liveRound && wantsConnection() && UserConfig.getInstance(account).isClientActivated()) {
                    setLive(account, true);
                }
            }, delay);
        }
    }

    private static void goQuiet() {
        liveRound++;
        if (quiet) {
            return;
        }
        quiet = true;
        for (int a = 0; a < live.length; a++) {
            if (live[a] || UserConfig.getInstance(a).isClientActivated()) {
                live[a] = true; // also one that tgnet itself started connected
                setLive(a, false);
            }
        }
    }

    // ---- the keep-alive service, only while something is being finished -------------------------

    private static void startService() {
        if (serviceRequested || NotificationsService.isRunning()) {
            return;
        }
        serviceRequested = true;
        try {
            final Context context = ApplicationLoader.applicationContext;
            final Intent intent = new Intent(context, NotificationsService.class);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent);
            } else {
                context.startService(intent);
            }
        } catch (Throwable e) {
            // Too late after leaving the screen: the rest is done the next time the app is open.
            serviceRequested = false;
            FileLog.e(e);
        }
    }

    /** NotificationsService.onStartCommand, once it is in the foreground: whether to stay. */
    static boolean onServiceStarted() {
        serviceRequested = false;
        return ChihuahuaConfig.keepConnected() || ChihuahuaConfig.autoJoinBusy() || finishing;
    }

    static void onServiceStopped() {
        serviceRequested = false;
    }

    private static void finishService() {
        // One that was asked for but has not started yet stops itself (onServiceStarted): ending
        // it from here would count as a service that never came to the foreground, and Android
        // closes the whole app for that.
        if (!serviceRequested) {
            NotificationsService.finish();
        }
    }

    // ---- odds and ends ------------------------------------------------------------------------

    private static void setFlag(SharedPreferences preferences, String key, boolean value) {
        if (!preferences.contains(key) || preferences.getBoolean(key, !value) != value) {
            preferences.edit().putBoolean(key, value).apply();
        }
    }

    /** Starting with the phone is off in these apps' manifest; only the switch turns it on. */
    private static void startWithPhone(boolean on) {
        try {
            final Context context = ApplicationLoader.applicationContext;
            final PackageManager manager = context.getPackageManager();
            final ComponentName receiver = new ComponentName(context, AppStartReceiver.class);
            final int wanted = on ? PackageManager.COMPONENT_ENABLED_STATE_ENABLED : PackageManager.COMPONENT_ENABLED_STATE_DEFAULT;
            if (manager.getComponentEnabledSetting(receiver) != wanted) {
                manager.setComponentEnabledSetting(receiver, wanted, PackageManager.DONT_KILL_APP);
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }
}
