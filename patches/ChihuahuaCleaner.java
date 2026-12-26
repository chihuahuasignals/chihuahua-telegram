package org.telegram.messenger;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.Process;
import android.util.SparseArray;

import org.telegram.messenger.ringtone.RingtoneDataStore;
import org.telegram.messenger.voip.VoIPService;
import org.telegram.tgnet.ConnectionsManager;
import org.telegram.tgnet.tl.TL_account;
import org.telegram.ui.Components.ForegroundDetector;

import java.io.File;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.Map;
import java.util.Random;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

/**
 * No cache is kept. A minute after the app leaves the screen everything it downloaded is deleted
 * from the phone: photos, videos, files, voice messages, stories, stickers, avatars, and what its
 * built-in browser saved. Videos, files and voice messages of the last 15 minutes go in a second
 * round, so a quick look at another app does not cost a video that is half watched. All of it is on
 * Telegram's servers and downloads again when it is looked at.
 *
 * In the apps without notifications the saved posts of groups and channels go too
 * (MessagesStorage.chihuahuaTrimGroups): with many accounts in busy groups those databases take far
 * more space than the media. In the apps that notify that part only runs from "Clean up now" in
 * Settings → Chihuahua, because a post that was deleted on Telegram cannot be loaded again.
 *
 * Never touched: logins, the messages of private and secret chats, drafts, messages that are not
 * sent yet, voice messages and stories still being made, custom notification sounds, and anything
 * saved to the gallery or to Downloads. The apps that notify also keep the small profile pictures
 * (Telegram's own rule deletes those after a day), because their notifications show them.
 */
public class ChihuahuaCleaner {

    /** No reaction animations or greeting stickers "just in case" (customize.py, patch_no_cache). */
    public static final boolean NO_PREFETCH = true;

    /**
     * MessagesStorage, for each new message: may its picture be downloaded before the chat is
     * opened? Only where a notification is about to show it.
     */
    static boolean mayPrefetch(int account, long dialogId) {
        try {
            return ChihuahuaConfig.NOTIFICATIONS && ChihuahuaConfig.notificationsEnabled(account)
                    && !MessagesController.getInstance(account).isDialogMuted(dialogId, 0);
        } catch (Throwable e) {
            return false;
        }
    }

    private static final int JOB_CLEAN = 38161;
    private static final int JOB_CHECK_IN = 38162;

    private static final long SECOND = 1000L;
    private static final long MINUTE = 60 * SECOND;
    private static final long HOUR = 60 * MINUTE;
    private static final long DAY = 24 * HOUR;

    /** Written this recently: something may be about to use it. */
    private static final long FRESH_MS = 30 * SECOND;
    /** A part of a download that grew this recently is still being downloaded. */
    private static final long FRESH_PART_MS = 2 * MINUTE;
    /** Videos, files and voice messages: long enough to come back to one. */
    private static final long FRESH_OPENED_MS = 15 * MINUTE;
    /** Files made on this phone, on their way into a message. */
    private static final long FRESH_OWN_MS = DAY;

    /** An app that has not been opened for this long connects its accounts once. */
    private static final long CHECK_IN_AFTER_MS = 30 * DAY;

    private static final String KEY_LAST_OPENED = "last_opened";
    private static final String KEY_LAST_CLEAN = "last_clean";
    private static final String KEY_LAST_FREED = "last_clean_freed";

    /**
     * Names Telegram gives to files it makes itself, all with a local id (-210000 and counting down)
     * or Integer.MIN_VALUE in them: "-210123_temp.jpg", "-2147483648_-210124.jpg",
     * "1766750000000_-210125.mp4", "1766750000000_-2147483648_-210126.ogg", "rich_anim_-210127.mp4".
     * Downloaded photos are "-<19 digits>_<size>.jpg", downloaded files "<dc>_<id>.<ext>".
     */
    private static final Pattern OWN_FILE = Pattern.compile("^(?:-\\d{6,8}(?!\\d)|-2147483648_|\\d{13}_-|rich_)");
    private static final Pattern PART_FILE = Pattern.compile("\\.(?:temp|tmp|pt|preload|iv|enc)$");
    /** A small profile picture: "-<photo id>_97.jpg", 97 being 'a', Telegram's name for the smallest size. */
    private static final Pattern SMALL_AVATAR = Pattern.compile("^-?\\d+_97\\.jpg$");

    /** Set when the app comes back to the screen; a clean-up that is under way ends at its next step. */
    private static volatile boolean stop;
    private static volatile boolean running;
    private static int postponed;
    /** The app left the screen and its clean-up has not started yet. */
    private static boolean due;

    public static class Result {
        public long freed;
        public int files;
        /** Some files were too fresh to delete: worth another round. */
        boolean again;
    }

    private static SharedPreferences prefs() {
        return ApplicationLoader.applicationContext.getSharedPreferences("chihuahua", Context.MODE_PRIVATE);
    }

    // ---- when ---------------------------------------------------------------------------------

    /** ApplicationLoader.onCreate, right after the foreground detector exists. */
    public static void install() {
        final ForegroundDetector detector = ForegroundDetector.getInstance();
        if (detector == null) {
            return;
        }
        detector.addListener(new ForegroundDetector.Listener() {
            @Override
            public void onBecameForeground() {
                stop = true;
                due = false;
                AndroidUtilities.cancelRunOnUIThread(overdue);
                cancel(JOB_CLEAN);
                try {
                    prefs().edit().putLong(KEY_LAST_OPENED, System.currentTimeMillis()).apply();
                } catch (Throwable e) {
                    FileLog.e(e);
                }
                ChihuahuaBackground.onForeground();
            }

            @Override
            public void onBecameBackground() {
                stop = false;
                postponed = 0;
                ChihuahuaBackground.onBackground();
                schedule(MINUTE);
                if (ChihuahuaConfig.NOTIFICATIONS) {
                    due = true;
                    AndroidUtilities.runOnUIThread(overdue, MINUTE + 30 * SECOND);
                }
                scheduleCheckIn();
            }
        });
    }

    /** An app that notifies is never frozen, so it need not wait if Android puts the job off. */
    private static final Runnable overdue = () -> {
        if (due && !running && !ChihuahuaBackground.visible() && !inUse()) {
            due = false;
            cancel(JOB_CLEAN);
            stop = false;
            start(false, ChihuahuaCleaner::plan);
        }
    };

    /** The next round, if there is one. */
    private static void plan(Result result) {
        if (result.again) {
            later(FRESH_OPENED_MS);
        } else if (ChihuahuaConfig.NOTIFICATIONS || ChihuahuaConfig.keepConnected()) {
            // It keeps running in the background, where new messages and pictures still come in.
            later(6 * HOUR);
        }
    }

    /** An update was installed: clean up what the version before it left, without being opened. */
    static void afterUpdate() {
        // Many of these apps are updated in one go: not all of them at the same moment.
        schedule(2 * MINUTE + new Random().nextInt((int) (18 * MINUTE)));
        scheduleCheckIn();
    }

    private static JobScheduler scheduler() {
        final Context context = ApplicationLoader.applicationContext;
        return context == null ? null : (JobScheduler) context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
    }

    private static JobInfo.Builder job(int id) {
        final Context context = ApplicationLoader.applicationContext;
        return new JobInfo.Builder(id, new ComponentName(context, ChihuahuaCleanJob.class)).setPersisted(true);
    }

    static void schedule(long delay) {
        try {
            final JobScheduler scheduler = scheduler();
            if (scheduler != null) {
                // A job rather than a timer: Android freezes an app soon after it leaves the screen.
                // No deadline: for an app made for Android 15 or later, build() refuses one that is
                // less than an hour after the earliest time.
                scheduler.schedule(job(JOB_CLEAN).setMinimumLatency(delay).build());
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    private static void cancel(int id) {
        try {
            final JobScheduler scheduler = scheduler();
            if (scheduler != null) {
                scheduler.cancel(id);
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    /**
     * An app that stays closed no longer connects, and Telegram logs out a session that has not
     * been used for months. So every ten days an app without notifications looks whether it has
     * been opened in the last thirty, and connects its accounts once if not.
     */
    private static void scheduleCheckIn() {
        if (ChihuahuaConfig.NOTIFICATIONS) {
            return;
        }
        try {
            final JobScheduler scheduler = scheduler();
            if (scheduler != null && scheduler.getPendingJob(JOB_CHECK_IN) == null) {
                scheduler.schedule(job(JOB_CHECK_IN).setPeriodic(10 * DAY).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).build());
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
    }

    // ---- the jobs (main thread, from ChihuahuaCleanJob) -----------------------------------------

    static boolean onStartJob(final ChihuahuaCleanJob service, final JobParameters params) {
        final boolean clean = params.getJobId() == JOB_CLEAN;
        if (clean ? ChihuahuaBackground.visible() || running : !checkInDue()) {
            return false; // leaving the screen plans the next clean-up
        }
        // Android gives this call a few seconds and closes the app if it takes longer; getting a
        // few dozen accounts ready in an app that was not running can. So that comes after it.
        AndroidUtilities.runOnUIThread(() -> {
            ApplicationLoader.postInitApplication();
            if (clean) {
                clean(service, params);
            } else {
                checkIn(service, params);
            }
        });
        return true;
    }

    private static void clean(final ChihuahuaCleanJob service, final JobParameters params) {
        if (ChihuahuaBackground.visible() || running) {
            service.jobFinished(params, false);
            return;
        }
        if (postponed < 12 && inUse()) {
            postponed++;
            service.jobFinished(params, false);
            later(5 * MINUTE);
            return;
        }
        stop = false;
        due = false;
        start(false, result -> {
            service.jobFinished(params, false);
            plan(result);
        });
    }

    /** Android wants the time back: true asks for another turn. */
    static boolean onStopJob(JobParameters params) {
        if (params.getJobId() == JOB_CLEAN) {
            stop = true;
        }
        return !ChihuahuaBackground.visible();
    }

    private static void later(long delay) {
        if (!ChihuahuaBackground.visible()) {
            schedule(delay);
        }
    }

    private static boolean checkInDue() {
        final long now = System.currentTimeMillis();
        final long opened = prefs().getLong(KEY_LAST_OPENED, 0);
        if (ChihuahuaBackground.visible() || opened != 0 && Math.abs(now - opened) < CHECK_IN_AFTER_MS) {
            return false;
        }
        prefs().edit().putLong(KEY_LAST_OPENED, now).apply();
        return opened != 0;
    }

    private static void checkIn(final ChihuahuaCleanJob service, final JobParameters params) {
        for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
            if (UserConfig.getInstance(a).isClientActivated()) {
                final TL_account.updateStatus req = new TL_account.updateStatus();
                req.offline = true;
                ConnectionsManager.getInstance(a).sendRequest(req, (response, error) -> {
                });
            }
        }
        AndroidUtilities.runOnUIThread(() -> service.jobFinished(params, false), 45 * SECOND);
    }

    /** Something would notice: a call, music or a voice message playing, a transfer, joining groups. */
    private static boolean inUse() {
        try {
            if (VoIPService.getSharedInstance() != null) {
                return true;
            }
            final MediaController media = MediaController.getInstance();
            if (media.getPlayingMessageObject() != null && !media.isMessagePaused()) {
                return true;
            }
        } catch (Throwable e) {
            FileLog.e(e);
        }
        return ChihuahuaBackground.working() || ChihuahuaBackground.transferring();
    }

    // ---- the clean-up ---------------------------------------------------------------------------

    /** "Clean up now": files of any age and the saved posts of every account, whatever the app. */
    public static void cleanNow(final Utilities.Callback<Result> done) {
        stop = true;
        if (running) {
            AndroidUtilities.runOnUIThread(() -> cleanNow(done), 300);
            return;
        }
        start(true, done);
    }

    private static void start(final boolean byHand, final Utilities.Callback<Result> done) {
        running = true;
        new Thread(() -> {
            final Result result = new Result();
            try {
                if (!byHand) {
                    Process.setThreadPriority(Process.THREAD_PRIORITY_BACKGROUND);
                }
                clearFiles(result, byHand);
                if (byHand || !ChihuahuaConfig.NOTIFICATIONS) {
                    clearPosts(result, byHand);
                }
                prefs().edit().putLong(KEY_LAST_CLEAN, System.currentTimeMillis()).putLong(KEY_LAST_FREED, result.freed).apply();
            } catch (Throwable e) {
                FileLog.e(e);
            }
            AndroidUtilities.runOnUIThread(() -> {
                running = false;
                if (result.files > 0) {
                    ImageLoader.getInstance().clearMemory();
                }
                done.run(result);
            });
        }, "chihuahua-clean").start();
    }

    /** The folders Telegram downloads into, by FileLoader's numbers; only this app's own. */
    private static SparseArray<File> folders() {
        final SparseArray<File> all = ImageLoader.getInstance().createMediaPaths();
        final SparseArray<File> own = new SparseArray<>();
        final String app = ApplicationLoader.applicationContext.getPackageName();
        for (int i = 0; i < all.size(); i++) {
            final int type = all.keyAt(i);
            final File folder = all.valueAt(i);
            if (folder == null || type == FileLoader.MEDIA_DIR_IMAGE_PUBLIC || type == FileLoader.MEDIA_DIR_VIDEO_PUBLIC) {
                continue; // the public ones are what the gallery shows
            }
            if (folder.getAbsolutePath().contains(app)) { // before Android 11 all Telegram apps shared one
                own.put(type, folder);
            }
        }
        return own;
    }

    private static void clearFiles(Result result, boolean byHand) {
        final HashSet<String> keep = filesToKeep();
        final SparseArray<File> folders = folders();
        for (int i = 0; i < folders.size(); i++) {
            final int type = folders.keyAt(i);
            final boolean opened = !byHand && (type == FileLoader.MEDIA_DIR_VIDEO || type == FileLoader.MEDIA_DIR_DOCUMENT
                    || type == FileLoader.MEDIA_DIR_FILES || type == FileLoader.MEDIA_DIR_AUDIO);
            sweep(folders.valueAt(i), opened, keep, result, byHand);
        }
        final File inside = ApplicationLoader.applicationContext.getCacheDir();
        final File outside = folders.get(FileLoader.MEDIA_DIR_CACHE);
        if (inside != null && (outside == null || !inside.equals(outside))) {
            sweep(inside, false, keep, result, byHand);
        }
        // The index of what was downloaded grows for ever; without the files it has no use.
        for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
            if (UserConfig.getInstance(a).isClientActivated() && new File(accountFolder(a), "file_to_path.db").length() > 2 * 1024 * 1024) {
                FileLoader.getInstance(a).clearFilePaths();
            }
        }
    }

    private static void sweep(File folder, boolean opened, HashSet<String> keep, Result result, boolean byHand) {
        final File[] list = folder == null ? null : folder.listFiles();
        if (list == null) {
            return;
        }
        final boolean sharing = "sharing".equals(folder.getName());
        for (File file : list) {
            if (stop && !byHand) {
                return;
            }
            final String name = file.getName();
            if (file.isDirectory()) {
                if (!"drafts".equals(name)) { // stories that are not posted yet
                    sweep(file, opened, keep, result, byHand);
                }
                continue;
            }
            // .nomedia keeps the gallery out; the rest are the built-in browser's history and a call's state
            if (name.startsWith(".") || name.endsWith(".dat") || name.endsWith(".json")) {
                continue;
            }
            final String path = file.getAbsolutePath();
            if (keep.contains(path) || AutoDeleteMediaTask.usingFilePaths.contains(path)) {
                continue;
            }
            final long age = Math.abs(System.currentTimeMillis() - file.lastModified());
            if (sharing || OWN_FILE.matcher(name).find()) {
                if (age < FRESH_OWN_MS) {
                    continue;
                }
            } else if (ChihuahuaConfig.NOTIFICATIONS && !byHand && SMALL_AVATAR.matcher(name).find()) {
                continue; // a few KB each, and a notification only shows one that is on the phone
            } else if (age < (PART_FILE.matcher(name).find() ? FRESH_PART_MS : opened ? FRESH_OPENED_MS : byHand ? 0 : FRESH_MS)) {
                result.again = true;
                continue;
            }
            final long size = file.length();
            if (file.delete()) {
                result.freed += size;
                result.files++;
            }
        }
    }

    /** Files that are nowhere else, or that Android itself has to find: voice drafts and own sounds. */
    private static HashSet<String> filesToKeep() {
        final HashSet<String> keep = new HashSet<>();
        for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
            if (!UserConfig.getInstance(a).isClientActivated()) {
                continue;
            }
            try {
                // MediaDataController.DraftVoice: "@" + path + "\n" + ...
                final Map<String, ?> drafts = ApplicationLoader.applicationContext.getSharedPreferences("2voicedrafts_" + a, Context.MODE_PRIVATE).getAll();
                for (Object value : drafts.values()) {
                    final String text = value instanceof String ? (String) value : "";
                    if (text.startsWith("@") && text.indexOf('\n') > 1) {
                        keep.add(text.substring(1, text.indexOf('\n')));
                    }
                }
            } catch (Throwable e) {
                FileLog.e(e);
            }
            if (!ChihuahuaConfig.NOTIFICATIONS) {
                continue;
            }
            try {
                final ArrayList<RingtoneDataStore.CachedTone> tones = new ArrayList<>(MediaDataController.getInstance(a).ringtoneDataStore.userRingtones);
                for (RingtoneDataStore.CachedTone tone : tones) {
                    if (tone.localUri != null) {
                        keep.add(tone.localUri);
                    }
                    if (tone.document != null) {
                        keep.add(FileLoader.getInstance(a).getPathToAttach(tone.document).getAbsolutePath());
                    }
                }
            } catch (Throwable e) {
                FileLog.e(e);
            }
        }
        return keep;
    }

    private static void clearPosts(Result result, boolean byHand) throws InterruptedException {
        for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
            if (stop && !byHand) {
                return;
            }
            if (!UserConfig.getInstance(a).isClientActivated()) {
                continue;
            }
            final long before = databaseSize(a);
            final CountDownLatch finished = new CountDownLatch(1);
            MessagesStorage.getInstance(a).chihuahuaTrimGroups(byHand, finished::countDown);
            if (!finished.await(5, TimeUnit.MINUTES)) {
                return;
            }
            result.freed += Math.max(0, before - databaseSize(a));
        }
    }

    /** MessagesStorage.chihuahuaTrimGroups, between two chats. */
    static boolean interrupted(boolean byHand) {
        return stop && !byHand;
    }

    // ---- for the settings page --------------------------------------------------------------------

    private static File accountFolder(int account) {
        final File files = ApplicationLoader.getFilesDirFixed();
        return account == 0 ? files : new File(files, "account" + account);
    }

    private static long databaseSize(int account) {
        final File folder = accountFolder(account);
        return new File(folder, "cache4.db").length() + new File(folder, "cache4.db-wal").length();
    }

    private static long folderSize(File folder) {
        final File[] list = folder == null ? null : folder.listFiles();
        long size = 0;
        if (list != null) {
            for (File file : list) {
                size += file.isDirectory() ? folderSize(file) : file.length();
            }
        }
        return size;
    }

    /** {downloaded media, message databases of all accounts}, in bytes, counted off the main thread. */
    public static void measure(final Utilities.Callback<long[]> done) {
        Utilities.globalQueue.postRunnable(() -> {
            final long[] sizes = new long[2];
            try {
                final SparseArray<File> folders = folders();
                for (int i = 0; i < folders.size(); i++) {
                    sizes[0] += folderSize(folders.valueAt(i));
                }
                final File inside = ApplicationLoader.applicationContext.getCacheDir();
                if (inside != null && !inside.equals(folders.get(FileLoader.MEDIA_DIR_CACHE))) {
                    sizes[0] += folderSize(inside);
                }
                for (int a = 0; a < UserConfig.MAX_ACCOUNT_COUNT; a++) {
                    if (UserConfig.getInstance(a).isClientActivated()) {
                        sizes[1] += databaseSize(a);
                    }
                }
            } catch (Throwable e) {
                FileLog.e(e);
            }
            AndroidUtilities.runOnUIThread(() -> done.run(sizes));
        });
    }

    /** "Last cleaned up 14:05, 212 MB deleted", or "" before the first time. */
    public static String lastClean() {
        try {
            final long at = prefs().getLong(KEY_LAST_CLEAN, 0);
            if (at == 0) {
                return "";
            }
            return "Last cleaned up " + LocaleController.formatDateTime(at / 1000, true) + ", "
                    + AndroidUtilities.formatFileSize(prefs().getLong(KEY_LAST_FREED, 0)) + " deleted.";
        } catch (Throwable e) {
            return "";
        }
    }
}
