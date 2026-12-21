# רכיב שרת: פעולות בגרמין מהאתר. מקבל את הכניסה של המשתמש (JWT), ו-Supabase מוסר את החיבור לגרמין רק לבעליו.
# אין כאן סוד: המפתח הציבורי (anon) זהה לזה שב-index.html. האסימון של גרמין לא מוחזר לדפדפן ולא נרשם בלוג.
import datetime
import json
import re
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler

import requests
from garminconnect import Garmin

SUPABASE_URL = 'https://mrhxhzddibgpfnlwzbiq.supabase.co'
ANON_KEY = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im1yaHhoemRkaWJncGZubHd6YmlxIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTU0NTQwMDEsImV4cCI6MjExMTAzMDAwMX0.GTmXJQaw9NhM5TZ5sn992tR02Xm0pdZurer5VYCLysI'


def rpc(jwt, name, args=None):
    r = requests.post(f'{SUPABASE_URL}/rest/v1/rpc/{name}', json=args or {}, timeout=15,
                      headers={'apikey': ANON_KEY, 'Authorization': 'Bearer ' + jwt, 'Content-Type': 'application/json'})
    return r.status_code, (r.json() if r.content else None)


# ── בניית אימון. הדפדפן שולח שלבים פשוטים; כאן רק בודקים שהם תקינים ומתרגמים למבנה של גרמין.
#    שלב: {"t": warmup|interval|recovery|cooldown, "c": time|distance, "v": שניות/מטרים, "tg": null | {"pace": ["איטי","מהיר"]} | {"hr": [מינ, מקס]}}
#    חזרה: {"repeat": N, "steps": [...]}
STEP_TYPES = {'warmup': 1, 'cooldown': 2, 'interval': 3, 'recovery': 4}
PACE_RE = re.compile(r'^([2-9]):([0-5]\d)$')
SPORT = {'sportTypeId': 1, 'sportTypeKey': 'running'}


def check_steps(steps, depth=0, count=None):
    count = count if count is not None else [0]
    if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
        raise ValueError('steps')
    for x in steps:
        count[0] += 1
        if count[0] > 30 or not isinstance(x, dict):
            raise ValueError('steps')
        if 'repeat' in x:
            if depth or not isinstance(x['repeat'], int) or not 1 <= x['repeat'] <= 20:
                raise ValueError('repeat')
            check_steps(x.get('steps'), 1, count)
            continue
        if x.get('t') not in STEP_TYPES or x.get('c') not in ('time', 'distance'):
            raise ValueError('step')
        v = x.get('v')
        lo, hi = (10, 14400) if x['c'] == 'time' else (100, 42200)
        if not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise ValueError('value')
        tg = x.get('tg')
        if tg is None:
            continue
        if not isinstance(tg, dict) or len(tg) != 1:
            raise ValueError('target')
        if 'pace' in tg:
            if not (isinstance(tg['pace'], list) and len(tg['pace']) == 2 and all(isinstance(q, str) and PACE_RE.match(q) for q in tg['pace'])):
                raise ValueError('pace')
        elif 'hr' in tg:
            if not (isinstance(tg['hr'], list) and len(tg['hr']) == 2 and all(isinstance(q, int) and 60 <= q <= 210 for q in tg['hr']) and tg['hr'][0] < tg['hr'][1]):
                raise ValueError('hr')
        else:
            raise ValueError('target')


def mps(p):
    m, s = p.split(':')
    return round(1000 / (int(m) * 60 + int(s)), 4)


def build(steps, order, rep, child=None):
    out = []
    for x in steps:
        order[0] += 1
        if 'repeat' in x:
            rep[0] += 1
            d = {'type': 'RepeatGroupDTO', 'stepOrder': order[0], 'stepType': {'stepTypeId': 6, 'stepTypeKey': 'repeat'},
                 'numberOfIterations': x['repeat'], 'smartRepeat': False, 'childStepId': rep[0],
                 'endCondition': {'conditionTypeId': 7, 'conditionTypeKey': 'iterations'}, 'endConditionValue': x['repeat']}
            d['workoutSteps'] = build(x['steps'], order, rep, child=d['childStepId'])
        else:
            d = {'type': 'ExecutableStepDTO', 'stepOrder': order[0],
                 'stepType': {'stepTypeId': STEP_TYPES[x['t']], 'stepTypeKey': x['t']},
                 'endCondition': {'conditionTypeId': 2 if x['c'] == 'time' else 3, 'conditionTypeKey': x['c']},
                 'endConditionValue': x['v']}
            tg = x.get('tg')
            if tg and 'pace' in tg:   # targetValueOne = הקצב האיטי
                d['targetType'] = {'workoutTargetTypeId': 6, 'workoutTargetTypeKey': 'pace.zone'}
                d['targetValueOne'], d['targetValueTwo'] = mps(tg['pace'][0]), mps(tg['pace'][1])
            elif tg and 'hr' in tg:
                d['targetType'] = {'workoutTargetTypeId': 4, 'workoutTargetTypeKey': 'heart.rate.zone'}
                d['targetValueOne'], d['targetValueTwo'] = tg['hr'][0], tg['hr'][1]
            else:
                d['targetType'] = {'workoutTargetTypeId': 1, 'workoutTargetTypeKey': 'no.target'}
            if child:
                d['childStepId'] = child
        out.append(d)
    return out


def summarize(steps):
    def pc(v):
        if not v:
            return None
        t = round(1000 / v)
        return f'{t // 60}:{t % 60:02d}'
    out = []
    for x in steps or []:
        if x.get('type') == 'RepeatGroupDTO':
            out.append({'repeat': x.get('numberOfIterations'), 'steps': summarize(x.get('workoutSteps'))})
            continue
        k = (x.get('targetType') or {}).get('workoutTargetTypeKey')
        a, b = x.get('targetValueOne'), x.get('targetValueTwo')
        tg = {'pace': [pc(a), pc(b)]} if k == 'pace.zone' else ({'hr': [a, b]} if k == 'heart.rate.zone' else None)
        out.append({'t': (x.get('stepType') or {}).get('stepTypeKey'), 'c': (x.get('endCondition') or {}).get('conditionTypeKey'),
                    'v': x.get('endConditionValue'), 'tg': tg})
    return out


def create(g, body):
    name, date, steps = body.get('name'), body.get('date'), body.get('steps')
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 40:
        return 400, {'ok': False, 'error': 'bad_name'}
    try:
        day = datetime.date.fromisoformat(date)
    except Exception:
        return 400, {'ok': False, 'error': 'bad_date'}
    today = datetime.datetime.now(ZoneInfo('Asia/Jerusalem')).date()
    if not today - datetime.timedelta(days=1) <= day <= today + datetime.timedelta(days=60):
        return 400, {'ok': False, 'error': 'bad_date'}
    try:
        check_steps(steps)
    except ValueError as e:
        return 400, {'ok': False, 'error': 'bad_steps', 'detail': str(e)}
    name = name.strip()
    existing = [w for w in (g.get_workouts(0, 200) or []) if w.get('workoutName') == name]
    if existing:
        wid, created = existing[0]['workoutId'], False
    else:
        wid = g.upload_workout({'workoutName': name, 'sportType': SPORT, 'workoutSegments': [
            {'segmentOrder': 1, 'sportType': SPORT, 'workoutSteps': build(steps, [0], [0])}]})['workoutId']
        created = True
    before = g.get_scheduled_workouts_by_period(date, date) or []
    others = [((x.get('workout') or {}).get('workoutName')) for x in before if (x.get('workout') or {}).get('workoutId') != wid]
    already = any((x.get('workout') or {}).get('workoutId') == wid for x in before)
    if not already:
        g.schedule_workout(wid, date)
    w = g.get_workout_by_id(wid)
    seg = (w.get('workoutSegments') or [{}])[0]
    return 200, {'ok': True, 'workoutId': wid, 'created': created, 'scheduled': not already, 'date': date,
                 'name': name, 'others': [o for o in others if o], 'steps': summarize(seg.get('workoutSteps'))}


def run(jwt, body):
    action = body.get('action')
    if action not in ('probe', 'create'):
        return 400, {'ok': False, 'error': 'unknown_action'}
    code, old = rpc(jwt, 'garmin_token_get')
    if code != 200 or not isinstance(old, str) or not old:
        return 403, {'ok': False, 'error': 'not_allowed'}
    g = Garmin()
    try:
        g.login(old)
        if action == 'probe':
            status, out = 200, {'ok': True, 'name': g.get_full_name()}
        else:
            status, out = create(g, body)
    except Exception as e:
        out = {'ok': False, 'error': type(e).__name__, 'detail': str(e)[:200]}
        status = 502
    # אם גרמין חידש את האסימון — לשמור, אחרת הסוכן היומי יישבר
    try:
        new = g.client.dumps()
    except Exception:
        new = None
    if new and new != old:
        c, saved = rpc(jwt, 'garmin_token_put', {'new_token': new, 'old_token': old})
        out['token_saved'] = bool(c == 200 and saved)
    return status, out


class handler(BaseHTTPRequestHandler):
    def _send(self, status, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        auth = self.headers.get('Authorization') or ''
        if not auth.startswith('Bearer ') or len(auth) < 40:
            return self._send(401, {'ok': False, 'error': 'no_session'})
        try:
            n = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(min(n, 20000)) or b'{}')
        except Exception:
            return self._send(400, {'ok': False, 'error': 'bad_json'})
        try:
            status, out = run(auth[7:], body)
        except Exception as e:
            status, out = 500, {'ok': False, 'error': type(e).__name__}
        self._send(status, out)

    def do_GET(self):
        self._send(405, {'ok': False, 'error': 'use_post'})
