#!/usr/bin/env python3
"""Éanna Hub phone notifications sender.

Runs on GitHub Actions (.github/workflows/send-push.yml) in watch mode: one job stays on for about
5h40m and sends within seconds, then starts the next one. It reads Firestore with the
project's service account and sends Web Push messages to every phone that turned notifications on
(pushSubs). Free: GitHub Actions on a public repo + the browsers' own push services.

What gets pushed
  1. Notes (the bell): replies, approvals, mutes... notes with pushed == false. Under-18s get them
     from 08:00 to 22:00 (Dublin) only; the rest wait till morning.
  2. Moderation: when something new is waiting (posts, answers, inbox, reports, photos, parent
     checks), moderators get one summary push.
  3. News: new live posts for your teams (always), club-wide posts, community posts and events (if
     the phone has "Club news" on). Never between 22:00 and 08:00: those wait till morning.
Children whose parent switched notifications off get nothing.

Secrets (GitHub › Settings › Secrets and variables › Actions)
  FIREBASE_SERVICE_ACCOUNT  the service account JSON for eanna-basketball-hub
  VAPID_PRIVATE_KEY         private half of the push key (public half is pushKey in js/config.js)

Run locally:  python3 tools/send_push.py --dry      (prints, sends nothing, saves nothing)
Watch mode:   python3 tools/send_push.py --watch 340  (stays on for 340 minutes and sends within seconds:
              it keeps live copies of what it needs, so a pass costs no database reads; the workflow
              then starts the next watch itself. The 5-minute timer is only a backup.)
"""
import json, os, re, sys, threading, time
from urllib.parse import quote
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    DUBLIN = ZoneInfo('Europe/Dublin')
except Exception:  # pragma: no cover
    DUBLIN = timezone.utc

SITE = 'https://miloherbst07.github.io/Eanna-Basketball-Hub/'
U18 = ('13-15', '16-17')
NEWS_DAYS = 3          # only look at news from the last 3 days
NOTE_DAYS = 2          # older unsent notes are marked done without a push
MAX_NEWS_EACH = 3      # more than this in one run → one summary push instead
CLUB_FEEDS = ('Whole club', 'Club', '')


def local_dt(d, t):
    """'2026-12-12', '15:10' (Dublin time) → aware datetime; None if unreadable."""
    try:
        m = re.match(r'(\d{1,2})[:.](\d{2})', t or '')
        hh, mm = (int(m.group(1)), int(m.group(2))) if m else (12, 0)
        y, mo, da = (int(x) for x in d.split('-'))
        return datetime(y, mo, da, hh, mm, tzinfo=DUBLIN)
    except Exception:
        return None


def game_key(g):
    return f"{g.get('b')}:{g.get('id') or (str(g.get('team')) + '|' + str(g.get('d') or '') + '|' + str(g.get('o')))}"


def js_safe(k):
    """The hub's safe(): encodeURIComponent with dots escaped too."""
    return quote(k, safe="-_.!~*'()").replace('.', '%2E')


def iso(dt):
    return dt.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')


def short(t, n=110):
    t = ' '.join(str(t or '').split())
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


class FirestoreStore:
    def __init__(self, sa_json):
        import firebase_admin
        from firebase_admin import credentials, firestore
        info = json.loads(sa_json)
        firebase_admin.initialize_app(credentials.Certificate(info))
        self.db = firestore.client()

    def all(self, col):
        return [dict(d.to_dict() or {}, id=d.id) for d in self.db.collection(col).stream()]

    def where(self, col, field, val):
        from google.cloud.firestore_v1.base_query import FieldFilter
        q = self.db.collection(col).where(filter=FieldFilter(field, '==', val))
        return [dict(d.to_dict() or {}, id=d.id) for d in q.stream()]

    def since(self, col, field, lo, hi=None):
        # only the documents with field >= lo (and <= hi): keeps every run to a handful of reads
        from google.cloud.firestore_v1.base_query import FieldFilter
        q = self.db.collection(col).where(filter=FieldFilter(field, '>=', lo))
        if hi is not None:
            q = q.where(filter=FieldFilter(field, '<=', hi))
        return [dict(d.to_dict() or {}, id=d.id) for d in q.stream()]

    def get(self, col, id):
        d = self.db.collection(col).document(id).get()
        return dict(d.to_dict() or {}, id=d.id) if d.exists else None

    def set(self, col, id, data):
        self.db.collection(col).document(id).set(data)

    def update(self, col, id, data):
        self.db.collection(col).document(id).update(data)

    def delete(self, col, id):
        self.db.collection(col).document(id).delete()


class WebPushSender:
    def __init__(self, private_key):
        self.key = private_key

    def send(self, sub_json, payload):
        """Returns 'ok', 'gone' (subscription expired: delete it) or 'error'."""
        from pywebpush import webpush, WebPushException
        try:
            webpush(subscription_info=json.loads(sub_json), data=json.dumps(payload), ttl=86400,
                    vapid_private_key=self.key, vapid_claims={'sub': 'https://miloherbst07.github.io'})
            return 'ok'
        except WebPushException as e:
            code = getattr(e.response, 'status_code', None)
            print('  push failed', code, str(e)[:120])
            return 'gone' if code in (404, 410) else 'error'
        except Exception as e:  # bad subscription JSON etc.
            print('  push failed', str(e)[:120])
            return 'error'


def run(store, sender, now=None, dry=False, log=print, games=None):
    now = now or datetime.now(timezone.utc)
    hour = now.astimezone(DUBLIN).hour
    quiet = hour >= 22 or hour < 8
    state = store.get('pushState', 'main')
    first = state is None
    state = state or {}
    sent = {'notes': 0, 'mod': 0, 'news': 0, 'remind': 0, 'chat': 0, 'gone': 0}

    subs = store.all('pushSubs')
    by_uid, by_email = {}, {}
    for s in subs:
        by_uid.setdefault(s.get('uid'), []).append(s)
        by_email.setdefault((s.get('email') or '').lower(), []).append(s)
    users = {}
    for uid in by_uid:
        u = store.get('users', uid) if uid else None
        if u:
            users[uid] = u
    blocked = set()
    for uid, u in users.items():
        if u.get('status') in ('frozen', 'pending-parent'):
            blocked.add(uid)
        elif u.get('age') == '13-15':
            pr = store.get('parentReqs', uid)
            if pr and (pr.get('controls') or {}).get('notify') is False:
                blocked.add(uid)
    is_u18 = lambda uid: (users.get(uid) or {}).get('age') in U18

    def push(targets, payload):
        n = 0
        for s in targets:
            if dry:
                log(f"  → {s.get('ua', '?')} of {s.get('uid')}: {payload['title']} · {payload['body']}")
                n += 1
                continue
            r = sender.send(s.get('sub'), payload)
            if r == 'ok':
                n += 1
            elif r == 'gone':
                store.delete('pushSubs', s['id'])
                sent['gone'] += 1
        return n

    # 1. notes
    old = iso(now - timedelta(days=NOTE_DAYS))
    for n in store.where('notes', 'pushed', False):
        to = n.get('to')
        if (n.get('at') or '') < old or n.get('read'):
            if not dry: store.update('notes', n['id'], {'pushed': True})
            continue
        if to in blocked:
            if not dry: store.update('notes', n['id'], {'pushed': True})
            continue
        if quiet and is_u18(to):
            continue  # waits till 08:00
        if by_uid.get(to):
            log(f"note {n['id']} → {to}")
            if push(by_uid[to], {'title': 'Éanna Hub', 'body': short(n.get('text'), 160), 'link': n.get('link') or '#notes', 'tag': 'n-' + n['id']}):
                sent['notes'] += 1
        if not dry: store.update('notes', n['id'], {'pushed': True})

    # 2. moderation queue
    waiting = {}
    for col, field, val, kind in (('posts', 'status', 'pending', 'mod'), ('answers', 'status', 'pending', 'mod'),
                                  ('inbox', 'status', 'sent', 'mod'), ('reports', 'status', 'open', 'mod'),
                                  ('parentReqs', 'status', 'check', 'acc')):
        for d in store.where(col, field, val):
            waiting[f'{col}/{d["id"]}'] = kind
    for d in store.all('photoReqs'):
        waiting[f'photoReqs/{d["id"]}'] = 'acc'
    seen_mod = set(state.get('seenMod', []))
    new = [k for k in waiting if k not in seen_mod]
    if new and not first:
        members = store.all('members')
        legacy = {a['id'].lower() for a in store.all('admins') if a.get('role') == 'owner'}
        for m in members:
            email = m['id'].lower()
            owner = m.get('owner') is True or email in legacy
            perms = m.get('perms') or {}
            mod = owner or perms.get('moderate') == 'all'
            acc = owner or mod or perms.get('accounts') in ('all', 'teams')
            mine = [k for k in new if (waiting[k] == 'mod' and mod) or (waiting[k] == 'acc' and acc)]
            if not mine or not by_email.get(email):
                continue
            body = (f'{len(mine)} new things are waiting for a check' if len(mine) > 1 else '1 new thing is waiting for a check') + \
                   f' · {len(waiting)} in the queue'
            log(f'moderation → {email}: {len(mine)} new')
            sent['mod'] += push(by_email[email], {'title': 'Moderation', 'body': body, 'link': '#admin/moderation', 'tag': 'mod'})
    state['seenMod'] = sorted(waiting)

    # 3. news
    since = iso(now - timedelta(days=NEWS_DAYS))
    items = []
    for p in store.since('posts', 'created', since):
        if p.get('status') == 'live':
            club = p.get('feed') in CLUB_FEEDS
            items.append({'key': 'posts/' + p['id'], 'by': p.get('authorUid'), 'team': None if club else p.get('feed'),
                          'board': 'both', 'title': 'Club news' if club else f"{p.get('feed')} news",
                          'body': short(p.get('text')), 'link': '#post/' + p['id']})
    for c in store.since('cposts', 'created', since):
        if True:
            t = {'question': 'New question', 'article': 'New article', 'update': 'Hub update', 'poll': 'New poll'}.get(c.get('type'), 'Community')
            items.append({'key': 'cposts/' + c['id'], 'by': c.get('authorUid'), 'team': None, 'board': c.get('board') or 'both',
                          'title': t, 'body': short(c.get('title') or c.get('body')), 'link': '#q/' + c['id']})
    for e in store.since('events', 'created', since):
        if True:
            items.append({'key': 'events/' + e['id'], 'by': None, 'team': None, 'board': 'both', 'title': 'New event',
                          'body': short(' · '.join(x for x in (e.get('title'), e.get('date'), e.get('venue')) if x)), 'link': '#event/' + e['id']})
    series = {}
    for t in store.since('training', 'created', since):
        if not t.get('cancelled'):
            series.setdefault((t.get('team'), (t.get('created') or '')[:16]), []).append(t)
    for (team, _), ts in series.items():
        ts.sort(key=lambda x: x.get('date') or '')
        t0 = ts[0]
        when = datetime.strptime(t0['date'], '%Y-%m-%d').strftime('%a %-d %b')
        body = f"{when} at {t0.get('time') or 'TBC'}" + (f" · {t0.get('venue')}" if t0.get('venue') else '') + (f' · weekly for {len(ts)} weeks' if len(ts) > 1 else '')
        items.append({'key': 'training/' + t0['id'], 'by': None, 'team': team, 'board': 'both', 'title': f'{team}: training added',
                      'body': short(body + '. Are you going?'), 'link': '#squad/' + quote(team)})
    for v in store.since('videos', 'created', since):
        if not v.get('hidden'):
            items.append({'key': 'videos/' + v['id'], 'by': None, 'team': v.get('team') or None, 'board': 'both',
                          'title': ('🎬 New video' + (f" · {v.get('team')}" if v.get('team') else '')), 'body': short(v.get('title') or ''), 'link': '#watch'})
    seen_news = set(state.get('seenNews', []))
    fresh = [i for i in items if i['key'] not in seen_news]
    if first:
        seen_news |= {i['key'] for i in items}  # first run: don't announce what's already there
    elif fresh and not quiet:
        for uid, mysubs in by_uid.items():
            if uid in blocked or uid not in users:
                continue
            u = users[uid]
            teams = set(u.get('teams') or [])
            u18 = is_u18(uid)
            mine = []
            for i in fresh:
                if i['by'] == uid:
                    continue
                if i['board'] == 'u18' and not u18 or i['board'] == 'adults' and u18:
                    continue
                if i['team']:
                    if i['team'] in teams:
                        mine.append((i, mysubs))
                else:
                    news_subs = [s for s in mysubs if s.get('news') is not False]
                    if news_subs:
                        mine.append((i, news_subs))
            if not mine:
                continue
            if len(mine) > MAX_NEWS_EACH:
                targets = {s['id']: s for _, ss in mine for s in ss}.values()
                log(f'news summary → {uid}: {len(mine)}')
                sent['news'] += push(list(targets), {'title': 'Éanna Hub', 'body': f'{len(mine)} new posts and events in the club', 'link': '#club', 'tag': 'news'})
            else:
                for i, ss in mine:
                    log(f"news {i['key']} → {uid}")
                    sent['news'] += push(ss, {'title': i['title'], 'body': i['body'], 'link': i['link'], 'tag': i['key'].replace('/', '-')})
        seen_news |= {i['key'] for i in fresh}
    keep = {i['key'] for i in items}
    state['seenNews'] = sorted(k for k in seen_news if k in keep)
    state['at'] = iso(now)

    # 4. reminders: training or a game in the next 2-26 hours, team members who haven't answered
    reminded = set(state.get('reminded', []))
    window = []
    today = now.astimezone(DUBLIN).date()
    for t in store.since('training', 'date', today.isoformat(), (today + timedelta(days=2)).isoformat()):
        if t.get('cancelled') or not t.get('date'):
            continue
        at = local_dt(t['date'], t.get('time'))
        if at:
            window.append(('t_' + t['id'], t.get('team'), at, 'Training', t.get('venue') or ''))
    for g in games or []:
        if g.get('d') and not isinstance(g.get('us'), (int, float)):
            at = local_dt(g['d'], g.get('tm'))
            if at:
                window.append(('g_' + js_safe(game_key(g)), g.get('team'), at, ('vs ' if g.get('h') else '@ ') + str(g.get('o') or ''), ''))
    soon = [w for w in window if timedelta(hours=2) <= (w[2] - now) <= timedelta(hours=26)]
    if not quiet and not first:
        for item, team, at, what, venue in soon:
            answered = {a.get('uid') for a in store.where('avail', 'item', item)}
            for uid, mysubs in by_uid.items():
                u = users.get(uid)
                k = item + '|' + str(uid)
                if not u or uid in blocked or team not in (u.get('teams') or []) or uid in answered or k in reminded:
                    continue
                if re.search(r'coach|manager', u.get('role') or '', re.I):
                    continue
                day = 'today' if at.date() == now.astimezone(DUBLIN).date() else 'tomorrow'
                log(f'reminder {item} → {uid}')
                if push(mysubs, {'title': f'{team}: {what} {day}', 'body': f"{at.strftime('%H:%M')}{' · ' + venue if venue else ''}. Are you going? Tap to answer.", 'link': '#squad/' + quote(team), 'tag': 'rem-' + item}):
                    sent['remind'] += 1
                reminded.add(k)
    in_window = {w[0] for w in soon}
    state['reminded'] = sorted(k for k in reminded if k.split('|')[0] in in_window)

    # 5. team chat: new messages since the last run, one push per team per person
    chat_at = state.get('chatAt') or iso(now)
    fresh_chat = [m for m in store.since('tchat', 'at', chat_at) if (m.get('at') or '') > chat_at and not m.get('hidden')]
    if fresh_chat and not first:
        by_team = {}
        for m in sorted(fresh_chat, key=lambda m: m.get('at') or ''):
            by_team.setdefault(m.get('team'), []).append(m)
        for team, ms in by_team.items():
            for uid, mysubs in by_uid.items():
                u = users.get(uid)
                if not u or uid in blocked or team not in (u.get('teams') or []):
                    continue
                if quiet and is_u18(uid):
                    continue
                others = [m for m in ms if m.get('uid') != uid]
                if not others:
                    continue
                last = others[-1]
                body = f"{last.get('name')}: {short(last.get('text'), 120)}" if len(others) == 1 else f"{len(others)} new messages · {last.get('name')}: {short(last.get('text'), 80)}"
                sent['chat'] += push(mysubs, {'title': f'{team} chat', 'body': body, 'link': '#squad/' + quote(team) + '/chat', 'tag': 'chat-' + team})
    state['chatAt'] = max([chat_at] + [m.get('at') or '' for m in fresh_chat])

    if not dry:
        store.set('pushState', 'main', state)
    log(f"done: {sent['notes']} notes, {sent['mod']} moderation, {sent['news']} news, {sent['remind']} reminders, {sent['chat']} chat pushes, {sent['gone']} expired phones removed"
        + (' (quiet hours)' if quiet else '') + (' (first run: nothing old announced)' if first else ''))
    return sent


class LiveStore:
    """Same calls as FirestoreStore, answered from live copies (Firestore listeners) kept in memory.
    The first call for a list starts a listener; after that a pass reads nothing, and any change
    to a watched list sets `dirty` so the next pass runs within seconds."""
    LIVE_ALL = ('pushSubs', 'photoReqs', 'members', 'admins')
    LIVE_GET = ('users', 'parentReqs', 'pushState')
    QUIET = ('pushState',)            # our own writes: don't wake ourselves up

    def __init__(self, base, start):
        self.base, self.db = base, base.db
        self.cache, self.lock = {}, threading.Lock()
        self.dirty = threading.Event()
        self.watches = []
        self.start = start

    def _listen(self, key, query, name):
        ready = threading.Event()
        def cb(docs, changes, read_time):
            with self.lock:
                self.cache[key] = {d.id: dict(d.to_dict() or {}, id=d.id) for d in docs}
            if name not in self.QUIET:
                self.dirty.set()
            ready.set()
        self.watches.append(query.on_snapshot(cb))
        if not ready.wait(60):
            raise RuntimeError('listener did not start: ' + str(key))

    def _rows(self, key, query, name):
        if key not in self.cache:
            self._listen(key, query, name)
        with self.lock:
            return list(self.cache[key].values())

    def all(self, col):
        if col not in self.LIVE_ALL:
            return self.base.all(col)
        return self._rows(('all', col), self.db.collection(col), col)

    def where(self, col, field, val):
        from google.cloud.firestore_v1.base_query import FieldFilter
        q = self.db.collection(col).where(filter=FieldFilter(field, '==', val))
        return self._rows(('where', col, field, json.dumps(val)), q, col)

    def since(self, col, field, lo, hi=None):
        # one listener per list, from a little before the watch began; filtered here
        from google.cloud.firestore_v1.base_query import FieldFilter
        if field == 'date':
            floor = (self.start - timedelta(days=1)).date().isoformat()
        else:
            floor = iso(self.start - timedelta(days=NEWS_DAYS + 1))
        if lo < floor:
            return self.base.since(col, field, lo, hi)
        q = self.db.collection(col).where(filter=FieldFilter(field, '>=', floor))
        rows = self._rows(('since', col, field, floor), q, col)
        return [r for r in rows if (r.get(field) or '') >= lo and (hi is None or (r.get(field) or '') <= hi)]

    def get(self, col, id):
        if col not in self.LIVE_GET:
            return self.base.get(col, id)
        rows = self._rows(('all', col), self.db.collection(col), col)
        for r in rows:
            if r['id'] == id:
                return r
        return None

    def _patch(self, col, id, data, replace=False, gone=False):
        # keep our own copies right at once, so the next pass never repeats what this one did
        with self.lock:
            for key, docs in self.cache.items():
                if key[1] != col:
                    continue
                if gone:
                    docs.pop(id, None)
                    continue
                if id in docs or (key[0] == 'all' and replace):
                    doc = dict(data, id=id) if replace else dict(docs.get(id, {}), **data)
                    if key[0] == 'where' and doc.get(key[2]) != json.loads(key[3]):
                        docs.pop(id, None)
                    else:
                        docs[id] = doc

    def set(self, col, id, data): self.base.set(col, id, data); self._patch(col, id, data, replace=True)
    def update(self, col, id, data): self.base.update(col, id, data); self._patch(col, id, data)
    def delete(self, col, id): self.base.delete(col, id); self._patch(col, id, None, gone=True)

    def close(self):
        for w in self.watches:
            try: w.unsubscribe()
            except Exception: pass


def watch(base, sender, minutes, games=None, every=600, gap=5):
    """Run a pass whenever something changes (at most every `gap` seconds) and at least every
    `every` seconds (reminders, the 08:00 end of quiet hours), until `minutes` are up."""
    start = datetime.now(timezone.utc)
    end = time.time() + minutes * 60
    live, last = None, 0
    print(f'watching for {minutes} minutes')
    while time.time() < end:
        try:
            if live is None:
                live = LiveStore(base, start)
                live.dirty.set()
            live.dirty.wait(timeout=max(1, min(every - (time.time() - last), end - time.time())))
            if time.time() - last < gap:
                time.sleep(gap - (time.time() - last))
            if live.dirty.is_set() or time.time() - last >= every:
                live.dirty.clear()
                last = time.time()
                run(live, sender, games=games, log=lambda m: None if m.startswith('done: 0 notes, 0 moderation, 0 news, 0 reminders, 0 chat pushes, 0 expired') else print(f'{datetime.now(DUBLIN):%H:%M:%S} {m}', flush=True))
        except Exception as e:
            print('watch error, restarting listeners:', str(e)[:200])
            if live: live.close()
            live = None
            time.sleep(20)
    if live: live.close()
    print('watch finished')
    open('watch-done', 'w').write(iso(datetime.now(timezone.utc)))   # the workflow only starts the next watch after a full one


def main():
    dry = '--dry' in sys.argv
    sa = os.environ.get('FIREBASE_SERVICE_ACCOUNT')
    key = os.environ.get('VAPID_PRIVATE_KEY')
    if not sa:
        print('FIREBASE_SERVICE_ACCOUNT secret is missing: add it in GitHub › Settings › Secrets › Actions. Nothing sent.')
        return 0
    if not key and not dry:
        print('VAPID_PRIVATE_KEY secret is missing. Nothing sent.')
        return 0
    games = []
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'eanna-fixtures.json'), encoding='utf-8') as f:
            games = json.load(f).get('games', [])
    except Exception as e:
        print('fixtures not read:', e)
    if '--watch' in sys.argv and not dry:
        i = sys.argv.index('--watch')
        minutes = float(sys.argv[i + 1]) if len(sys.argv) > i + 1 else 340
        watch(FirestoreStore(sa), WebPushSender(key), minutes, games=games)
        return 0
    run(FirestoreStore(sa), WebPushSender(key), dry=dry, games=games)
    return 0


if __name__ == '__main__':
    sys.exit(main())
