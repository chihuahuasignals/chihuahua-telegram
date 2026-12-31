package org.telegram.ui;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;

import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.ChihuahuaKeepAlive;
import org.telegram.messenger.ChihuahuaNotifyBlockers;
import org.telegram.messenger.R;
import org.telegram.ui.ActionBar.ActionBar;
import org.telegram.ui.ActionBar.BackDrawable;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.ActionBar.Theme;
import org.telegram.ui.Components.BulletinFactory;
import org.telegram.ui.Components.LayoutHelper;
import org.telegram.ui.Components.UItem;
import org.telegram.ui.Components.UniversalAdapter;
import org.telegram.ui.Components.UniversalRecyclerView;

import java.util.ArrayList;

/**
 * Settings → Chihuahua → Notification check: every link between Telegram and the notification
 * shade, refreshed every two seconds while the page is open, and first of all the switches that
 * keep notifications from showing (tap one to put it right). When a notification is late, a
 * screenshot of this page says which link broke.
 */
public class ChihuahuaNotifyCheckActivity extends BaseFragment {

    private static final int ID_LINE = 1;
    private static final int ID_SERVICE = 2;
    private static final int ID_TYPE = 3;
    private static final int ID_PERMISSION = 4;
    private static final int ID_CHANNEL = 5;
    private static final int ID_BATTERY = 6;
    private static final int ID_EXACT = 7;
    private static final int ID_WAKE = 8;
    private static final int ID_NEXT = 9;
    private static final int ID_NETWORK = 10;
    private static final int ID_TEST = 11;
    private static final int ID_CHECK = 12;
    private static final int ID_BLOCKER_BASE = 50;
    private static final int ID_ACCOUNT_BASE = 100;

    private UniversalRecyclerView listView;
    private boolean askedPermission;
    private ArrayList<ChihuahuaNotifyBlockers.Blocker> blockers = new ArrayList<>();

    private final Runnable tick = new Runnable() {
        @Override
        public void run() {
            if (listView != null && listView.adapter != null) {
                listView.adapter.update(false);
            }
            AndroidUtilities.runOnUIThread(this, 2000);
        }
    };

    @Override
    public View createView(Context context) {
        actionBar.setBackButtonDrawable(new BackDrawable(false));
        actionBar.setAllowOverlayTitle(true);
        actionBar.setTitle("Notification check");
        actionBar.setActionBarMenuOnItemClick(new ActionBar.ActionBarMenuOnItemClick() {
            @Override
            public void onItemClick(int id) {
                if (id == -1) {
                    finishFragment();
                }
            }
        });

        FrameLayout contentView = new FrameLayout(context);
        contentView.setBackgroundColor(Theme.getColor(Theme.key_windowBackgroundGray, resourceProvider));

        listView = new UniversalRecyclerView(this, this::fillItems, this::onClick, this::onLongClick);
        contentView.addView(listView, LayoutHelper.createFrame(LayoutHelper.MATCH_PARENT, LayoutHelper.MATCH_PARENT, Gravity.FILL));

        return fragmentView = contentView;
    }

    @Override
    public void onResume() {
        super.onResume();
        AndroidUtilities.cancelRunOnUIThread(tick);
        AndroidUtilities.runOnUIThread(tick);
    }

    @Override
    public void onPause() {
        super.onPause();
        AndroidUtilities.cancelRunOnUIThread(tick);
    }

    @Override
    public void onFragmentDestroy() {
        super.onFragmentDestroy();
        AndroidUtilities.cancelRunOnUIThread(tick);
    }

    private static String yes(boolean value) {
        return value ? "yes" : "NO — tap to fix";
    }

    private void fillItems(ArrayList<UItem> items, UniversalAdapter adapter) {
        final Context ctx = getContext() != null ? getContext() : org.telegram.messenger.ApplicationLoader.applicationContext;

        items.add(UItem.asHeader("Right now"));
        final String line = ChihuahuaKeepAlive.statusLine();
        final UItem lineItem = UItem.asButton(ID_LINE, line);
        if (!line.startsWith("Connected")) {
            lineItem.red();
        }
        items.add(lineItem);
        blockers = ChihuahuaNotifyBlockers.find(ctx);
        for (int i = 0; i < blockers.size(); i++) {
            items.add(UItem.asButton(ID_BLOCKER_BASE + i, blockers.get(i).text).red());
        }
        items.add(UItem.asShadow(blockers.isEmpty() ? "Nothing on this phone or in this app blocks them." : "Tap a red line to put it right."));

        items.add(UItem.asHeader("This phone"));
        final boolean running = ChihuahuaKeepAlive.serviceRunning && ChihuahuaKeepAlive.foreground;
        final UItem service = UItem.asButton(ID_SERVICE, "Background service", running ? "running" : "NOT running");
        if (!running) {
            service.red();
        }
        items.add(service);
        items.add(UItem.asButton(ID_TYPE, "Service type Android read", ChihuahuaKeepAlive.foregroundTypeName(ctx)));

        final boolean allowed = ChihuahuaKeepAlive.notificationsAllowed(ctx);
        final UItem permission = UItem.asButton(ID_PERMISSION, "Notifications allowed", yes(allowed));
        if (!allowed) {
            permission.red();
        }
        items.add(permission);

        // Android insists the app keeps a notification while it stays connected, but the user may
        // switch that one category off: the app keeps working, only the line is gone.
        items.add(UItem.asButton(ID_CHANNEL, "Line in the notification bar",
                ChihuahuaKeepAlive.statusChannelOn(ctx) ? "shown" : "hidden"));

        final boolean battery = ChihuahuaKeepAlive.batteryUnrestricted(ctx);
        final UItem batteryItem = UItem.asButton(ID_BATTERY, "Battery unrestricted", yes(battery));
        if (!battery) {
            batteryItem.red();
        }
        items.add(batteryItem);

        if (Build.VERSION.SDK_INT >= 31) {
            final boolean exact = ChihuahuaKeepAlive.exactAlarmsAllowed(ctx);
            final UItem exactItem = UItem.asButton(ID_EXACT, "Exact wake-ups allowed", yes(exact));
            if (!exact) {
                exactItem.red();
            }
            items.add(exactItem);
        }

        if (ChihuahuaNotifyBlockers.doNotDisturb(ctx)) {
            items.add(UItem.asButton(ID_TYPE, "Do Not Disturb", "on: no sound"));
        }

        final long lastWake = ChihuahuaKeepAlive.lastWakeAt;
        items.add(UItem.asButton(ID_WAKE, "Last 3-minute check",
                lastWake == 0 ? "not yet" : ChihuahuaKeepAlive.clock(lastWake) + " · " + ChihuahuaKeepAlive.wakeCount + " so far"));
        final long nextWake = ChihuahuaKeepAlive.nextWakeAt;
        items.add(UItem.asButton(ID_NEXT, "Next check",
                nextWake == 0 ? "not set" : ChihuahuaKeepAlive.clock(nextWake) + (ChihuahuaKeepAlive.nextWakeExact ? "" : " (may run late)")));
        final long netChange = ChihuahuaKeepAlive.lastNetworkChangeAt;
        items.add(UItem.asButton(ID_NETWORK, "Network",
                ChihuahuaKeepAlive.networkName(ctx) + (netChange == 0 ? "" : " · changed " + ChihuahuaKeepAlive.clock(netChange))));
        final String trouble = ChihuahuaKeepAlive.trouble;
        if (trouble != null && !trouble.isEmpty()) {
            items.add(UItem.asShadow("Last problem: " + trouble));
        }

        items.add(UItem.asHeader("Accounts that notify"));
        final ArrayList<Integer> accounts = ChihuahuaKeepAlive.notifyingAccounts();
        final StringBuilder details = new StringBuilder();
        if (accounts.isEmpty()) {
            details.append("No account here has notifications switched on (Settings → Chihuahua → Notifications).");
        }
        for (int a : accounts) {
            final ChihuahuaKeepAlive.PushState s = ChihuahuaKeepAlive.pushState(a);
            final String name = ChihuahuaKeepAlive.accountName(a);
            final UItem row = UItem.asButton(ID_ACCOUNT_BASE + a, name, s.healthy() ? "connected" : "NOT connected");
            if (!s.healthy()) {
                row.red();
            }
            items.add(row);
            if (details.length() > 0) {
                details.append("\n\n");
            }
            details.append(name).append(": ").append(ChihuahuaKeepAlive.accountLine(s));
            final long fetched = ChihuahuaKeepAlive.lastFetchedAt(a);
            details.append("\nMessages last fetched ").append(fetched == 0 ? "not yet" : ChihuahuaKeepAlive.clock(fetched));
            if (s.known) {
                details.append("\nSignal for new messages ").append(s.registered ? "confirmed by Telegram"
                        + (s.sinceRegisteredMs >= 0 ? " " + ChihuahuaKeepAlive.clockAgo(s.sinceRegisteredMs) : "")
                        : "NOT confirmed" + (s.registerError != 0 ? " (error " + s.registerError + ")" : ""));
                details.append(s.sinceNewsMs >= 0 ? ", last one " + ChihuahuaKeepAlive.clockAgo(s.sinceNewsMs) : ", none yet");
            }
            final long posted = ChihuahuaKeepAlive.lastPostedAt(a);
            details.append("\nLast notification shown ").append(posted == 0 ? "not since the app started" : ChihuahuaKeepAlive.clock(posted));
            details.append("\n").append(ChihuahuaNotifyBlockers.chatKinds(a));
            final long stay = ChihuahuaKeepAlive.stayUntil(a);
            if (stay != 0) {
                details.append("\nA message came without its signal, so this account stays fully connected until ").append(ChihuahuaKeepAlive.clockWithDay(stay));
            }
            if (s.known) {
                details.append("\nReconnected ").append(s.drops).append(s.drops == 1 ? " time" : " times");
                final long since = ChihuahuaKeepAlive.serviceSince;
                if (since != 0) {
                    details.append(" since ").append(ChihuahuaKeepAlive.clock(since));
                }
            }
        }
        final int silent = ChihuahuaKeepAlive.silentAccounts();
        if (silent > 0) {
            details.append("\n\n").append(silent).append(silent == 1 ? " account has" : " accounts have")
                    .append(" notifications off and is not kept connected in the background.");
        }
        items.add(UItem.asShadow(details.toString()));

        items.add(UItem.asHeader("Test"));
        items.add(UItem.asButton(ID_TEST, "Send a test notification"));
        items.add(UItem.asButton(ID_CHECK, "Check the connection now"));
        items.add(UItem.asShadow("When a notification is late, take a screenshot of this page before you open any chat, and note when the message was sent and when the phone showed it. To test the whole way through, lock the phone and send this account a message from another account.\n\nDon't want the line in the notification bar? Tap \"Line in the notification bar\" and switch it off. The app keeps working and message notifications still come; this page still shows the connection."));
    }

    private void onClick(UItem item, View view, int position, float x, float y) {
        final Context ctx = getContext();
        if (ctx == null) {
            return;
        }
        if (item.id >= ID_BLOCKER_BASE && item.id < ID_ACCOUNT_BASE) {
            final int index = item.id - ID_BLOCKER_BASE;
            if (index < blockers.size()) {
                final ChihuahuaNotifyBlockers.Blocker blocker = blockers.get(index);
                if (!blocker.onPhone()) {
                    ChihuahuaNotifyBlockers.fix(blocker);
                } else if (blocker.kind == ChihuahuaNotifyBlockers.PHONE) {
                    openNotificationPermission(ctx);
                } else if (getParentActivity() != null) {
                    ChihuahuaNotifyBlockers.openPhoneSettings(getParentActivity(), blocker);
                }
                listView.adapter.update(true);
            }
            return;
        }
        if (item.id == ID_LINE || item.id == ID_CHECK || item.id >= ID_ACCOUNT_BASE) {
            ChihuahuaKeepAlive.checkNow();
            BulletinFactory.of(this).createSimpleBulletin(R.raw.contact_check, "Checking with Telegram…").show();
            return;
        }
        if (item.id == ID_TEST) {
            final boolean sent = ChihuahuaKeepAlive.postTest(ctx);
            BulletinFactory.of(this).createSimpleBulletin(R.raw.contact_check,
                    sent ? "Test notification sent" : "The phone did not let the app post it").show();
            return;
        }
        if (item.id == ID_PERMISSION) {
            openNotificationPermission(ctx);
            return;
        }
        if (item.id == ID_CHANNEL) {
            try {
                if (Build.VERSION.SDK_INT >= 26) {
                    final Intent intent = new Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS);
                    intent.putExtra(Settings.EXTRA_APP_PACKAGE, ctx.getPackageName());
                    intent.putExtra(Settings.EXTRA_CHANNEL_ID, ChihuahuaKeepAlive.CHANNEL_STATUS);
                    ctx.startActivity(intent);
                }
            } catch (Throwable ignore) {
            }
            return;
        }
        if (item.id == ID_BATTERY) {
            try {
                final Intent intent = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS);
                intent.setData(Uri.parse("package:" + ctx.getPackageName()));
                ctx.startActivity(intent);
            } catch (Throwable e) {
                try {
                    ctx.startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
                } catch (Throwable ignore) {
                }
            }
            return;
        }
        if (item.id == ID_EXACT) {
            try {
                if (Build.VERSION.SDK_INT >= 31) {
                    final Intent intent = new Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM);
                    intent.setData(Uri.parse("package:" + ctx.getPackageName()));
                    ctx.startActivity(intent);
                }
            } catch (Throwable ignore) {
            }
        }
    }

    /** Android's own question once; after that (it asks only so often) the app's notification settings. */
    private void openNotificationPermission(Context ctx) {
        try {
            final Activity activity = getParentActivity();
            if (Build.VERSION.SDK_INT >= 33 && !askedPermission && activity != null
                    && ctx.checkSelfPermission("android.permission.POST_NOTIFICATIONS") != PackageManager.PERMISSION_GRANTED) {
                askedPermission = true;
                activity.requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 3807);
                return;
            }
            final Intent intent = new Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS);
            intent.putExtra(Settings.EXTRA_APP_PACKAGE, ctx.getPackageName());
            ctx.startActivity(intent);
        } catch (Throwable ignore) {
        }
    }

    private boolean onLongClick(UItem item, View view, int position, float x, float y) {
        return false;
    }
}
