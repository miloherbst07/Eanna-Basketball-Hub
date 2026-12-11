# Éanna Hub

The club's own site for results, fixtures, teams and weekly top performers, for every Éanna Basketball team. It works on any phone, and people can add it to their home screen like an app.

**Stage 1 (this version)**
- Public pages: Home (top performers and this week's results), Results by week, all 44 Teams with records and league tables, and a Fixtures calendar with filters and "My competitions" switches.
- **Score-sheets:** coaches type in each player's points with the club code. A moderator checks the sheet, then approves it.
- **Underage rules:** set per age group (hidden, results only, first names, or full names). Players on 0 are never shown at underage, and any player can be hidden in Rosters.
- **Carousel maker:** builds the weekly "Top Performers" Instagram slides (1080 × 1350 PNG) in club branding.
- **Fixtures** come from the DMBB, DLBB and Basketball Ireland sites, refreshed by `tools/update_fixtures.py`.

Not in Stage 1: underage photos, reading score-sheets from photos, news, community, staff rooms, notifications and events. The designs for those are in `design/`.

## Cost
€0. It runs on Firebase's free Spark plan (Firestore and Google sign-in only, no Storage) and free static hosting (GitHub Pages or Netlify).

## Try it now (demo mode)
`js/config.js` has `firebase: null`, so the site runs in **demo mode**. Everything is saved in that browser only.
- Run `python3 -m http.server 8770` in this folder, then open http://localhost:8770
- Admin: More › Admin › Open admin (demo)
- Club code in demo: `EANNA26`

## Go live (about 20 minutes)
1. **Create the Firebase project.** Go to https://console.firebase.google.com, add a project called `eanna-club-hub`, and turn Google Analytics off. Ideally use a club Google account, so the club owns it.
2. **Add a web app.** Click ⚙ › Project settings › Your apps › Web (`</>`). Copy the `firebaseConfig` object into `js/config.js` as `firebase: { … }`.
3. **Turn on Google sign-in.** Build › Authentication › Get started › Sign-in method › Google › Enable.
4. **Create the database.** Build › Firestore Database › Create database. Choose **europe-west2 (London)** or **europe-west1 (Belgium)** and **production mode**.
5. **Add the rules.** Firestore › Rules: paste in all of `firestore.rules`, then Publish.
6. **Add yourself as a moderator.** Firestore › Data:
   - Start a collection called `admins`, with Document ID = your Google email (e.g. `you@gmail.com`) and the field `role: "owner"`. Do the same for your backup admin. After that, add and remove moderators in the site itself (Admin › Moderators) and choose what each one can do.
   - Add a document `private/club` with a field `code: "YOURCODE"`. This is the club code coaches type.
7. **Publish the site.** Drag this folder onto Netlify (like the Milo Motion Images site), or push it to a GitHub repo with Pages turned on.
8. **Allow the site address.** Authentication › Settings › Authorised domains: add the site's address (e.g. `eanna-hub.netlify.app`).

To add more moderators, add another document to `admins` with their Google email as the ID.

## Refreshing fixtures and results
```
python3 tools/update_fixtures.py
```
It reads the public fixtures pages only, one page a second, which takes about 2–3 minutes. Then it writes `data/eanna-fixtures.json`. Re-publish the site afterwards. It won't save anything if it finds fewer than 100 games, which would mean a site changed layout.

Tell DMBB, DLBB and Basketball Ireland that the hub does this weekly.

## Files
| Path | What it is |
|---|---|
| `index.html` | The app shell |
| `css/hub.css` | Club styling (colours from the brand kit) |
| `js/config.js` | Firebase settings, demo club code |
| `js/store.js` | Data layer: demo (browser) or Firebase |
| `js/app.js` | All pages, score-sheets, admin, carousel |
| `data/eanna-fixtures.json` | Fixtures, results, teams, tables |
| `firestore.rules` | Who can read and write what |
| `tools/update_fixtures.py` | Fixtures refresher |
| `design/` | Walkthrough screens and the proposal for later stages |

## Privacy
- No dates of birth, addresses or phone numbers are collected.
- Rosters, the club code and score-sheet photos are moderator-only.
- Public box scores are built at approval time with the underage rules already applied, so hidden names never reach the public side.


## Stage 2 and 3 (December 2026): accounts, news, community, club

The hub is now a full club app. New files: `js/social.js` (sign-up, profiles, parent approval), `js/news.js` (team news),
`js/community.js` (community feed, Ask the moderators, Moderation tab), `js/club.js` (Club tab, notification bell, staff rooms,
events, game days, newsletter, content pack, dashboard) and `sw.js` (install as an app, works offline).

- **Try everything safely:** add `?demo` to the address. Demo data stays in that browser. Sign in as any test email from Join the hub.
- **Security rules:** `firestore.rules` has every rule. It was published in Firebase on 9 Dec 2026; publish again after any change.
- **Roles grid:** new tasks Approve accounts, Moderate posts, Post articles, Events, Club dashboard.
- **Registration list:** Admin › Accounts. Paste "child name, team, parent email" so parents can approve 13–15s on their own.
- **Phone notifications:** in the hub (bell) now; pop-ups while the hub is open once someone allows them. Pushes to closed
  phones need a sender (a small Cloudflare Worker or GitHub Action with a Firebase service account), not built yet.

## Phone notifications (Web Push)

People turn them on from the bell › **Phone notifications** (iPhone: add the hub to the Home Screen first).
Each phone is saved in `pushSubs`. Every 5 minutes `.github/workflows/send-push.yml` runs `tools/send_push.py`, which pushes:
bell notes (replies, approvals), a summary to moderators when something new waits, and new team news / club news,
community posts and events (club news only if the phone has "Club news" on). Under-18s get nothing 22:00–08:00, news waits
till morning for everyone, and children whose parent switched notifications off get none.

It needs two GitHub secrets (Settings › Secrets and variables › Actions):
- `FIREBASE_SERVICE_ACCOUNT`: Firebase console › Project settings › Service accounts › Generate new private key (paste the whole JSON).
- `VAPID_PRIVATE_KEY`: private half of the push key. The public half is `pushKey` in `js/config.js`. New key pair = everyone turns notifications on again.

Test the sender without Firebase: `python3 tools/test_send_push.py`. Dry run against the real data: `python3 tools/send_push.py --dry`.

## Team areas, Watch and Support (2026-12-09)
- **Team area** (`#squad/<team>`, js/teams.js): coaches add training (repeat weekly up to 12 weeks), games appear by themselves; players and parents answer Going / Maybe / Can't (parents answer for a child by first name); coaches see who hasn't answered. Team chat per team (players, parents, coaches; moderators can see it; under-18s post 8am–10pm; report/hide). Firestore: `training`, `avail`, `tchat`.
- **Watch** (`#watch`, js/watch.js): media team, moderators and team coaches post YouTube / Instagram / TikTok / Facebook links; cards show on home and team pages, optional "Presented by" sponsor, tap counter (staff see taps). Firestore `videos`.
- **Support Éanna** (`#support`): shop, tickets, membership (ClubZap links, editable), sponsor enquiry, partner offers with codes. Firestore `offers` (events task or moderators).
- Phone pushes (tools/send_push.py): new training, day-before reminders for people who haven't answered (training and games from data/eanna-fixtures.json), team chat, new videos.

## Waitlist (2026-12-11)

Admin › Accounts › **Waitlist** has an on/off switch (stored in `settings/launch.waitlist`, rules check it on sign-up).
While it's on, every new account starts with `status: 'waitlist'`: they can see everything public but can't post, answer or chat.
For each person the card shows what they claimed (role, age, teams) next to what the club's own lists say:
- coach / manager / committee: ✓ only if their sign-in email is in Admin › Members with that role (the staff list). Typing "Coach" gives no tools.
- 13–15: whether a parent has approved (the parent link works while they wait).
- parents: whether their email is on the registration list.
Tick the right teams and press **Let in**: status becomes active (or still needs a parent for 13–15s), teams are confirmed, and they get a bell note + phone push.
