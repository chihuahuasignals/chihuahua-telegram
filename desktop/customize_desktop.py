#!/usr/bin/env python3
"""
customize_desktop.py — turns a clean Telegram Desktop (tdesktop) checkout into "Chihuahua Telegram".

Run by the GitHub Actions workflow:   python customize_desktop.py <path-to-tdesktop-checkout>

Settings (environment):
  APP_NAME       window/app name, also the data folder %APPDATA%\\<APP_NAME>   (default: Chihuahua 1)
  MAX_ACCOUNTS   accounts the app can hold                                    (default: 32)

api_id / api_hash are passed to CMake by the workflow (TDESKTOP_API_ID / TDESKTOP_API_HASH), not here.
Every edit is anchored on exact upstream text and the script aborts if an anchor is not found
exactly the expected number of times.
"""
import os
import re
import shutil
import sys
import textwrap
import uuid
from pathlib import Path

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else "tdesktop").resolve()
HERE = Path(__file__).resolve().parent
ICONS = HERE.parent / "icons" / "desktop"

APP_NAME = os.environ.get("APP_NAME", "Chihuahua 1").strip()
MAX_ACCOUNTS = int(os.environ.get("MAX_ACCOUNTS", "32"))
APP_FILE = "".join(ch for ch in APP_NAME if ch.isalnum()) or "Chihuahua"
# Stable, unique AppUserModelID / installer id so Windows never confuses this app with the official one.
APP_ID = "{" + str(uuid.uuid5(uuid.NAMESPACE_DNS, "chihuahua-telegram.desktop." + APP_NAME)).upper() + "}"

errors = []

# ---------------------------------------------------------------------------
# Moderation actions, ported from the Android build's chihuahuaWipeEverywhere().
# Three one-click items on a message in a group you moderate. All three delete
# every message AND reaction of the sender across every group you manage and
# report them to Telegram for spam; they differ only in what else they do.
# Written straight into history_view_context_menu.cpp (anonymous namespace) so
# that no CMake source list has to be touched.
# ---------------------------------------------------------------------------
MODERATION_INCLUDES = """#include "api/api_report.h"
#include "api/api_chat_participants.h"
#include "data/data_folder.h"
#include "dialogs/dialogs_indexed_list.h"
#include "dialogs/dialogs_main_list.h"
#include "dialogs/dialogs_row.h"
"""

MODERATION_CODE = """// --- Chihuahua: one-click moderation across every group you manage. ---

enum class ChihuahuaMode {
\tWipe, // Delete every message and reaction, report for spam.
\tMute, // ... and silence them everywhere, without removing them.
\tBan,  // ... and remove them everywhere, unable to rejoin.
};

[[nodiscard]] ChatRestrictionsInfo ChihuahuaMuteRights() {
\tusing Flag = ChatRestriction;
\t// Everything except ViewMessages, so they stay in the group and can read.
\treturn ChatRestrictionsInfo(Flag::SendStickers
\t\t| Flag::SendGifs
\t\t| Flag::SendGames
\t\t| Flag::SendInline
\t\t| Flag::SendPolls
\t\t| Flag::SendPhotos
\t\t| Flag::SendVideos
\t\t| Flag::SendVideoMessages
\t\t| Flag::SendMusic
\t\t| Flag::SendVoiceMessages
\t\t| Flag::SendFiles
\t\t| Flag::SendOther
\t\t| Flag::EmbedLinks
\t\t| Flag::ChangeInfo
\t\t| Flag::AddParticipants
\t\t| Flag::PinMessages
\t\t| Flag::CreateTopics
\t\t| Flag::SendReactions, TimeId(0));
}

[[nodiscard]] UserData *ChihuahuaTarget(HistoryItem *item) {
\tif (!item || item->isService() || item->out()) {
\t\treturn nullptr;
\t}
\tconst auto channel = item->history()->peer->asChannel();
\tif (!channel || !channel->isMegagroup() || !channel->canBanMembers()) {
\t\treturn nullptr;
\t}
\tconst auto user = item->from()->asUser();
\tif (!user || user->isSelf()) {
\t\treturn nullptr;
\t}
\treturn user;
}

[[nodiscard]] std::vector<not_null<ChannelData*>> ChihuahuaManagedGroups(
\t\tnot_null<Main::Session*> session,
\t\tChihuahuaMode mode) {
\tauto result = std::vector<not_null<ChannelData*>>();
\tconst auto add = [&](not_null<Dialogs::IndexedList*> list) {
\t\tfor (const auto &row : list->all()) {
\t\t\tconst auto history = row->history();
\t\t\tif (!history) {
\t\t\t\tcontinue;
\t\t\t}
\t\t\tconst auto channel = history->peer->asChannel();
\t\t\tif (!channel || !channel->isMegagroup()) {
\t\t\t\tcontinue;
\t\t\t}
\t\t\tconst auto allowed = (mode == ChihuahuaMode::Wipe)
\t\t\t\t? (channel->canDeleteMessages() || channel->canBanMembers())
\t\t\t\t: channel->canBanMembers();
\t\t\tif (!allowed) {
\t\t\t\tcontinue;
\t\t\t}
\t\t\t// A dialog is in the main list or in the archive, never both.
\t\t\tresult.push_back(channel);
\t\t}
\t};
\tadd(session->data().chatsList()->indexed());
\tif (const auto folder = session->data().folderLoaded(Data::Folder::kId)) {
\t\tadd(folder->chatsList()->indexed());
\t}
\treturn result;
}

// One group: find the sender's messages there, report them for spam, and only
// once that request has been answered delete everything of theirs (messages
// and reactions) and, for Mute/Ban, restrict or remove them. Mirrors
// chihuahuaWipeInGroup() in the Android build.
void ChihuahuaWipeInGroup(
\t\tnot_null<Main::Session*> session,
\t\tnot_null<ChannelData*> group,
\t\tnot_null<UserData*> user,
\t\tChihuahuaMode mode,
\t\tMsgId knownId) {
\tconst auto wipe = [=] {
\t\tsession->api().deleteAllFromParticipant(group, user);
\t\tsession->api().deleteAllReactionsFromParticipant(
\t\t\tgroup,
\t\t\tuser,
\t\t\tMsgId(),
\t\t\tData::ReactionId());
\t\tif (mode == ChihuahuaMode::Mute) {
\t\t\tApi::ChatParticipants::Restrict(
\t\t\t\tgroup,
\t\t\t\tuser,
\t\t\t\tChatRestrictionsInfo(),
\t\t\t\tChihuahuaMuteRights(),
\t\t\t\tnullptr,
\t\t\t\tnullptr);
\t\t} else if (mode == ChihuahuaMode::Ban) {
\t\t\tsession->api().chatParticipants().kick(
\t\t\t\tgroup,
\t\t\t\tuser,
\t\t\t\tChatRestrictionsInfo());
\t\t}
\t};
\tconst auto report = [=](std::vector<int32> found) {
\t\tif (knownId && !ranges::contains(found, int32(knownId.bare))) {
\t\t\tfound.push_back(int32(knownId.bare));
\t\t}
\t\tif (found.empty()) {
\t\t\twipe();
\t\t\treturn;
\t\t}
\t\tauto ids = QVector<MTPint>();
\t\tids.reserve(found.size());
\t\tfor (const auto id : found) {
\t\t\tids.push_back(MTP_int(id));
\t\t}
\t\tsession->api().request(MTPchannels_ReportSpam(
\t\t\tgroup->inputChannel(),
\t\t\tuser->input(),
\t\t\tMTP_vector<MTPint>(ids)
\t\t)).done([=](const MTPBool &) {
\t\t\twipe();
\t\t}).fail([=](const MTP::Error &) {
\t\t\twipe();
\t\t}).send();
\t};
\tusing Flag = MTPmessages_Search::Flag;
\tsession->api().request(MTPmessages_Search(
\t\tMTP_flags(Flag::f_from_id),
\t\tgroup->input(),
\t\tMTP_string(), // q
\t\tuser->input(), // from_id
\t\tMTPInputPeer(), // saved_peer_id
\t\tMTPVector<MTPReaction>(), // saved_reaction
\t\tMTPint(), // top_msg_id
\t\tMTP_inputMessagesFilterEmpty(),
\t\tMTP_int(0), // min_date
\t\tMTP_int(0), // max_date
\t\tMTP_int(0), // offset_id
\t\tMTP_int(0), // add_offset
\t\tMTP_int(100), // limit
\t\tMTP_int(0), // max_id
\t\tMTP_int(0), // min_id
\t\tMTP_long(0) // hash
\t)).done([=](const MTPmessages_Messages &result) {
\t\tauto found = std::vector<int32>();
\t\tresult.match([&](const MTPDmessages_messagesNotModified &) {
\t\t}, [&](const auto &data) {
\t\t\tfor (const auto &message : data.vmessages().v) {
\t\t\t\tfound.push_back(message.match([](const auto &d) {
\t\t\t\t\treturn d.vid().v;
\t\t\t\t}));
\t\t\t}
\t\t});
\t\treport(std::move(found));
\t}).fail([=](const MTP::Error &) {
\t\treport({});
\t}).send();
}

void ChihuahuaAct(
\t\tnot_null<Window::SessionController*> controller,
\t\tFullMsgId itemId,
\t\tChihuahuaMode mode) {
\tconst auto session = &controller->session();
\tconst auto owner = &session->data();
\tconst auto item = owner->message(itemId);
\tif (!item) {
\t\treturn;
\t}
\tconst auto user = ChihuahuaTarget(item);
\tif (!user) {
\t\treturn;
\t}
\tconst auto groups = ChihuahuaManagedGroups(session, mode);
\tif (groups.empty()) {
\t\treturn;
\t}
\tconst auto count = int(groups.size());
\tconst auto where = (count == 1)
\t\t? u"1 group"_q
\t\t: (QString::number(count) + u" groups"_q);
\tconst auto here = item->history()->peer->asChannel();
\tconst auto knownId = item->id;
\tconst auto run = [=] {
\t\tfor (const auto &group : groups) {
\t\t\tChihuahuaWipeInGroup(
\t\t\t\tsession,
\t\t\t\tgroup,
\t\t\t\tuser,
\t\t\t\tmode,
\t\t\t\t(group.get() == here) ? knownId : MsgId());
\t\t}
\t\tcontroller->showToast((mode == ChihuahuaMode::Ban)
\t\t\t? (u"Banned, wiped and reported in "_q + where + u"."_q)
\t\t\t: (mode == ChihuahuaMode::Mute)
\t\t\t? (u"Muted, wiped and reported in "_q + where + u"."_q)
\t\t\t: (u"Wiped and reported in "_q + where + u"."_q));
\t};
\tif (mode == ChihuahuaMode::Wipe) {
\t\trun(); // no confirmation: it only cleans up
\t\treturn;
\t}
\tconst auto text = ((mode == ChihuahuaMode::Ban)
\t\t? u"Ban %1, delete every message and reaction of theirs, and report them for spam in %2 you manage?"_q
\t\t: u"Mute %1 for good, delete every message and reaction of theirs, and report them for spam in %2 you manage?"_q
\t\t).arg(user->name(), where);
\tconst auto confirm = (mode == ChihuahuaMode::Ban)
\t\t? u"Ban & wipe"_q
\t\t: u"Mute & wipe"_q;
\tcontroller->show(Ui::MakeConfirmBox({
\t\t.text = text,
\t\t.confirmed = [=](Fn<void()> close) {
\t\t\trun();
\t\t\tclose();
\t\t},
\t\t.confirmText = confirm,
\t\t.confirmStyle = &st::attentionBoxButton,
\t}));
}

"""

# The definition lives outside the anonymous namespace so that BOTH context
# menus can call it. There are two: the ListWidget one in this file (Replies,
# Scheduled, Saved) and HistoryInner's own, which is the one the main chat
# window actually uses — patching only the first put these items somewhere
# Sean would never look.
MODERATION_EXPORTED = """void AddChihuahuaModerationActions(
\t\tnot_null<Ui::PopupMenu*> menu,
\t\tnot_null<Window::SessionController*> controller,
\t\tFullMsgId itemId) {
\tconst auto item = controller->session().data().message(itemId);
\tif (!ChihuahuaTarget(item)) {
\t\treturn;
\t}
\tconst auto add = [&](
\t\t\tconst QString &text,
\t\t\tChihuahuaMode mode,
\t\t\tconst style::icon *icon) {
\t\tmenu->addAction(text, crl::guard(controller, [=] {
\t\t\tChihuahuaAct(controller, itemId, mode);
\t\t}), icon);
\t};
\tadd(u"Ban, wipe & report"_q, ChihuahuaMode::Ban, &st::menuIconBlockAttention);
\tadd(u"Mute, wipe & report"_q, ChihuahuaMode::Mute, &st::menuIconMute);
\tadd(u"Wipe & report"_q, ChihuahuaMode::Wipe, &st::menuIconDeleteAttention);
}

"""

INNER_MENU = "Telegram/SourceFiles/history/history_inner_widget.cpp"

INNER_CALL = """\t\t\tHistoryView::AddChihuahuaModerationActions(
\t\t\t\t_menu,
\t\t\t\t_controller,
\t\t\t\titemId);
"""

CONTEXT_MENU = "Telegram/SourceFiles/history/view/history_view_context_menu.cpp"
CONTEXT_MENU_HEADER = "Telegram/SourceFiles/history/view/history_view_context_menu.h"
PROFILE_ACTIONS = "Telegram/SourceFiles/info/profile/info_profile_actions.cpp"


def age_anchor_table():
    """Read the ID -> date anchor table out of the Android build's ChihuahuaConfig.

    Telegram hands out user IDs in increasing order, so a table of known
    (id, date) pairs interpolates to a creation month. Both apps read the same
    table from the same file, so their estimates can never drift apart.
    """
    src = HERE.parent / "patches" / "ChihuahuaConfig.java"
    if not src.exists():
        fail(f"missing {src} — needed for the account-age table")
        return None
    text = src.read_text(encoding="utf-8")
    ids = re.search(r"ID_ANCHORS\s*=\s*\{([^}]*)\}", text)
    days = re.search(r"DAY_ANCHORS\s*=\s*\{([^}]*)\}", text)
    rate = re.search(r"IDS_PER_DAY_RECENT\s*=\s*([0-9.]+)", text)
    if not (ids and days and rate):
        fail("ChihuahuaConfig.java: could not read the account-age anchors")
        return None
    id_values = [v.strip().rstrip("Ll") for v in ids.group(1).split(",") if v.strip()]
    day_values = [v.strip() for v in days.group(1).split(",") if v.strip()]
    if len(id_values) != len(day_values) or len(id_values) < 2:
        fail(f"account-age anchors: {len(id_values)} ids vs {len(day_values)} days")
        return None
    return id_values, day_values, rate.group(1)


# Written to Telegram/SourceFiles/chihuahua_age.h and included by both the
# profile rows and the group-message name badge. A header needs no CMake source
# list change, and one copy means the two cannot disagree.
AGE_HEADER = '''/*
Generated by desktop/customize_desktop.py from patches/ChihuahuaConfig.java.
Do not edit here — edit the anchor table in that file, so the Android and
desktop builds keep estimating account age identically.
*/
#pragma once

#include <QtCore/QDate>
#include <QtCore/QLocale>
#include <QtCore/QString>

namespace Chihuahua {

// Telegram hands out user IDs in increasing order, so a table of known
// (id, date) pairs interpolates to a creation month.
inline constexpr auto kAnchors = %(count)d;
inline constexpr quint64 kIdAnchors[kAnchors] = {
%(ids)s
};
// Days since 1970-01-01, one per entry above.
inline constexpr int kDayAnchors[kAnchors] = {
%(days)s
};
// IDs handed out per day past the last anchor.
inline constexpr auto kIdsPerDayRecent = %(rate)s;
// Accounts younger than this many months are flagged in group chats. Matches
// the Android build's default ("flag new accounts", threshold 3 months).
inline constexpr auto kFlagMonths = 3;

// Days since 1970-01-01 when this account was probably made; -1 when unknown.
[[nodiscard]] inline double CreatedDay(quint64 id) {
\tif (!id) {
\t\treturn -1.;
\t} else if (id <= kIdAnchors[0]) {
\t\treturn double(kDayAnchors[0]);
\t} else if (id >= kIdAnchors[kAnchors - 1]) {
\t\treturn kDayAnchors[kAnchors - 1]
\t\t\t+ (id - kIdAnchors[kAnchors - 1]) / kIdsPerDayRecent;
\t}
\tauto i = 1;
\twhile (id > kIdAnchors[i]) {
\t\t++i;
\t}
\treturn kDayAnchors[i - 1]
\t\t+ double(id - kIdAnchors[i - 1])
\t\t\t* (kDayAnchors[i] - kDayAnchors[i - 1])
\t\t\t/ double(kIdAnchors[i] - kIdAnchors[i - 1]);
}

[[nodiscard]] inline QDate CreatedDate(quint64 id) {
\tconst auto day = CreatedDay(id);
\tif (day < 0.) {
\t\treturn QDate();
\t}
\tconst auto date = QDate(1970, 1, 1).addDays(qint64(day));
\tconst auto today = QDate::currentDate();
\treturn (date > today) ? today : date;
}

// "Nov 2025", "2013 or earlier", or empty when the ID says nothing.
[[nodiscard]] inline QString CreatedEstimate(quint64 id) {
\tif (!id) {
\t\treturn QString();
\t} else if (id <= kIdAnchors[0]) {
\t\treturn QStringLiteral("2013 or earlier");
\t}
\tconst auto date = CreatedDate(id);
\treturn date.isValid()
\t\t? QLocale::c().toString(date, QStringLiteral("MMM yyyy"))
\t\t: QString();
}

[[nodiscard]] inline int AgeMonths(quint64 id) {
\tconst auto date = CreatedDate(id);
\tif (!date.isValid()) {
\t\treturn -1;
\t}
\tconst auto days = date.daysTo(QDate::currentDate());
\treturn (days <= 0) ? 0 : int(days / 30.44);
}

// "new" or "2mo" for accounts under the threshold; empty for everyone else, so
// the badge showing up at all is the warning.
[[nodiscard]] inline QString GroupAgeBadge(quint64 id) {
\tconst auto months = AgeMonths(id);
\tif (months < 0 || months >= kFlagMonths) {
\t\treturn QString();
\t}
\treturn (months < 1)
\t\t? QStringLiteral("new")
\t\t: (QString::number(months) + QStringLiteral("mo"));
}

} // namespace Chihuahua
'''


def write_age_header(id_values, day_values, rate):
    wrap = lambda vals: "\n".join(
        "\t" + line for line in textwrap.wrap(", ".join(vals), width=68))
    path = ROOT / "Telegram" / "SourceFiles" / "chihuahua_age.h"
    path.write_text(AGE_HEADER % {
        "count": len(id_values),
        "ids": wrap(id_values),
        "days": wrap(day_values),
        "rate": rate,
    }, encoding="utf-8")
    print(f"  ok  Telegram/SourceFiles/chihuahua_age.h ({len(id_values)} anchors)")


# Two rows under the phone number: the ID (right-click to copy) and the
# estimated creation month, matching what the Android build shows in profiles.
ACCOUNT_ID_ROWS = """\t\t{
\t\t\tconst auto chihuahuaId = peerToUser(user->id).bare;
\t\t\taddInfoOneLine(
\t\t\t\tu"ID"_q,
\t\t\t\trpl::single(TextWithEntities{ QString::number(chihuahuaId) }),
\t\t\t\tu"Copy ID"_q,
\t\t\t\tst::infoProfileLabeledPadding,
\t\t\t\tst::popupMenuWithIcons);
\t\t\tconst auto chihuahuaCreated = Chihuahua::CreatedEstimate(chihuahuaId);
\t\t\tif (!chihuahuaCreated.isEmpty()) {
\t\t\t\taddInfoOneLine(
\t\t\t\t\tu"Account created"_q,
\t\t\t\t\trpl::single(TextWithEntities{
\t\t\t\t\t\tu"est. "_q + chihuahuaCreated }),
\t\t\t\t\tu"Copy"_q);
\t\t\t}
\t\t}
"""


# The same row in group and channel profiles, above the description, in the
# form bots and the API use so it matches the phone: -100<id> for channels
# and supergroups, -<id> for basic groups.
CHAT_ID_ROW = """\t\t{
\t\t\tconst auto chihuahuaChatId = _peer->isChannel()
\t\t\t\t? (u"-100"_q + QString::number(peerToChannel(_peer->id).bare))
\t\t\t\t: (u"-"_q + QString::number(peerToChat(_peer->id).bare));
\t\t\taddInfoOneLine(
\t\t\t\tu"ID"_q,
\t\t\t\trpl::single(TextWithEntities{ chihuahuaChatId }),
\t\t\t\tu"Copy ID"_q,
\t\t\t\tst::infoProfileLabeledPadding,
\t\t\t\tst::popupMenuWithIcons);
\t\t}
"""


MESSAGE_VIEW = "Telegram/SourceFiles/history/view/history_view_message.cpp"

# The sender's name is built in exactly one place and everything downstream
# measures whatever string it is given, so appending the badge here gets the
# layout for free instead of hand-painting text next to the name.
AGE_BADGE_NAME = """\t\tauto chihuahuaName = from->name();
\t\tif (const auto chihuahuaUser = from->asUser()) {
\t\t\tif (!chihuahuaUser->isBot() && !chihuahuaUser->isSelf()) {
\t\t\t\tconst auto badge = Chihuahua::GroupAgeBadge(
\t\t\t\t\tpeerToUser(chihuahuaUser->id).bare);
\t\t\t\tif (!badge.isEmpty()) {
\t\t\t\t\t// Built from code points, not a literal, so no MSVC
\t\t\t\t\t// source-charset question about the middle dot.
\t\t\t\t\tchihuahuaName += QString(QChar(' '))
\t\t\t\t\t\t+ QChar(0x00B7)
\t\t\t\t\t\t+ QChar(' ')
\t\t\t\t\t\t+ badge;
\t\t\t\t}
\t\t\t}
\t\t}
\t\t_fromName.setText(
\t\t\tst::msgNameStyle,
\t\t\tchihuahuaName,
\t\t\tUi::NameTextOptions());
"""


def patch_age_badge():
    edit(MESSAGE_VIEW, [
        ('#include "history/history.h"\n',
         '#include "history/history.h"\n#include "chihuahua_age.h"\n', 1),
        ('\t\t_fromName.setText(\n'
         '\t\t\tst::msgNameStyle,\n'
         '\t\t\tfrom->name(),\n'
         '\t\t\tUi::NameTextOptions());\n',
         AGE_BADGE_NAME, 1),
    ])


HISTORY_WIDGET = "Telegram/SourceFiles/history/history_widget.cpp"


def patch_scroll_preload():
    """Wheel scrolling through a busy group stalls: Telegram asks for the next 50 messages only
    once you are within 3 screens of the end of what is loaded, so a fast scroll reaches the edge
    of the loaded range and simply stops until the reply arrives — it moves again if you go slowly
    enough for each slice to land. Fetch twice as much, twice as far ahead."""
    edit(HISTORY_WIDGET, [
        ("constexpr auto kMessagesPerPage = 50;\n",
         "constexpr auto kMessagesPerPage = 100; // Chihuahua: was 50. The server caps the slice\n"
         "                                       // it returns, so asking for more is safe.\n", 1),
        ("constexpr auto kPreloadHeightsCount = 3; // when 3 screens to scroll left make a preload request\n",
         "constexpr auto kPreloadHeightsCount = 6; // Chihuahua: was 3 screens; ask earlier so a fast\n"
         "                                         // wheel does not outrun the loading\n", 1),
    ])


CHANNEL_H = "Telegram/SourceFiles/data/data_channel.h"
CHANNEL_CPP = "Telegram/SourceFiles/data/data_channel.cpp"
TOP_BAR_CPP = "Telegram/SourceFiles/history/view/history_view_top_bar_widget.cpp"
STATUS_LABEL = "Telegram/SourceFiles/info/profile/info_profile_status_label.cpp"

ONLINE_CHANNEL_CODE = """void ChannelData::chihuahuaSetOnlineCount(int count) {
\tif (_chihuahuaOnlineCount != count) {
\t\t_chihuahuaOnlineCount = count;
\t\t// Members is the flag the chat's top bar and the profile listen for.
\t\tsession().changes().peerUpdated(this, UpdateFlag::Members);
\t}
}

bool ChannelData::chihuahuaBigGroup() const {
\t// Above this size Telegram Desktop never holds the whole member list, so
\t// counting who is online among the members it happens to have loaded says
\t// nothing and it shows no online figure at all.
\treturn isMegagroup()
\t\t&& (membersCount() > session().serverConfig().chatSizeMax);
}

void ChannelData::chihuahuaRefreshOnlineCount() {
\t// messages.getOnlines is the call the phone makes for a big group's online
\t// figure - channelFull's online_count is not sent at this size. It is in
\t// Telegram Desktop's scheme but never used. One request a minute per group,
\t// wherever it is asked from: the chat's top bar or the profile panel.
\tconst auto now = crl::now();
\tif (_chihuahuaOnlineAsked
\t\t&& (now - _chihuahuaOnlineAsked <= 60 * crl::time(1000))) {
\t\treturn;
\t}
\t_chihuahuaOnlineAsked = now;
\tconst auto channel = this;
\tsession().api().request(MTPmessages_GetOnlines(
\t\tinput()
\t)).done([channel](const MTPchatOnlines &result) {
\t\tchannel->chihuahuaSetOnlineCount(result.data().vonlines().v);
\t}).send();
}

"""

ONLINE_BRANCH = """\t} else if (const auto channel = peer->asChannel()) {
\t\tconst auto chihuahuaBigGroup = channel->chihuahuaBigGroup();
\t\tif (chihuahuaBigGroup) {
\t\t\t// Whatever the count says right now - including 0 before the
\t\t\t// first answer has landed - keep asking, once a minute.
\t\t\tchannel->chihuahuaRefreshOnlineCount();
\t\t}
\t\tif (chihuahuaBigGroup
\t\t\t&& channel->membersCount() > 0
\t\t\t&& channel->chihuahuaOnlineCount() > 0) {
\t\t\t// Chihuahua: a big group's online count, as the phone shows it.
\t\t\t// Telegram Desktop only ever counted online among the last 200
\t\t\t// members it had fetched, so above that size it showed nothing.
\t\t\tauto membersCount = tr::lng_chat_status_members(tr::now, lt_count_decimal, channel->membersCount());
\t\t\tauto onlineCount = tr::lng_chat_status_online(tr::now, lt_count, channel->chihuahuaOnlineCount());
\t\t\ttext = tr::lng_chat_status_members_online(tr::now, lt_members_count, membersCount, lt_online_count, onlineCount);
\t\t} else if (channel->isMegagroup()
\t\t\t&& channel->canViewMembers()
"""

ONLINE_TIMER = """\t} else if (const auto channel = peer->asChannel()) {
\t\t// Chihuahua: a big group's online count only changes when we ask for
\t\t// it, so keep the display ticking while the group is on screen.
\t\tif (channel->chihuahuaBigGroup()) {
\t\t\taccumulate_min(minTimeout, 60 * crl::time(1000));
\t\t}
\t}
\tupdateOnlineDisplayIn(minTimeout);
"""

ONLINE_STATUS_LABEL = """\t\t\t// Chihuahua: the profile panel showed a big group as "N members" and
\t\t\t// nothing more - its _onlineCount is counted from the members the
\t\t\t// list has loaded, a fraction of the group at this size. Take the
\t\t\t// server's figure instead, the same one the chat's top bar shows;
\t\t\t// the answer arrives as a Members update, which refreshes this label.
\t\t\tconst auto chihuahuaBigGroup = channel->chihuahuaBigGroup();
\t\t\tif (chihuahuaBigGroup) {
\t\t\t\tchannel->chihuahuaRefreshOnlineCount();
\t\t\t}
\t\t\tconst auto onlineCount = chihuahuaBigGroup
\t\t\t\t? std::max(_onlineCount, channel->chihuahuaOnlineCount())
\t\t\t\t: _onlineCount;
\t\t\tconst auto fullCount = channel->membersCount();
"""


def patch_online_count():
    """Members and online count for a big group, as on the phone - at the top of the chat and
    on its profile panel. Telegram Desktop works the online figure out itself from the ~200
    members it has loaded, so for any group above that size it shows only the member count.
    The phone asks messages.getOnlines, a one-int call Telegram Desktop has in its scheme but
    never makes; ChannelData makes it here, at most once a minute per group, and both places
    show the answer."""
    edit(CHANNEL_H, [
        ("\tvoid setAdminsCount(int newAdminsCount);\n",
         "\tvoid setAdminsCount(int newAdminsCount);\n"
         "\t// Chihuahua: how many members are online, from the server rather than\n"
         "\t// from the slice of the member list this client happens to hold.\n"
         "\t[[nodiscard]] int chihuahuaOnlineCount() const {\n"
         "\t\treturn _chihuahuaOnlineCount;\n"
         "\t}\n"
         "\tvoid chihuahuaSetOnlineCount(int count);\n"
         "\t[[nodiscard]] bool chihuahuaBigGroup() const;\n"
         "\tvoid chihuahuaRefreshOnlineCount();\n", 1),
        ("\tint _adminsCount = 1;\n",
         "\tint _adminsCount = 1;\n"
         "\tint _chihuahuaOnlineCount = 0;\n"
         "\tcrl::time _chihuahuaOnlineAsked = 0;\n", 1),
    ])
    edit(CHANNEL_CPP, [
        ('#include "main/main_session.h"\n',
         '#include "main/main_session.h"\n#include "mtproto/mtproto_config.h"\n', 1),
        ("void ChannelData::setRestrictedCount(int newRestrictedCount) {\n",
         ONLINE_CHANNEL_CODE + "void ChannelData::setRestrictedCount(int newRestrictedCount) {\n", 1),
        ("\tchannel->setAdminsCount(update.vadmins_count().value_or_empty());\n",
         "\tchannel->setAdminsCount(update.vadmins_count().value_or_empty());\n"
         "\tchannel->chihuahuaSetOnlineCount(update.vonline_count().value_or_empty());\n", 1),
    ])
    edit(TOP_BAR_CPP, [
        ("\t} else if (const auto channel = peer->asChannel()) {\n"
         "\t\tif (channel->isMegagroup()\n"
         "\t\t\t&& channel->canViewMembers()\n",
         ONLINE_BRANCH, 1),
        ("\t} else if (peer->isChannel()) {\n\t}\n\tupdateOnlineDisplayIn(minTimeout);\n",
         ONLINE_TIMER, 1),
    ])
    edit(STATUS_LABEL, [
        ("\t\t\tconst auto onlineCount = _onlineCount;\n"
         "\t\t\tconst auto fullCount = channel->membersCount();\n",
         ONLINE_STATUS_LABEL, 1),
    ])


PEER_MENU = "Telegram/SourceFiles/window/window_peer_menu.cpp"

ADMINS_CODE = """void Filler::addChihuahuaAdmins() {
\t// Chihuahua: the admin list in one click, in any group or channel you are
\t// in. Telegram only offers it inside Manage group, which needs admin rights.
\tconst auto channel = _peer ? _peer->asChannel() : nullptr;
\tif (!channel || channel->isMonoforum()) {
\t\treturn;
\t}
\tconst auto navigation = _controller;
\t_addAction(u"Admins"_q, [=] {
\t\tParticipantsBoxController::Start(
\t\t\tnavigation,
\t\t\tchannel,
\t\t\tParticipantsRole::Admins);
\t}, &st::menuIconAdmin);
}

"""


def patch_admins():
    edit(PEER_MENU, [
        ('\tvoid addManageChat();\n',
         '\tvoid addManageChat();\n\tvoid addChihuahuaAdmins();\n', 1),
        ('void Filler::addBoostChat() {\n', ADMINS_CODE + 'void Filler::addBoostChat() {\n', 1),
        # The profile page's menu...
        ('\taddManageChat();\n\taddSetPersonalChannel();\n',
         '\taddManageChat();\n\taddChihuahuaAdmins();\n\taddSetPersonalChannel();\n', 1),
        # ...and the open chat's own menu, which is where you actually look.
        ('\taddManageChat();\n\taddStoryArchive();\n',
         '\taddManageChat();\n\taddChihuahuaAdmins();\n\taddStoryArchive();\n', 1),
    ])


SETTINGS_MAIN = "Telegram/SourceFiles/settings/sections/settings_main.cpp"

PHONE_COPY_CODE = (
    '\t// Chihuahua: a left click on the number copies it (the right-click menu stays).\n'
    '\tbase::install_event_filter(_phone.data(), [=](not_null<QEvent*> e) {\n'
    '\t\tif (e->type() == QEvent::MouseButtonRelease\n'
    '\t\t\t&& static_cast<QMouseEvent*>(e.get())->button() == Qt::LeftButton) {\n'
    '\t\t\tInfo::Profile::CopyPhoneToClipboard(Info::Profile::PhoneValue(_user));\n'
    '\t\t\t_controller->showToast(tr::lng_collectible_phone_copied(tr::now));\n'
    '\t\t}\n'
    '\t\treturn base::EventFilterResult::Continue;\n'
    '\t});\n'
)


SETTINGS_INFO = "Telegram/SourceFiles/settings/sections/settings_information.cpp"

ACCOUNT_CODE_LABEL = (
    '\t// Chihuahua: the calling code after the name, e.g. "Quah Kee (middle dot) +65".\n'
    '\tconst auto chihuahuaLabel = [=] {\n'
    '\t\tconst auto code = Countries::Instance().validPhoneCode(\n'
    '\t\t\tuser->phone().left(4));\n'
    '\t\treturn code.isEmpty()\n'
    '\t\t\t? user->name()\n'
    '\t\t\t: user->name() + u" \\u00B7 +"_q + code;\n'
    '\t};\n'
    '\tauto text = rpl::single(\n'
    '\t\tchihuahuaLabel()\n'
    '\t) | rpl::then(session->changes().realtimeNameUpdates(\n'
    '\t\tuser\n'
    '\t) | rpl::map([=] {\n'
    '\t\treturn chihuahuaLabel();\n'
    '\t}));\n'
)


def patch_account_codes():
    """Account rows in the main menu and in Settings show the calling code after the name
    ("Quah Kee (middle dot) +65"). The code comes from validPhoneCode() on the number's first digits,
    which works from tdesktop's built-in country table as well as the server's, so it is there
    from the first start. Both lists come from MakeAccountButton(), hence one anchor."""
    edit(SETTINGS_INFO, [
        ('#include "info/profile/info_profile_phone_menu.h"\n',
         '#include "info/profile/info_profile_phone_menu.h"\n#include "countries/countries_instance.h"\n', 1),
        ('\tauto text = rpl::single(\n'
         '\t\tuser->name()\n'
         '\t) | rpl::then(session->changes().realtimeNameUpdates(\n'
         '\t\tuser\n'
         '\t) | rpl::map([=] {\n'
         '\t\treturn user->name();\n'
         '\t}));\n',
         ACCOUNT_CODE_LABEL, 1),
    ])


def patch_phone_copy():
    """Settings cover: a left click on the phone number copies it (same as the phone's
    right-click "Copy Phone Number", which stays) and shows Telegram's own "Phone number copied"
    toast. The phone label is selectable, so a press-and-drag still selects; a plain click copies."""
    edit(SETTINGS_MAIN, [
        ('#include "base/call_delayed.h"\n',
         '#include "base/call_delayed.h"\n#include "base/event_filter.h"\n#include <QtGui/QMouseEvent>\n', 1),
        ('\t_phone->setContextMenuHook(hook);\n',
         '\t_phone->setContextMenuHook(hook);\n' + PHONE_COPY_CODE, 1),
    ])


def patch_account_id():
    table = age_anchor_table()
    if not table:
        return
    write_age_header(*table)
    edit(PROFILE_ACTIONS, [
        ('#include "lang/lang_keys.h"\n',
         '#include "lang/lang_keys.h"\n#include "chihuahua_age.h"\n', 1),
        ('\t\tauto label = user->isBot()\n\t\t\t? tr::lng_info_about_label()\n\t\t\t: tr::lng_info_bio_label();\n',
         ACCOUNT_ID_ROWS
         + '\t\tauto label = user->isBot()\n\t\t\t? tr::lng_info_about_label()\n\t\t\t: tr::lng_info_bio_label();\n', 1),
        ('\t\tconst auto about = addInfoLine(tr::lng_info_about_label(), _topic\n',
         CHAT_ID_ROW
         + '\t\tconst auto about = addInfoLine(tr::lng_info_about_label(), _topic\n', 1),
    ])
    patch_age_badge()
    patch_scroll_preload()
    patch_online_count()


PARTICIPANTS_BOX = "Telegram/SourceFiles/boxes/peers/edit_participants_box.cpp"

# Right-click a member in a group's member list: Mute (or Unmute) next to "Remove from
# group", applied the moment it is clicked - no restrictions box, no confirmation. The same
# rights as the Android build's one-tap mute: they stay in the group and can read, but can
# no longer post, react, pin, invite or edit info, for good. Supergroups only, never admins.
MEMBER_MUTE = """\t// Chihuahua: one click mutes or unmutes - no restrictions box, no confirmation.
\tif (user
\t\t&& channel
\t\t&& channel->isMegagroup()
\t\t&& !channel->isGigagroup()
\t\t&& _additional.canRestrictParticipant(participant)
\t\t&& !_additional.isKicked(participant)
\t\t&& !_additional.isCreator(user)
\t\t&& !_additional.adminRights(user).has_value()) {
\t\tusing Flag = ChatRestriction;
\t\tconst auto chihuahuaOld = _additional.restrictedRights(participant).value_or(
\t\t\tChatRestrictionsInfo());
\t\tconst auto chihuahuaMuted = (chihuahuaOld.flags & Flag::SendOther) != 0;
\t\tconst auto chihuahuaNew = chihuahuaMuted
\t\t\t? ChatRestrictionsInfo()
\t\t\t: ChatRestrictionsInfo(Flag::SendStickers
\t\t\t\t| Flag::SendGifs
\t\t\t\t| Flag::SendGames
\t\t\t\t| Flag::SendInline
\t\t\t\t| Flag::SendPolls
\t\t\t\t| Flag::SendPhotos
\t\t\t\t| Flag::SendVideos
\t\t\t\t| Flag::SendVideoMessages
\t\t\t\t| Flag::SendMusic
\t\t\t\t| Flag::SendVoiceMessages
\t\t\t\t| Flag::SendFiles
\t\t\t\t| Flag::SendOther
\t\t\t\t| Flag::EmbedLinks
\t\t\t\t| Flag::ChangeInfo
\t\t\t\t| Flag::AddParticipants
\t\t\t\t| Flag::PinMessages
\t\t\t\t| Flag::CreateTopics
\t\t\t\t| Flag::SendReactions, TimeId(0));
\t\tconst auto chihuahuaShow = delegate()->peerListUiShow();
\t\tresult->addAction(
\t\t\tchihuahuaMuted ? u"Unmute"_q : u"Mute"_q,
\t\t\tcrl::guard(this, [=, this] {
\t\t\t\tApi::ChatParticipants::Restrict(
\t\t\t\t\tchannel,
\t\t\t\t\tuser,
\t\t\t\t\tchihuahuaOld,
\t\t\t\t\tchihuahuaNew,
\t\t\t\t\tcrl::guard(this, [=, this] {
\t\t\t\t\t\teditRestrictedDone(user, chihuahuaNew);
\t\t\t\t\t\tchihuahuaShow->showToast(user->name()
\t\t\t\t\t\t\t+ (chihuahuaMuted
\t\t\t\t\t\t\t\t? u" can post again"_q
\t\t\t\t\t\t\t\t: u" muted"_q));
\t\t\t\t\t}),
\t\t\t\t\t[=](const QString &error) {
\t\t\t\t\t\tchihuahuaShow->showToast(error);
\t\t\t\t\t});
\t\t\t}),
\t\t\tchihuahuaMuted ? &st::menuIconUnmute : &st::menuIconMute);
\t}
"""


def patch_member_mute():
    anchor = ("\t\t\t\t&st::menuIconPermissions);\n\t\t}\n\t}\n"
              "\tif (user && _additional.canRemoveParticipant(participant)) {\n")
    edit(PARTICIPANTS_BOX, [
        (anchor,
         "\t\t\t\t&st::menuIconPermissions);\n\t\t}\n\t}\n" + MEMBER_MUTE
         + "\tif (user && _additional.canRemoveParticipant(participant)) {\n", 1),
    ])


def patch_moderation():
    edit(CONTEXT_MENU, [
        # Headers the ported code needs that the file does not already pull in.
        ('#include "api/api_report.h"\n', MODERATION_INCLUDES, 1),
        # Helpers, in the file's own anonymous namespace.
        ('void AddReportAction(\n\t\tnot_null<Ui::PopupMenu*> menu,',
         MODERATION_CODE + 'void AddReportAction(\n\t\tnot_null<Ui::PopupMenu*> menu,', 1),
        # The entry point, just outside that namespace so both menus can call it.
        ('} // namespace\n\nstd::optional<QString> CurrentVoiceTimecode(FullMsgId itemId) {',
         '} // namespace\n\n' + MODERATION_EXPORTED
         + 'std::optional<QString> CurrentVoiceTimecode(FullMsgId itemId) {', 1),
        # Menu 1 of 2: the ListWidget menu (Replies, Scheduled, Saved).
        ('\tAddDeleteAction(menu, request, list);\n\tAddDownloadFilesAction(menu, request, list);\n',
         '\tAddDeleteAction(menu, request, list);\n'
         '\tif (request.selectedItems.empty() && request.item) {\n'
         '\t\tAddChihuahuaModerationActions(\n'
         '\t\t\tmenu,\n'
         '\t\t\tlist->controller(),\n'
         '\t\t\trequest.item->fullId());\n'
         '\t}\n'
         '\tAddDownloadFilesAction(menu, request, list);\n', 1),
    ])
    edit(CONTEXT_MENU_HEADER, [
        ('void InsertPollHiddenResultsLabel(not_null<Ui::PopupMenu*> menu);',
         'void AddChihuahuaModerationActions(\n'
         '\tnot_null<Ui::PopupMenu*> menu,\n'
         '\tnot_null<Window::SessionController*> controller,\n'
         '\tFullMsgId itemId);\n\n'
         'void InsertPollHiddenResultsLabel(not_null<Ui::PopupMenu*> menu);', 1),
    ])
    # Menu 2 of 2: HistoryInner's own menu — the main chat window. It has two
    # branches (single message, and album/grouped), each ending with the
    # block-sender item; the items go after both.
    edit(INNER_MENU, [
        ('\t\t\t\t\tblockSenderItem(itemId);\n\t\t\t\t}, &st::menuIconBlock);\n\t\t\t}\n',
         '\t\t\t\t\tblockSenderItem(itemId);\n\t\t\t\t}, &st::menuIconBlock);\n\t\t\t}\n'
         + INNER_CALL, 1),
        ('\t\t\t\t\tblockSenderAsGroup(itemId);\n\t\t\t\t}, &st::menuIconBlock);\n\t\t\t}\n',
         '\t\t\t\t\tblockSenderAsGroup(itemId);\n\t\t\t\t}, &st::menuIconBlock);\n\t\t\t}\n'
         + INNER_CALL, 1),
    ])


MEDIA_AUDIO = "Telegram/SourceFiles/media/audio/media_audio.cpp"


def patch_video_volume():
    """Videos played too softly (Sean, Dec 2026). Two causes in stock tdesktop:
    ComputeVolume() cubes the slider value, so the default 90% plays at 73% and 50% at 12.5%;
    and OpenAL Soft clamps every source to AL_MAX_GAIN, which defaults to 1.0, so nothing can go
    above the file's own level. Videos now use 2 x slider^2: 90% (the default) plays at 1.62x,
    the top of the slider at 2x (+6 dB), about 70% is the old maximum. Video sources get
    AL_MAX_GAIN 4 so the boost is not clamped (voice and music stay at or below 1 anyway), and the
    context turns on OpenAL Soft's output limiter, which it leaves off for float output (the
    usual case on Windows), so a boosted loud video is limited instead of clipping."""
    edit(MEDIA_AUDIO, [
        ('\t\tcase AudioMsgId::Type::Video: return mixer()->getVideoVolume();\n'
         '\t\t}\n\t\treturn 1.;\n\t}();\n\treturn gain * gain * gain;\n}\n',
         '\t\tcase AudioMsgId::Type::Video: return mixer()->getVideoVolume();\n'
         '\t\t}\n\t\treturn 1.;\n\t}();\n'
         '\tif (type == AudioMsgId::Type::Video) {\n'
         '\t\t// Chihuahua: louder videos, up to 2x at the top of the slider.\n'
         '\t\treturn 2. * gain * gain;\n'
         '\t}\n'
         '\treturn gain * gain * gain;\n}\n', 1),
        ('\talSourcef(stream.source, AL_PITCH, 1.f);\n',
         '\talSourcef(stream.source, AL_PITCH, 1.f);\n'
         '\t// Chihuahua: OpenAL Soft clamps the gain to AL_MAX_GAIN (default 1).\n'
         '\talSourcef(stream.source, AL_MAX_GAIN, 4.f);\n', 1),
        ('\tAudioContext = alcCreateContext(AudioDevice, nullptr);\n',
         '\t// Chihuahua: limit, rather than clip, a video boosted past full scale.\n'
         '\tconst ALCint chihuahuaAttributes[] = {\n'
         '\t\t0x199A, // ALC_OUTPUT_LIMITER_SOFT\n'
         '\t\tALC_TRUE,\n'
         '\t\t0,\n'
         '\t};\n'
         '\tAudioContext = alcCreateContext(AudioDevice, chihuahuaAttributes);\n', 1),
    ])


def patch_no_cache():
    """No cache from one run to the next (Sean, Dec 2026: "can all our telegram apps not store any
    cache?"). Stock tdesktop keeps up to 1 GB of images and 1 GB of other media per account, for a
    month; with many accounts that is tens of GB. Both caches are emptied when an account is loaded
    at start (clear() right after open(), as tdesktop itself does on Linux after one old version),
    and while the app runs they hold 100 MB + 100 MB per account, the smallest total its settings
    screen offers. Accounts whose saved limits are Telegram's defaults get the new ones; limits
    changed by hand under Settings -> Manage local storage are kept. The files the user saved are
    in Downloads, which this does not touch."""
    account = "Telegram/SourceFiles/storage/storage_account.cpp"
    edit(account, [
        ("Account::Account(not_null<Main::Account*> owner, const QString &dataName)\n",
         "// Chihuahua: the smallest limits the settings screen offers, instead of 1 GB + 1 GB and a month.\n"
         "constexpr auto kChihuahuaCacheSize = int64(100) * 1024 * 1024;\n"
         "constexpr auto kChihuahuaCacheTime = 7 * 24 * 60 * 60;\n"
         "\n"
         "Account::Account(not_null<Main::Account*> owner, const QString &dataName)\n", 1),
        (", _cacheTotalSizeLimit(Database::Settings().totalSizeLimit)\n"
         ", _cacheBigFileTotalSizeLimit(Database::Settings().totalSizeLimit)\n"
         ", _cacheTotalTimeLimit(Database::Settings().totalTimeLimit)\n"
         ", _cacheBigFileTotalTimeLimit(Database::Settings().totalTimeLimit)\n",
         ", _cacheTotalSizeLimit(kChihuahuaCacheSize)\n"
         ", _cacheBigFileTotalSizeLimit(kChihuahuaCacheSize)\n"
         ", _cacheTotalTimeLimit(kChihuahuaCacheTime)\n"
         ", _cacheBigFileTotalTimeLimit(kChihuahuaCacheTime)\n", 1),
        ("\t_cacheTotalSizeLimit = Database::Settings().totalSizeLimit;\n"
         "\t_cacheTotalTimeLimit = Database::Settings().totalTimeLimit;\n"
         "\t_cacheBigFileTotalSizeLimit = Database::Settings().totalSizeLimit;\n"
         "\t_cacheBigFileTotalTimeLimit = Database::Settings().totalTimeLimit;\n",
         "\t_cacheTotalSizeLimit = kChihuahuaCacheSize;\n"
         "\t_cacheTotalTimeLimit = kChihuahuaCacheTime;\n"
         "\t_cacheBigFileTotalSizeLimit = kChihuahuaCacheSize;\n"
         "\t_cacheBigFileTotalTimeLimit = kChihuahuaCacheTime;\n", 1),
        ("\t\tconst auto &normal = Database::Settings();\n"
         "\t\tAssert(_cacheTotalSizeLimit > normal.maxDataSize);\n",
         "\t\tconst auto &normal = Database::Settings();\n"
         "\t\tif (_cacheTotalSizeLimit == normal.totalSizeLimit\n"
         "\t\t\t&& _cacheTotalTimeLimit == normal.totalTimeLimit\n"
         "\t\t\t&& _cacheBigFileTotalSizeLimit == normal.totalSizeLimit\n"
         "\t\t\t&& _cacheBigFileTotalTimeLimit == normal.totalTimeLimit) {\n"
         "\t\t\t// Chihuahua: saved as Telegram's defaults, never changed by hand.\n"
         "\t\t\t_cacheTotalSizeLimit = _cacheBigFileTotalSizeLimit = kChihuahuaCacheSize;\n"
         "\t\t\t_cacheTotalTimeLimit = _cacheBigFileTotalTimeLimit = kChihuahuaCacheTime;\n"
         "\t\t}\n"
         "\t\tAssert(_cacheTotalSizeLimit > normal.maxDataSize);\n", 1),
    ])
    edit("Telegram/SourceFiles/data/data_session.cpp", [
        ("\t_cache->open(_session->local().cacheKey());\n"
         "\t_bigFileCache->open(_session->local().cacheBigFileKey());\n",
         "\t_cache->open(_session->local().cacheKey());\n"
         "\t_bigFileCache->open(_session->local().cacheBigFileKey());\n"
         "\t// Chihuahua: every run starts with an empty cache.\n"
         "\t_cache->clear();\n"
         "\t_bigFileCache->clear();\n", 1),
    ])


def fail(msg):
    errors.append(msg)
    print(f"  !! {msg}")


def edit(relpath, replacements):
    path = ROOT / relpath
    if not path.exists():
        fail(f"missing file {relpath}")
        return
    text = path.read_text(encoding="utf-8")
    for old, new, expected in replacements:
        n = text.count(old)
        if n != expected:
            fail(f"{relpath}: anchor found {n}x, expected {expected}x: {old.strip()[:70]!r}")
            continue
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    print(f"  ok  {relpath}")


def main():
    if not (ROOT / "Telegram" / "CMakeLists.txt").exists():
        sys.exit(f"tdesktop checkout not found at {ROOT}")
    if not (2 <= MAX_ACCOUNTS <= 256):
        sys.exit("MAX_ACCOUNTS must be between 2 and 256")
    if not ICONS.is_dir():
        sys.exit(f"desktop icons missing at {ICONS}")
    print(f"Customizing Telegram Desktop at {ROOT}: name={APP_NAME!r} file={APP_FILE} accounts={MAX_ACCOUNTS} id={APP_ID}")

    # --- account limit (both constants; maxAccounts() = min(premium + kMaxAccounts, kPremiumMaxAccounts))
    edit("Telegram/SourceFiles/main/main_domain.h", [
        ("\tstatic constexpr auto kMaxAccounts = 3;\n\tstatic constexpr auto kPremiumMaxAccounts = 6;\n",
         f"\tstatic constexpr auto kMaxAccounts = {MAX_ACCOUNTS};\n\tstatic constexpr auto kPremiumMaxAccounts = {MAX_ACCOUNTS};\n", 1),
    ])
    # --- identity: name (also the %APPDATA% folder), exe/file name, Windows app id
    edit("Telegram/SourceFiles/core/version.h", [
        ('constexpr auto AppId = "{53F49750-6209-4FBF-9CA8-7A333C87D1ED}"_cs;',
         f'constexpr auto AppId = "{APP_ID}"_cs;', 1),
        ('constexpr auto AppName = "Telegram Desktop"_cs;', f'constexpr auto AppName = "{APP_NAME}"_cs;', 1),
        ('constexpr auto AppFile = "Telegram"_cs;', f'constexpr auto AppFile = "{APP_FILE}"_cs;', 1),
    ])
    # --- exe metadata (what Windows shows in Properties / Task Manager)
    edit("Telegram/Resources/winrc/Telegram.rc", [
        ('VALUE "CompanyName", "Telegram FZ-LLC"', f'VALUE "CompanyName", "{APP_NAME} (unofficial build)"', 1),
        ('VALUE "FileDescription", "Telegram Desktop"', f'VALUE "FileDescription", "{APP_NAME}"', 1),
        ('VALUE "ProductName", "Telegram Desktop"', f'VALUE "ProductName", "{APP_NAME}"', 1),
    ])
    # --- window title
    for rel in ("Telegram/SourceFiles/window/main_window.cpp",
                "Telegram/SourceFiles/window/window_saved_windows.cpp",
                "Telegram/SourceFiles/window/window_restore_shell.cpp"):
        edit(rel, [('u"Telegram"_q', f'u"{APP_NAME}"_q', 1)])
    # --- moderation actions (Ban/Mute/Wipe + report, across every group you manage)
    patch_moderation()
    # --- one-click Mute / Unmute next to Remove from group in member lists
    patch_member_mute()
    # --- account ID + estimated creation month in user profiles
    patch_account_id()
    # --- "Admins" in a group or channel menu, without needing admin rights
    patch_admins()
    # --- Settings cover: click the phone number to copy it
    patch_phone_copy()
    # --- main menu / Settings account rows: "+65" after the name
    patch_account_codes()
    # --- louder videos (up to 2x), limited instead of clipped
    patch_video_volume()
    # --- no cache from one run to the next, 200 MB per account while running
    patch_no_cache()
    # --- icons
    art = ROOT / "Telegram" / "Resources" / "art"
    copied = 0
    for f in ICONS.iterdir():
        if f.suffix in (".png", ".ico") and f.name != "preview.png":
            target = art / f.name
            if target.exists():
                shutil.copy(f, target)
                copied += 1
            else:
                print(f"  --  no upstream file for {f.name}, skipped")
    print(f"  ok  {copied} icon files replaced")

    if errors:
        print(f"\n{len(errors)} problem(s) — tdesktop no longer matches the anchors above.")
        sys.exit(1)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(f"### Desktop customization applied\n- Name: **{APP_NAME}**\n- Max accounts: **{MAX_ACCOUNTS}**\n- AppId: `{APP_ID}`\n")
    print("\nAll desktop customizations applied.")


if __name__ == "__main__":
    main()
