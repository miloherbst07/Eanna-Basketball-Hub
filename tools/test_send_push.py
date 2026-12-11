"""Checks tools/send_push.py with made-up data (no Firebase, nothing sent).  Run: python3 tools/test_send_push.py"""
import copy, sys, os
from datetime import datetime, timezone
sys.path.insert(0, os.path.dirname(__file__))
import send_push as sp


class FakeStore:
    def __init__(self, data): self.d = copy.deepcopy(data)
    def all(self, c): return [dict(v, id=k) for k, v in self.d.get(c, {}).items()]
    def where(self, c, f, v): return [x for x in self.all(c) if x.get(f) == v]
    def since(self, c, f, lo, hi=None): return [x for x in self.all(c) if (x.get(f) or '') >= lo and (hi is None or (x.get(f) or '') <= hi)]
    def get(self, c, i): v = self.d.get(c, {}).get(i); return dict(v, id=i) if v is not None else None
    def set(self, c, i, v): self.d.setdefault(c, {})[i] = {k: x for k, x in v.items() if k != 'id'}
    def update(self, c, i, v): self.d[c][i].update(v)
    def delete(self, c, i): self.d.get(c, {}).pop(i, None)


class FakeSender:
    def __init__(self, gone=()): self.out, self.gone = [], set(gone)
    def send(self, sub, payload):
        if sub in self.gone: return 'gone'
        self.out.append((sub, payload)); return 'ok'


def sub(uid, email, n, news=True): return {f'{uid}_{n}': {'uid': uid, 'email': email, 'sub': f'S-{uid}-{n}', 'news': news, 'ua': 'iPhone'}}

DAY = datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc)      # 14:00 Dublin
NIGHT = datetime(2026, 12, 9, 23, 30, tzinfo=timezone.utc)   # 23:30 Dublin
T = '2026-12-09T13:00:00.000Z'

base = {
    'pushSubs': {**sub('adult', 'a@x.ie', 1), **sub('adult', 'a@x.ie', 2, news=False), **sub('kid', 'k@x.ie', 1),
                 **sub('teen', 't@x.ie', 1), **sub('mod', 'm@x.ie', 1), **sub('blockedkid', 'b@x.ie', 1)},
    'users': {'adult': {'age': '18+', 'teams': ['U18 Boys'], 'status': 'active'},
              'kid': {'age': '13-15', 'teams': ['U14 Girls'], 'status': 'active'},
              'teen': {'age': '16-17', 'teams': [], 'status': 'active'},
              'mod': {'age': '18+', 'teams': [], 'status': 'active'},
              'blockedkid': {'age': '13-15', 'teams': ['U14 Girls'], 'status': 'active'}},
    'parentReqs': {'kid': {'controls': {'notify': True}}, 'blockedkid': {'controls': {'notify': False}}},
    'members': {'m@x.ie': {'perms': {'moderate': 'all'}}, 'coach@x.ie': {'perms': {'moderate': 'all'}}},
    'admins': {}, 'notes': {}, 'posts': {}, 'cposts': {}, 'events': {}, 'answers': {}, 'inbox': {}, 'reports': {}, 'photoReqs': {},
}

ok = True
def check(name, cond):
    global ok
    print(('PASS ' if cond else 'FAIL ') + name); ok &= bool(cond)

# first run seeds and sends no news
st = FakeStore(base); st.d['posts']['old'] = {'status': 'live', 'feed': 'Whole club', 'text': 'Old news', 'created': T}
st.d['posts']['wait0'] = {'status': 'pending', 'created': T}
s = FakeSender(); sp.run(st, s, now=DAY, log=lambda *a: None)
check('first run sends nothing old', s.out == [])
check('first run saves state', st.get('pushState', 'main') and 'posts/old' in st.d['pushState']['main']['seenNews'])

# second run: notes, moderation, news
st.d['notes'] = {'n1': {'to': 'adult', 'text': 'Your post is live', 'link': '#post/p', 'at': T, 'pushed': False},
                 'n2': {'to': 'blockedkid', 'text': 'x', 'at': T, 'pushed': False},
                 'n3': {'to': 'kid', 'text': 'Your answer is live', 'at': T, 'pushed': False},
                 'n4': {'to': 'adult', 'text': 'already', 'at': T, 'pushed': True}}
st.d['posts']['club'] = {'status': 'live', 'feed': 'Whole club', 'text': 'Big win on Saturday', 'created': T, 'authorUid': 'mod'}
st.d['posts']['team'] = {'status': 'live', 'feed': 'U14 Girls', 'text': 'Training moved', 'created': T}
st.d['cposts']['u18q'] = {'type': 'question', 'board': 'u18', 'title': 'Best shoes?', 'created': T}
st.d['answers']['a1'] = {'status': 'pending', 'created': T}
s = FakeSender(); sp.run(st, s, now=DAY, log=lambda *a: None)
got = lambda who: [p for sb, p in s.out if sb.startswith(f'S-{who}-')]
check('note to adult goes to both phones', len([p for p in got('adult') if p['tag'] == 'n-n1']) == 2)
check('kid gets their note', any(p['tag'] == 'n-n3' for p in got('kid')))
check('blocked kid gets nothing', got('blockedkid') == [])
check('already-pushed note not resent', not any(p['tag'] == 'n-n4' for sb, p in s.out))
check('notes marked pushed', all(n['pushed'] for n in st.d['notes'].values()))
check('moderator told about the new answer (not the old post)', any(p['tag'] == 'mod' and p['body'].startswith('1 new') for p in got('mod')))
check('non-moderators get no moderation push', not any(p['tag'] == 'mod' for p in got('adult') + got('kid')))
check('club post to adult phone with news on only', [sb for sb, p in s.out if p['tag'] == 'posts-club' and sb.startswith('S-adult')] == ['S-adult-1'])
check('author not told about own post', not any(p['tag'] == 'posts-club' for p in got('mod')))
check('team post only to that team', [sb for sb, p in s.out if p['tag'] == 'posts-team'] == ['S-kid-1'])
check('u18 question to under-18s only', sorted(sb for sb, p in s.out if p['tag'] == 'cposts-u18q') == ['S-kid-1', 'S-teen-1'])
check('old club post not re-announced', not any(p['tag'] == 'posts-old' for sb, p in s.out))

# third run: nothing new → nothing sent
s = FakeSender(); sp.run(st, s, now=DAY, log=lambda *a: None)
check('repeat run sends nothing', s.out == [])

# night: adult note goes, kid note waits, news waits
st.d['notes']['n5'] = {'to': 'adult', 'text': 'Reply', 'at': T, 'pushed': False}
st.d['notes']['n6'] = {'to': 'kid', 'text': 'Reply', 'at': T, 'pushed': False}
st.d['events']['e1'] = {'title': 'Club social', 'date': '2026-12-20', 'created': T}
s = FakeSender(); sp.run(st, s, now=NIGHT, log=lambda *a: None)
check('night: adult note sent', any(p['tag'] == 'n-n5' for sb, p in s.out))
check('night: kid note held', not any(p['tag'] == 'n-n6' for sb, p in s.out) and st.d['notes']['n6']['pushed'] is False)
check('night: event held', not any(p['tag'] == 'events-e1' for sb, p in s.out))
s = FakeSender(); sp.run(st, s, now=DAY, log=lambda *a: None)
check('morning: kid note and event go', any(p['tag'] == 'n-n6' for sb, p in s.out) and any(p['tag'] == 'events-e1' for sb, p in s.out))

# expired phone removed
st.d['notes']['n7'] = {'to': 'teen', 'text': 'x', 'at': T, 'pushed': False}
s = FakeSender(gone={'S-teen-1'}); sp.run(st, s, now=DAY, log=lambda *a: None)
check('expired phone deleted', 'teen_1' not in st.d['pushSubs'])

# dry run changes nothing
before = copy.deepcopy(st.d); st.d['notes']['n8'] = {'to': 'adult', 'text': 'x', 'at': T, 'pushed': False}; before = copy.deepcopy(st.d)
sp.run(st, FakeSender(), now=DAY, dry=True, log=lambda *a: None)
check('dry run saves nothing', st.d == before)


# ---- team areas: new training, reminders, team chat
st = FakeStore(base); sp.run(st, FakeSender(), now=DAY, log=lambda *a: None)   # first run
st.d['training'] = {'t1': {'team': 'U14 Girls (1)', 'date': '2026-12-10', 'time': '10:00', 'venue': 'Firhouse', 'created': '2026-12-09T13:30:05.000Z', 'cancelled': False},
                    't2': {'team': 'U14 Girls (1)', 'date': '2026-12-17', 'time': '10:00', 'venue': 'Firhouse', 'created': '2026-12-09T13:30:09.000Z', 'cancelled': False}}
for u in ('kid', 'blockedkid'): st.d['users'][u]['teams'] = ['U14 Girls (1)']
games = [{'b': 'DMBB', 'id': '99', 'team': 'U18 Boys', 'd': '2026-12-10', 'tm': '12:00', 'o': 'Templeogue', 'h': 1}]
st.d['tchat'] = {'c1': {'team': 'U18 Boys', 'uid': 'someone', 'name': 'coach_x', 'text': 'Bus leaves at 11', 'at': '2026-12-09T13:59:00.000Z', 'hidden': False}}
st.d['pushState']['main']['chatAt'] = '2026-12-09T13:00:00.000Z'
s = FakeSender(); sp.run(st, s, now=DAY, log=lambda *a: None, games=games)
check('weekly series is one push to the team', [sb for sb, p in s.out if p['title'] == 'U14 Girls (1): training added'] == ['S-kid-1'])
check('reminder for training tomorrow (kid, not answered)', any(p['tag'] == 'rem-t_t1' for sb, p in s.out if sb == 'S-kid-1'))
check('no reminder for next week', not any(p['tag'] == 'rem-t_t2' for sb, p in s.out))
check('game reminder to the U18 Boys adult', any(p['tag'].startswith('rem-g_DMBB') for sb, p in s.out if sb.startswith('S-adult')))
check('blocked kid still gets nothing', not any(sb.startswith('S-blockedkid') for sb, p in s.out))
check('team chat push to the team', any(p['tag'] == 'chat-U18 Boys' and 'Bus leaves' in p['body'] for sb, p in s.out if sb.startswith('S-adult')))
check('chat not sent to other teams', not any(p['tag'].startswith('chat-') for sb, p in s.out if sb.startswith('S-kid')))
s = FakeSender(); sp.run(st, s, now=DAY, log=lambda *a: None, games=games)
check('reminders and chat not repeated', not any(p['tag'].startswith(('rem-', 'chat-')) for sb, p in s.out))
st.d['training']['t3'] = {'team': 'U14 Girls (1)', 'date': '2026-12-10', 'time': '11:00', 'venue': '', 'created': '2026-12-01T10:00:00.000Z', 'cancelled': False}
st.d['avail'] = {'t_t3_kid': {'item': 't_t3', 'uid': 'kid', 'ans': 'yes', 'team': 'U14 Girls (1)'}}
s = FakeSender(); sp.run(st, s, now=DAY, log=lambda *a: None, games=games)
check('no reminder once answered', not any(p['tag'] == 'rem-t_t3' for sb, p in s.out))

# ---- new club video goes to everyone with club news on
st = FakeStore(base); sp.run(st, FakeSender(), now=DAY, log=lambda *a: None)
st.d['videos'] = {'v1': {'title': 'Highlights v Tralee', 'url': 'https://youtu.be/abcdefghijk', 'team': '', 'created': '2026-12-09T13:58:00.000Z', 'hidden': False, 'taps': 0}}
s = FakeSender(); sp.run(st, s, now=DAY, log=lambda *a: None)
check('new video pushed with a link to Watch', any(p['link'] == '#watch' and 'Tralee' in p['body'] for sb, p in s.out))

# ---- watch mode: live copies (fake listeners) push each note once, and a new note on the next pass
class FakeQuery:
    def __init__(self, db, col, filters=()): self.db, self.col, self.filters = db, col, list(filters)
    def where(self, filter=None):
        return FakeQuery(self.db, self.col, self.filters + [(filter.field_path, filter.op_string, filter.value)])
    def docs(self):
        out = []
        for i, v in self.db.store.d.get(self.col, {}).items():
            okd = True
            for f, op, val in self.filters:
                x = v.get(f)
                okd &= (x == val) if op == '==' else ((x or '') >= val) if op == '>=' else ((x or '') <= val)
            if okd: out.append(FakeDoc(i, v))
        return out
    def on_snapshot(self, cb):
        self.cb = cb; self.db.watchers.append(self); cb(self.docs(), [], None)
        return type('W', (), {'unsubscribe': lambda s: None})()
class FakeDoc:
    def __init__(self, i, v): self.id, self.v = i, v
    def to_dict(self): return dict(self.v)
class FakeDB:
    def __init__(self, store): self.store, self.watchers = store, []
    def collection(self, c): return FakeQuery(self, c)
    def fire(self):
        for w in self.watchers: w.cb(w.docs(), [], None)
class FakeBase(FakeStore):
    def __init__(self, data): super().__init__(data); self.db = FakeDB(self)

fb = FakeBase(base); sp.run(fb, FakeSender(), now=DAY, log=lambda *a: None)       # first run seeds state
live = sp.LiveStore(fb, DAY)
fb.d['notes']['w1'] = {'to': 'adult', 'text': 'Your post is live', 'link': '#club/news', 'at': '2026-12-09T13:59:00.000Z', 'read': False, 'pushed': False}
s = FakeSender(); sp.run(live, s, now=DAY, log=lambda *a: None)
check('watch: note pushed', sum(p['tag'] == 'n-w1' for sb, p in s.out) == 2)
s = FakeSender(); sp.run(live, s, now=DAY, log=lambda *a: None)                     # listener not caught up yet
check('watch: same note never pushed twice', not s.out)
fb.d['notes']['w2'] = {'to': 'kid', 'text': 'Coach replied', 'link': '#notes', 'at': '2026-12-09T13:59:30.000Z', 'read': False, 'pushed': False}
live.dirty.clear(); fb.db.fire()
check('watch: a change wakes the sender', live.dirty.is_set())
s = FakeSender(); sp.run(live, s, now=DAY, log=lambda *a: None)
check('watch: new note pushed on the next pass', [p['tag'] for sb, p in s.out] == ['n-w2'])
n = len(fb.db.watchers); s = FakeSender(); sp.run(live, s, now=DAY, log=lambda *a: None)
check('watch: no new listeners after the first pass', len(fb.db.watchers) == n)

print('ALL PASS' if ok else 'SOME FAILED'); sys.exit(0 if ok else 1)
