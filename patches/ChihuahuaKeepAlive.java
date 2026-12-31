package org.telegram.messenger;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationChannelGroup;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Build;
import android.os.PowerManager;
import android.os.SystemClock;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;

import org.telegram.tgnet.ConnectionsManager;
import org.telegram.tgnet.TLRPC;
import org.telegram.ui.LaunchActivity;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashSet;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicLongArray;

/**
 * Notifications without Google push, for the apps built with NOTIFICATIONS on (Chihuahua 1 and the
 * plain "Chihuahua"). The others never call any of this.
 *
 * Telegram keeps one background connection per account (tgnet's "push connection"). Telegram sends
 * a signal down it whenever there is news; the app then fetches the news and posts the
 * notification. On a phone that sleeps that chain breaks in two places:
 *   - tgnet checks in on that connection every 3 minutes, but on timers that stop while the
 *     processor sleeps, so Telegram drops the connection and nothing arrives until the phone wakes
 *     for some other reason (then everything arrives at once);
 *   - the job meant to keep the phone awake while the news is fetched is a JobScheduler job, which
 *     Android holds back while the phone dozes.
 * So, here:
 *   - an alarm that may fire while the phone dozes wakes it every 3 minutes, has every notifying
 *     account check in, waits for Telegram's answers (and starts a connection again when one does
 *     not answer), then lets the phone sleep;
 *   - a change of network starts every notifying account's connection again at once;
 *   - the same check opens each of those accounts' main connection and asks Telegram for what is
 *     new, so a signal that never came costs minutes, not the message;
 *   - when Telegram signals news the phone is kept awake 20 seconds, long enough to fetch it, and
 *     the fetching is watched: asked for again, then on a new connection, if nothing arrives;
 *   - when a message turns out to have come without its signal, the account is registered for
 *     signals again; when the next one does too, its main connection stays open in the background
 *     for a while (twelve hours, longer each time it goes on), which brings messages at once
 *     without them, but costs battery on a busy account;
 *   - the service's ongoing notification says what is true right now, read from tgnet itself:
 *     "Connected — notifications are working", "Not connected to Telegram — reconnecting", ...
 * Settings → Chihuahua → Notification check shows every link of that chain, and everything on the
 * phone and in the app that keeps notifications from showing (ChihuahuaNotifyBlockers).
 */
public class ChihuahuaKeepAlive {

    public static final String CHANNEL_STATUS = "chihuahua_status_v1";
    public static final String CHANNEL_TEST = "chihuahua_test_v1";
    /** The keep-alive service's ongoing notification, which is the status line. */
    public static final int STATUS_ID = 38154;
    private static final int TEST_ID = 38155;
    private static final int WAKE_REQUEST = 38156;
    public static final long WAKE_INTERVAL_MS = 3 * 60 * 1000L;
    static final String ACTION_WAKE = "org.telegram.messenger.CHIHUAHUA_WAKE";
    /** tgnet asks Telegram to keep a quiet connection 15 minutes, and Android may space the
     *  wake-ups up to 9 minutes apart in deep sleep: an answer older than this is not "connected". */
    private static final long HEALTHY_PONG_MS = 13 * 60 * 1000L;
    /** A check-in unanswered this long: start that connection again. */
    private static final long PING_TIMEOUT_MS = 12000;
    /** The longest one check keeps the phone awake. */
    private static final long CHECK_MAX_MS = 30000;
    /** After a signal, how long the answer to "what is new" may take before the next try. */
    private static final long FOLLOW_MS = 8000;
    /** Telegram holds a signal back half a minute while the account is in use on another device. */
    private static final long SIGNAL_LATE_MS = 45000;

    public static volatile boolean serviceRunning;
    public static volatile boolean foreground;
    public static volatile String trouble = "";
    public static volatile long serviceSince;
    public static volatile long lastWakeAt;
    public static volatile long nextWakeAt;
    public static volatile boolean nextWakeExact = true;
    public static volatile int wakeCount;
    public static volatile long lastNetworkChangeAt;
    public static volatile boolean nativeMissing;

    private static final long[] lastPostedAt = new long[UserConfig.MAX_ACCOUNT_COUNT];
    private static final long[] lastNewsAt = new long[UserConfig.MAX_ACCOUNT_COUNT];
    private static final long[] lastFetchedAt = new long[UserConfig.MAX_ACCOUNT_COUNT];
    private static final long[] missedAt = new long[UserConfig.MAX_ACCOUNT_COUNT];
    /** Written on tgnet's threads, on the clock that runs on while the phone sleeps. */
    private static final AtomicLongArray signalAt = new AtomicLongArray(UserConfig.MAX_ACCOUNT_COUNT);
    private static final AtomicLongArray updatesAt = new AtomicLongArray(UserConfig.MAX_ACCOUNT_COUNT);
    private static volatile long newsWakeUntil;

    private static PowerManager.WakeLock checkWake;
    private static PowerManager.WakeLock newsWake;
    private static ConnectivityManager.NetworkCallback networkCallback;
    private static Network currentNetwork;
    private static long watchingNetworkSince;
    private static BroadcastReceiver screenReceiver;
    private static int checkGeneration;
    private static String postedText;

    /** tgnet's view of one account's background connection; filled in by TgNetWrapper. */
    private static native long[] native_pushStatus(int account);
    /** Has that connection check in now (or start again, with reconnect), on tgnet's thread. */
    private static native void native_checkPush(int account, boolean reconnect);
    /** Opens the account's main connection now (or a new one, with reconnect); Telegram then sends
     *  what it holds for the account. In the background it closes again ten seconds later. */
    private static native void native_fetch(int account, boolean reconnect);
    /** Whether the main connection stays open while the app is in the background. */
    private static native void native_stayConnected(int account, boolean value);
    /** Registers the background connection with Telegram for signals once more. */
    private static native void native_registerAgain(int account);

    // ---- one account's background connection ----------------------------------------------

    public static class PushState {
        public int account;
        public boolean known;
        public boolean enabled;
        public boolean up;
        public boolean network;
        /** How long the last check-in has gone unanswered; -1 when none is outstanding. */
        public long pingWaitMs = -1;
        /** How long ago Telegram last answered a check-in; -1 never. */
        public long sincePongMs = -1;
        /** How long ago Telegram last signalled news; -1 never. */
        public long sinceNewsMs = -1;
        /** How long this connection has been up; -1 while it is not. */
        public long upForMs = -1;
        /** Times the connection closed since the app started. */
        public int drops;
        /** Whether Telegram accepted that it is to signal news on this connection. */
        public boolean registered;
        /** How long ago it last said so; -1 not yet since the app started. */
        public long sinceRegisteredMs = -1;
        /** Why it did not: Telegram's error code, 0 none. */
        public int registerError;
        /** The main connection, on which the messages themselves come. */
        public boolean mainUp;
        /** How long ago Telegram last said anything on it; -1 never. */
        public long sinceMainMs = -1;
        /** It stays open in the background, because a signal was missing. */
        public boolean stay;

        /** The connection Telegram signals news on. */
        public boolean signalOk() {
            return enabled && up && sincePongMs >= 0 && sincePongMs <= HEALTHY_PONG_MS
                    && (pingWaitMs < 0 || pingWaitMs < PING_TIMEOUT_MS + 8000);
        }

        /** Messages can be fetched: Telegram answered on the main connection not long ago. */
        public boolean mainOk() {
            return sinceMainMs >= 0 && sinceMainMs <= HEALTHY_PONG_MS;
        }

        public boolean healthy() {
            return known && mainOk() && (signalOk() || stay && mainUp);
        }
    }

    public static PushState pushState(int account) {
        final PushState s = new PushState();
        s.account = account;
        try {
            final long[] v = native_pushStatus(account);
            if (v != null && v.length >= 8) {
                s.known = true;
                s.enabled = v[0] == 1;
                s.up = v[1] == 1;
                s.pingWaitMs = v[2];
                s.sincePongMs = v[3];
                s.sinceNewsMs = v[4];
                s.drops = (int) v[5];
                s.network = v[6] == 1;
                s.upForMs = v[7];
            }
            if (v != null && v.length >= 14) {
                s.registered = v[8] == 1;
                s.sinceRegisteredMs = v[9];
                s.registerError = (int) v[10];
                s.mainUp = v[11] == 1;
                s.sinceMainMs = v[12];
                s.stay = v[13] == 1;
            }
            nativeMissing = false;
        } catch (Throwable e) {
            // Before the native library is loaded, or a build without the tgnet part.
            nativeMissing = true;
        }
        return s;
    }

    private static void checkPush(int account, boolean reconnect) {
        try {
            native_checkPush(account, reconnect);
        } catch (Throwable e) {
            nativeMissing = true;
        }
    }

    private static void fetch(int account, boolean reconnect) {
        try {
            native_fetch(account, reconnect);
        } catch (Throwable e) {
            nativeMissing = true;
        }
    }

    /** Asks Telegram what is new since the last message this account has. */
    private static void askForNews(int account) {
        Utilities.stageQueue.postRunnable(() -> {
            try {
                MessagesController.getInstance(account).getDifference();
            } catch (Throwable e) {
                FileLog.e(e);
            }
        });
    }

    /** The account whose chats are on the screen fetches by itself, and shows "Updating..." when asked. */
    private static boolean inFront(int account) {
        return ConnectionsManager.getInstance(account).getPauseTime() == 0;
    }

    /** Accounts logged in here with notifications switched on, in the app's account order. */
    public static ArrayList<Integer> notifyingAccounts() {
        final ArrayList<Integer> list = new ArrayList<>();
        try {
            for (int a : ChihuahuaConfig.accountsInOrder()) {
                if (UserConfig.getInstance(a).isClientActivated() && ChihuahuaConfig.notificationsEnabled(a)) {
                    list.add(a);
                }
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
        return list;
    }

    public static int silentAccounts() {
        int count = 0;
        for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
            if (UserConfig.getInstance(a).isClientActivated() && !ChihuahuaConfig.notificationsEnabled(a)) {
                count++;
            }
        }
        return count;
    }

    // ---- the service ------------------------------------------------------------------------

    /** NotificationsService's startForeground, with the status line as its notification. */
    public static void startForeground(Service service) {
        try {
            final Context ctx = service.getApplicationContext();
            ensureChannels(ctx);
            final String line = statusLine();
            final String details = statusDetails(ctx);
            final Notification notification = buildStatus(ctx, line, details);
            if (Build.VERSION.SDK_INT >= 34) {
                service.startForeground(STATUS_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            } else {
                service.startForeground(STATUS_ID, notification);
            }
            foreground = true;
            trouble = "";
            postedText = line + "\n" + details;
        } catch (Throwable e) {
            foreground = false;
            trouble = "Android refused to keep the app running in the background (" + e.getClass().getSimpleName() + ")";
            FileLog.e(e);
            // Started with startForegroundService and not in the foreground: stop now, or Android
            // ends the whole app ten seconds later. The 3-minute wake-up tries again.
            try {
                service.stopSelf();
            } catch (Throwable ignore) {
            }
        }
    }

    public static void onServiceStarted(Service service) {
        if (!ChihuahuaConfig.NOTIFICATIONS) {
            return;
        }
        final Context ctx = service.getApplicationContext();
        scheduleWake(ctx);
        if (!foreground) {
            return;
        }
        serviceRunning = true;
        if (serviceSince == 0) {
            serviceSince = System.currentTimeMillis();
        }
        watchNetwork(ctx);
        watchScreen(ctx);
        runCheck(false);
        AndroidUtilities.cancelRunOnUIThread(screenTick);
        if (ApplicationLoader.isScreenOn) {
            AndroidUtilities.runOnUIThread(screenTick, 30000);
        }
    }

    public static void onServiceDestroyed() {
        serviceRunning = false;
        foreground = false;
        postedText = null;
    }

    /** ApplicationLoader.startPushService could not start the service. */
    public static void startFailed(Throwable e) {
        if (!ChihuahuaConfig.NOTIFICATIONS) {
            return;
        }
        trouble = "the phone did not let the background service start (" + e.getClass().getSimpleName() + ") — open the app once";
        FileLog.e(e);
    }

    /** Start the service if Android stopped it. */
    private static void ensureService() {
        if (serviceRunning) {
            return;
        }
        try {
            ApplicationLoader.startPushService();
        } catch (Throwable e) {
            startFailed(e);
        }
    }

    /** MY_PACKAGE_REPLACED (an update was installed) and the service's own restart broadcast. */
    public static boolean handleStartIntent(Context context, Intent intent) {
        if (!ChihuahuaConfig.NOTIFICATIONS) {
            return false;
        }
        final String action = intent.getAction();
        if (!Intent.ACTION_MY_PACKAGE_REPLACED.equals(action) && !"org.telegram.start".equals(action)) {
            return false;
        }
        final Context ctx = context.getApplicationContext();
        AndroidUtilities.runOnUIThread(() -> {
            try {
                ApplicationLoader.postInitApplication();
                ApplicationLoader.startPushService();
                scheduleWake(ctx);
            } catch (Throwable e) {
                startFailed(e);
            }
        });
        return true;
    }

    // ---- the 3-minute wake-up ---------------------------------------------------------------

    public static void scheduleWake(Context ctx) {
        if (!ChihuahuaConfig.NOTIFICATIONS || ctx == null) {
            return;
        }
        try {
            final AlarmManager am = (AlarmManager) ctx.getSystemService(Context.ALARM_SERVICE);
            if (am == null) {
                return;
            }
            final Intent intent = new Intent(ctx, ChihuahuaWakeReceiver.class).setAction(ACTION_WAKE);
            final PendingIntent pi = PendingIntent.getBroadcast(ctx, WAKE_REQUEST, intent,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            final long at = SystemClock.elapsedRealtime() + WAKE_INTERVAL_MS;
            boolean exact = true;
            if (Build.VERSION.SDK_INT >= 31 && !am.canScheduleExactAlarms()) {
                exact = false;
            }
            if (Build.VERSION.SDK_INT >= 23) {
                if (exact) {
                    am.setExactAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, pi);
                } else {
                    am.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, pi);
                }
            } else {
                am.setExact(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, pi);
            }
            nextWakeAt = System.currentTimeMillis() + WAKE_INTERVAL_MS;
            nextWakeExact = exact;
        } catch (Throwable e) {
            FileLog.e(e);
            trouble = "the 3-minute wake-up could not be set (" + e.getClass().getSimpleName() + ")";
        }
    }

    /** ChihuahuaWakeReceiver: the alarm fired. */
    static void onWake(Context ctx) {
        holdCheckWake(ctx, CHECK_MAX_MS + 5000);
        lastWakeAt = System.currentTimeMillis();
        wakeCount++;
        // The next one first, so nothing below can end the chain.
        scheduleWake(ctx);
        ensureService();
        runCheck(false);
    }

    // ---- checking the connections ---------------------------------------------------------

    /** Every notifying account checks in now; the phone stays awake until Telegram answers. */
    public static void checkNow() {
        runCheck(false);
    }

    /** One check: when it began, which accounts take part, and what was already tried for each. */
    private static final class Round {
        final ArrayList<Integer> accounts;
        final long startedAt = SystemClock.elapsedRealtime();
        final HashSet<Integer> signalAgain = new HashSet<>();
        final HashSet<Integer> mainAgain = new HashSet<>();
        final HashSet<Integer> asked = new HashSet<>();

        Round(ArrayList<Integer> accounts) {
            this.accounts = accounts;
        }
    }

    private static void runCheck(final boolean reconnect) {
        if (!ChihuahuaConfig.NOTIFICATIONS) {
            return;
        }
        AndroidUtilities.runOnUIThread(() -> {
            final ArrayList<Integer> accounts = notifyingAccounts();
            if (accounts.isEmpty()) {
                releaseCheckWake();
                refreshStatus();
                return;
            }
            holdCheckWake(ApplicationLoader.applicationContext, CHECK_MAX_MS + 5000);
            for (int a : accounts) {
                // tgnet hears about the network from a broadcast, and does nothing while it believes
                // there is none; one that got lost would silence every account.
                ConnectionsManager.getInstance(a).checkConnection();
                connect(a);
                checkPush(a, reconnect);
                fetch(a, reconnect);
            }
            poll(++checkGeneration, new Round(accounts));
        });
    }

    /** Makes sure tgnet keeps this account's background connection, whatever it was started with. */
    private static void connect(int account) {
        final PushState s = pushState(account);
        if (s.known && !s.enabled) {
            ConnectionsManager.getInstance(account).setPushConnectionEnabled(true);
        }
        applyStay(account, true);
    }

    private static void poll(final int generation, final Round round) {
        AndroidUtilities.runOnUIThread(() -> {
            if (generation != checkGeneration) {
                return;
            }
            final long age = SystemClock.elapsedRealtime() - round.startedAt;
            boolean waiting = false;
            for (int a : round.accounts) {
                final PushState s = pushState(a);
                if (!s.known || !s.network) {
                    continue;
                }
                if (s.enabled && (!s.up || s.pingWaitMs >= 0)) {
                    waiting = true;
                    if ((s.pingWaitMs >= PING_TIMEOUT_MS || !s.up && age >= PING_TIMEOUT_MS) && round.signalAgain.add(a)) {
                        checkPush(a, true);
                    }
                }
                if (s.sinceMainMs < 0 || s.sinceMainMs > age) {
                    // Nothing from Telegram on the main connection since this check began.
                    waiting = true;
                    if (age >= PING_TIMEOUT_MS && round.mainAgain.add(a)) {
                        fetch(a, true);
                    }
                    continue;
                }
                lastFetchedAt[a] = System.currentTimeMillis();
                if (inFront(a)) {
                    continue;
                }
                if (round.asked.add(a)) {
                    askForNews(a);
                    waiting = true;
                } else if (ConnectionsManager.getInstance(a).getConnectionState() == ConnectionsManager.ConnectionStateUpdating) {
                    // Still fetching: its ten seconds in the background start again.
                    ConnectionsManager.getInstance(a).resumeNetworkMaybe();
                    waiting = true;
                }
            }
            refreshStatus();
            if (!waiting || age >= CHECK_MAX_MS) {
                // What has just come is still being stored and shown.
                holdCheckWake(ApplicationLoader.applicationContext, 5000);
                return;
            }
            poll(generation, round);
        }, 1000);
    }

    // ---- news -------------------------------------------------------------------------------

    /** ConnectionsManager.onInternalPushReceived: Telegram signalled news for this account. */
    public static void onNews(int account) {
        if (!ChihuahuaConfig.NOTIFICATIONS || account < 0 || account >= signalAt.length()) {
            return;
        }
        final long now = SystemClock.elapsedRealtime();
        lastNewsAt[account] = System.currentTimeMillis();
        signalAt.set(account, now);
        holdNewsWake(20000);
        fetch(account, false);
        follow(account, now, 0);
    }

    /** After a signal, until the news is there: ask for it, then ask on a new connection. */
    private static void follow(final int account, final long signalled, final int step) {
        AndroidUtilities.runOnUIThread(() -> {
            if (signalAt.get(account) != signalled || updatesAt.get(account) >= signalled || inFront(account)) {
                return;         // a newer signal is being followed, or it has come
            }
            if (step > 0) {
                final PushState s = pushState(account);
                if (s.sinceMainMs >= 0 && s.sinceMainMs < FOLLOW_MS) {
                    return;     // Telegram answered the question: whatever there was has come with it
                }
                fetch(account, true);
            }
            holdNewsWake(20000);
            askForNews(account);
            if (step < 2) {
                follow(account, signalled, step + 1);
            }
        }, step == 0 ? 3000 : FOLLOW_MS);
    }

    /** ConnectionsManager.onUnparsedMessageReceived, for every update: something came in. */
    public static void onUpdates(int account) {
        if (!ChihuahuaConfig.NOTIFICATIONS || account < 0 || account >= updatesAt.length()) {
            return;
        }
        updatesAt.set(account, SystemClock.elapsedRealtime());
        if (ApplicationLoader.mainInterfacePaused) {
            holdNewsWake(5000);     // the phone may have woken for this packet alone
        }
    }

    /**
     * NotificationsController is about to show the newest message (fresh: it was not shown before).
     * A message that is found by a check means that Telegram's signals do not reach this account,
     * if the connection for them was up when it was sent, and has answered since.
     */
    public static void onNotify(int account, int date, boolean fresh) {
        if (!ChihuahuaConfig.NOTIFICATIONS || !fresh || account < 0 || account >= signalAt.length()) {
            return;
        }
        try {
            final ConnectionsManager connections = ConnectionsManager.getInstance(account);
            final long ageMs = Math.max(0, connections.getCurrentTime() - date) * 1000L;
            final long pausedAt = connections.getPauseTime();
            if (pausedAt == 0 || System.currentTimeMillis() - pausedAt < ageMs + 20000) {
                return;         // the account was on the screen when the message was sent
            }
            final long signalled = signalAt.get(account);
            if (signalled != 0 && SystemClock.elapsedRealtime() - signalled <= ageMs + 10000) {
                signalWorked(account);
                return;
            }
            final PushState s = pushState(account);
            if (ageMs >= SIGNAL_LATE_MS && ageMs <= 30 * 60000L && s.known && s.enabled && !s.stay
                    && s.upForMs >= ageMs + 10000 && s.sincePongMs >= 0 && s.sincePongMs < ageMs) {
                signalMissed(account);
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    // ---- staying connected when signals are missing ------------------------------------------

    private static String stayKey(int account) {
        return "signal_stay_until_" + UserConfig.getInstance(account).getClientUserId();
    }

    private static String missedKey(int account) {
        return "signal_missed_" + UserConfig.getInstance(account).getClientUserId();
    }

    /** Until when this account's main connection stays open in the background; 0 it does not. */
    public static long stayUntil(int account) {
        final long until = ChihuahuaConfig.prefs().getLong(stayKey(account), 0);
        return until > System.currentTimeMillis() ? until : 0;
    }

    /** Tells tgnet whether to keep this account's main connection too. */
    static void applyStay(int account, boolean notifies) {
        final boolean stay = notifies && stayUntil(account) != 0;
        try {
            if (pushState(account).stay != stay) {
                native_stayConnected(account, stay);
            }
        } catch (Throwable e) {
            nativeMissing = true;
        }
    }

    private static void signalMissed(int account) {
        final long now = SystemClock.elapsedRealtime();
        if (missedAt[account] != 0 && now - missedAt[account] < 60000) {
            return;             // more messages found by the same check
        }
        missedAt[account] = now;
        final SharedPreferences prefs = ChihuahuaConfig.prefs();
        final int missed = prefs.getInt(missedKey(account), 0) + 1;     // in a row: signalWorked() ends it
        final long hours = missed < 2 ? 0 : Math.min(12L << Math.min(missed - 2, 4), 7 * 24);
        final SharedPreferences.Editor editor = prefs.edit().putInt(missedKey(account), missed);
        if (hours != 0) {
            editor.putLong(stayKey(account), System.currentTimeMillis() + hours * 60 * 60 * 1000L);
        }
        editor.apply();
        if (BuildVars.LOGS_ENABLED) {
            FileLog.d("chihuahua: a message came without its signal, account " + account + ", " + missed + " in a row, stays connected for " + hours + " hours");
        }
        try {
            native_registerAgain(account);
        } catch (Throwable e) {
            nativeMissing = true;
        }
        applyStay(account, true);
    }

    private static void signalWorked(int account) {
        final SharedPreferences prefs = ChihuahuaConfig.prefs();
        if (prefs.getInt(missedKey(account), 0) != 0) {
            prefs.edit().remove(missedKey(account)).apply();
        }
    }

    /** NotificationsController posted (or updated) a message notification for this account. */
    public static void notePosted(int account) {
        if (account >= 0 && account < lastPostedAt.length) {
            lastPostedAt[account] = System.currentTimeMillis();
        }
    }

    private static synchronized void holdNewsWake(long ms) {
        final long until = SystemClock.elapsedRealtime() + ms;
        if (until < newsWakeUntil + 1000) {
            return;             // held long enough already; a busy account asks many times a second
        }
        try {
            if (newsWake == null) {
                final PowerManager pm = (PowerManager) ApplicationLoader.applicationContext.getSystemService(Context.POWER_SERVICE);
                final PowerManager.WakeLock lock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "chihuahua:news");
                lock.setReferenceCounted(false);
                newsWake = lock;
            }
            newsWake.acquire(ms);
            newsWakeUntil = until;
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    private static void holdCheckWake(Context ctx, long ms) {
        try {
            if (checkWake == null) {
                final Context c = ctx != null ? ctx : ApplicationLoader.applicationContext;
                final PowerManager pm = (PowerManager) c.getSystemService(Context.POWER_SERVICE);
                final PowerManager.WakeLock lock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "chihuahua:check");
                lock.setReferenceCounted(false);
                checkWake = lock;
            }
            checkWake.acquire(ms);
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    private static void releaseCheckWake() {
        try {
            if (checkWake != null && checkWake.isHeld()) {
                checkWake.release();
            }
        } catch (Throwable ignore) {
        }
    }

    // ---- watching the network and the screen ------------------------------------------------

    private static final Runnable networkPoke = () -> runCheck(true);

    private static void watchNetwork(Context ctx) {
        if (networkCallback != null || Build.VERSION.SDK_INT < 24) {
            return;
        }
        try {
            final ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) {
                return;
            }
            final ConnectivityManager.NetworkCallback callback = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network network) {
                    AndroidUtilities.runOnUIThread(() -> {
                        if (network.equals(currentNetwork)) {
                            return;
                        }
                        // Android reports the network it already has the moment the watch begins.
                        final boolean initial = currentNetwork == null && SystemClock.elapsedRealtime() - watchingNetworkSince < 1500;
                        currentNetwork = network;
                        if (!initial) {
                            networkChanged();
                        }
                    });
                }

                @Override
                public void onLost(Network network) {
                    AndroidUtilities.runOnUIThread(() -> {
                        if (network.equals(currentNetwork)) {
                            currentNetwork = null;
                        }
                        networkChanged();
                    });
                }
            };
            watchingNetworkSince = SystemClock.elapsedRealtime();
            cm.registerDefaultNetworkCallback(callback);
            networkCallback = callback;
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    /** A burst of network callbacks becomes one reconnect, 1.5 s after the last of them. */
    private static void networkChanged() {
        lastNetworkChangeAt = System.currentTimeMillis();
        holdCheckWake(ApplicationLoader.applicationContext, 5000);
        AndroidUtilities.cancelRunOnUIThread(networkPoke);
        AndroidUtilities.runOnUIThread(networkPoke, 1500);
    }

    private static final Runnable screenTick = new Runnable() {
        @Override
        public void run() {
            refreshStatus();
            if (ApplicationLoader.isScreenOn) {
                AndroidUtilities.runOnUIThread(this, 30000);
            }
        }
    };

    private static void watchScreen(Context ctx) {
        if (screenReceiver != null) {
            return;
        }
        try {
            final BroadcastReceiver receiver = new BroadcastReceiver() {
                @Override
                public void onReceive(Context context, Intent intent) {
                    if (intent == null) {
                        return;
                    }
                    if (Intent.ACTION_SCREEN_ON.equals(intent.getAction())) {
                        // He is about to look at the phone: make the line true before he does.
                        runCheck(false);
                        AndroidUtilities.cancelRunOnUIThread(screenTick);
                        AndroidUtilities.runOnUIThread(screenTick, 30000);
                    } else if (Intent.ACTION_SCREEN_OFF.equals(intent.getAction())) {
                        AndroidUtilities.cancelRunOnUIThread(screenTick);
                    }
                }
            };
            final IntentFilter filter = new IntentFilter(Intent.ACTION_SCREEN_ON);
            filter.addAction(Intent.ACTION_SCREEN_OFF);
            ctx.registerReceiver(receiver, filter);
            screenReceiver = receiver;
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    // ---- the status line ----------------------------------------------------------------------

    public static void refreshSoon() {
        if (!ChihuahuaConfig.NOTIFICATIONS) {
            return;
        }
        AndroidUtilities.runOnUIThread(ChihuahuaKeepAlive::refreshStatus, 300);
    }

    /** Re-posts the service's notification when what it should say has changed. */
    public static void refreshStatus() {
        if (!ChihuahuaConfig.NOTIFICATIONS || !serviceRunning || !foreground) {
            return;
        }
        try {
            final Context ctx = ApplicationLoader.applicationContext;
            final String line = statusLine();
            final String details = statusDetails(ctx);
            final String text = line + "\n" + details;
            if (text.equals(postedText)) {
                return;
            }
            final NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null) {
                return;
            }
            nm.notify(STATUS_ID, buildStatus(ctx, line, details));
            postedText = text;
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    private static Notification buildStatus(Context ctx, String line, String details) {
        final Intent open = new Intent(ctx, LaunchActivity.class);
        open.setAction(Intent.ACTION_MAIN);
        open.addCategory(Intent.CATEGORY_LAUNCHER);
        final PendingIntent contentIntent = PendingIntent.getActivity(ctx, 0, open,
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        final NotificationCompat.Builder builder = new NotificationCompat.Builder(ctx, CHANNEL_STATUS)
                .setSmallIcon(R.drawable.notification)
                .setContentTitle(LocaleController.getString(R.string.AppName))
                .setContentText(line)
                .setContentIntent(contentIntent)
                .setOngoing(true)
                .setShowWhen(false)
                .setOnlyAlertOnce(true)
                .setSilent(true)
                .setCategory(NotificationCompat.CATEGORY_SERVICE)
                .setPriority(NotificationCompat.PRIORITY_LOW)
                .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE);
        if (details != null && !details.isEmpty()) {
            builder.setStyle(new NotificationCompat.BigTextStyle().bigText(line + "\n" + details));
        }
        return builder.build();
    }

    /** The line in the notification bar. */
    public static String statusLine() {
        if (!ChihuahuaConfig.NOTIFICATIONS) {
            return "Connected in the background";
        }
        final ArrayList<Integer> accounts = notifyingAccounts();
        if (accounts.isEmpty()) {
            return "Notifications are off for every account";
        }
        if (!ApplicationLoader.isNetworkOnline()) {
            return "No internet — notifications resume when it is back";
        }
        int down = 0;
        boolean known = true;
        for (int a : accounts) {
            final PushState s = pushState(a);
            if (!s.known) {
                known = false;
            }
            if (!s.healthy()) {
                down++;
            }
        }
        if (!known) {
            return "Can't read the connection — open Settings → Chihuahua → Notification check";
        }
        if (down == 0) {
            return accounts.size() == 1 ? "Connected — notifications are working"
                    : "Connected — notifications are working (" + accounts.size() + " accounts)";
        }
        if (down == accounts.size()) {
            return "Not connected to Telegram — reconnecting";
        }
        return down + " of " + accounts.size() + " accounts not connected — reconnecting";
    }

    /** The expanded text: one line per notifying account, then anything that needs fixing. */
    public static String statusDetails(Context ctx) {
        final StringBuilder sb = new StringBuilder();
        try {
            final ArrayList<Integer> accounts = notifyingAccounts();
            final int shown = Math.min(accounts.size(), 6);
            for (int i = 0; i < shown; i++) {
                final int a = accounts.get(i);
                if (sb.length() > 0) {
                    sb.append('\n');
                }
                sb.append(accountName(a)).append(": ").append(accountLine(pushState(a)));
            }
            if (accounts.size() > shown) {
                sb.append("\n+").append(accounts.size() - shown).append(" more accounts");
            }
            if (!notificationsAllowed(ctx)) {
                sb.append("\n⚠ The phone does not allow this app's notifications");
            }
            if (!batteryUnrestricted(ctx)) {
                sb.append("\n⚠ Battery is restricted — the phone may stop the app while it sleeps");
            }
            if (!exactAlarmsAllowed(ctx)) {
                sb.append("\n⚠ Exact wake-ups are not allowed — checks may run late");
            }
            final String t = trouble;
            if (t != null && !t.isEmpty()) {
                sb.append("\n⚠ ").append(t);
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
        return sb.toString();
    }

    /** "connected since 08:12 · last answer 10:42" and the like. */
    public static String accountLine(PushState s) {
        if (!s.known) {
            return "connection state unknown";
        }
        if (!s.enabled) {
            return "background connection off, on again at the next check";
        }
        if (!s.network) {
            return "waiting for internet";
        }
        final long answered = s.sinceMainMs < 0 ? s.sincePongMs : s.sincePongMs < 0 ? s.sinceMainMs : Math.min(s.sincePongMs, s.sinceMainMs);
        final String heard = answered >= 0 ? " · last answer " + clockAgo(answered) : "";
        if (s.healthy()) {
            return (s.upForMs >= 0 ? "connected since " + clockAgo(s.upForMs) : "connected") + heard;
        }
        if (s.signalOk()) {
            return "signals work, but messages could not be fetched" + heard;
        }
        if (!s.up) {
            return "reconnecting" + heard;
        }
        if (s.pingWaitMs >= 0) {
            return "waiting for Telegram to answer" + heard;
        }
        return "not confirmed yet" + heard;
    }

    /** One word or two for the row in Settings → Chihuahua. */
    public static String shortState() {
        final ArrayList<Integer> accounts = notifyingAccounts();
        if (accounts.isEmpty()) {
            return "Off";
        }
        if (!serviceRunning || !foreground) {
            return "Not running";
        }
        if (!ApplicationLoader.isNetworkOnline()) {
            return "No internet";
        }
        for (int a : accounts) {
            if (!pushState(a).healthy()) {
                return "Not connected";
            }
        }
        return "Working";
    }

    // ---- what the check page reads ------------------------------------------------------------

    public static long lastPostedAt(int account) {
        return account >= 0 && account < lastPostedAt.length ? lastPostedAt[account] : 0;
    }

    public static long lastNewsAt(int account) {
        return account >= 0 && account < lastNewsAt.length ? lastNewsAt[account] : 0;
    }

    /** When a check last reached Telegram and asked it for this account's news. */
    public static long lastFetchedAt(int account) {
        return account >= 0 && account < lastFetchedAt.length ? lastFetchedAt[account] : 0;
    }

    public static boolean notificationsAllowed(Context ctx) {
        try {
            if (Build.VERSION.SDK_INT >= 33 && ctx.checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
                return false;
            }
            return NotificationManagerCompat.from(ctx).areNotificationsEnabled();
        } catch (Throwable e) {
            return true;
        }
    }

    /** Whether the user switched the status line's own channel off. */
    public static boolean statusChannelOn(Context ctx) {
        try {
            if (Build.VERSION.SDK_INT < 26) {
                return true;
            }
            final NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
            final NotificationChannel channel = nm == null ? null : nm.getNotificationChannel(CHANNEL_STATUS);
            return channel == null || channel.getImportance() != NotificationManager.IMPORTANCE_NONE;
        } catch (Throwable e) {
            return true;
        }
    }

    public static boolean batteryUnrestricted(Context ctx) {
        try {
            if (Build.VERSION.SDK_INT < 23) {
                return true;
            }
            final PowerManager pm = (PowerManager) ctx.getSystemService(Context.POWER_SERVICE);
            return pm == null || pm.isIgnoringBatteryOptimizations(ctx.getPackageName());
        } catch (Throwable e) {
            return true;
        }
    }

    public static boolean exactAlarmsAllowed(Context ctx) {
        try {
            if (Build.VERSION.SDK_INT < 31) {
                return true;
            }
            final AlarmManager am = (AlarmManager) ctx.getSystemService(Context.ALARM_SERVICE);
            return am == null || am.canScheduleExactAlarms();
        } catch (Throwable e) {
            return true;
        }
    }

    /** The foreground type Android read out of the manifest for the keep-alive service. */
    public static String foregroundTypeName(Context ctx) {
        if (Build.VERSION.SDK_INT < 29) {
            return "not used before Android 10";
        }
        try {
            final ServiceInfo info = ctx.getPackageManager().getServiceInfo(new ComponentName(ctx, NotificationsService.class), 0);
            final int type = info.getForegroundServiceType();
            if ((type & 0x40000000) != 0) {
                return "specialUse";
            }
            if (type == 0) {
                return "none";
            }
            return "type " + type;
        } catch (Throwable e) {
            return "unknown (" + e.getClass().getSimpleName() + ")";
        }
    }

    public static String networkName(Context ctx) {
        try {
            if (Build.VERSION.SDK_INT >= 23) {
                final ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
                final Network network = cm == null ? null : cm.getActiveNetwork();
                if (network == null) {
                    return "none";
                }
                final NetworkCapabilities caps = cm.getNetworkCapabilities(network);
                if (caps == null) {
                    return "unknown";
                }
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                    return "VPN";
                }
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                    return "Wi-Fi";
                }
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)) {
                    return "mobile data";
                }
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) {
                    return "Ethernet";
                }
                return "other";
            }
        } catch (Throwable ignore) {
        }
        return ApplicationLoader.isNetworkOnline() ? "online" : "none";
    }

    public static String accountName(int account) {
        try {
            final TLRPC.User user = UserConfig.getInstance(account).getCurrentUser();
            if (user != null) {
                final String name = UserObject.getFirstName(user);
                if (name != null && !name.trim().isEmpty()) {
                    return name.trim();
                }
            }
        } catch (Throwable ignore) {
        }
        return "Account " + (account + 1);
    }

    /** Clock time of something that happened this long ago: "10:42", or "18 Dec 10:42". */
    public static String clockAgo(long agoMs) {
        return clock(System.currentTimeMillis() - Math.max(0, agoMs));
    }

    public static String clock(long wallMs) {
        if (wallMs <= 0) {
            return "never";
        }
        final boolean today = System.currentTimeMillis() - wallMs < 20 * 60 * 60 * 1000L;
        return new SimpleDateFormat(today ? "HH:mm" : "d MMM HH:mm", Locale.US).format(new Date(wallMs));
    }

    /** "22:00", with the day unless it is today. */
    public static String clockWithDay(long wallMs) {
        final SimpleDateFormat day = new SimpleDateFormat("d MMM", Locale.US);
        final Date when = new Date(wallMs);
        final String time = new SimpleDateFormat("HH:mm", Locale.US).format(when);
        return day.format(when).equals(day.format(new Date())) ? time : day.format(when) + " " + time;
    }

    // ---- channels and the test notification ------------------------------------------------

    public static void ensureChannels(Context ctx) {
        if (Build.VERSION.SDK_INT < 26) {
            return;
        }
        try {
            final NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm == null) {
                return;
            }
            if (nm.getNotificationChannel(CHANNEL_STATUS) == null) {
                final NotificationChannel channel = new NotificationChannel(CHANNEL_STATUS, "Connection status", NotificationManager.IMPORTANCE_LOW);
                channel.setDescription("The line that says whether Telegram is connected and notifications are working");
                channel.setShowBadge(false);
                channel.enableLights(false);
                channel.enableVibration(false);
                channel.setSound(null, null);
                nm.createNotificationChannel(channel);
            }
            if (nm.getNotificationChannel(CHANNEL_TEST) == null) {
                final NotificationChannel channel = new NotificationChannel(CHANNEL_TEST, "Test notifications", NotificationManager.IMPORTANCE_HIGH);
                channel.setDescription("Sent from Settings → Chihuahua → Notification check");
                nm.createNotificationChannel(channel);
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    /** Posts one alert, so he can hear and see what a notification looks like on this phone. */
    public static boolean postTest(Context ctx) {
        try {
            ensureChannels(ctx);
            final Intent open = new Intent(ctx, LaunchActivity.class);
            open.setAction(Intent.ACTION_MAIN);
            open.addCategory(Intent.CATEGORY_LAUNCHER);
            final PendingIntent contentIntent = PendingIntent.getActivity(ctx, 1, open,
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
            final NotificationCompat.Builder builder = new NotificationCompat.Builder(ctx, CHANNEL_TEST)
                    .setSmallIcon(R.drawable.notification)
                    .setContentTitle(LocaleController.getString(R.string.AppName))
                    .setContentText("Test notification, sent at " + clock(System.currentTimeMillis()))
                    .setContentIntent(contentIntent)
                    .setAutoCancel(true)
                    .setCategory(NotificationCompat.CATEGORY_MESSAGE)
                    .setPriority(NotificationCompat.PRIORITY_HIGH)
                    .setDefaults(NotificationCompat.DEFAULT_ALL);
            NotificationManagerCompat.from(ctx).notify(TEST_ID, builder.build());
            return true;
        } catch (Throwable e) {
            FileLog.e(e);
            return false;
        }
    }
}
