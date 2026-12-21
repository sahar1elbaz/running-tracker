# רכיב שרת: פעולות בגרמין מהאתר. מקבל את הכניסה של המשתמש (JWT), ו-Supabase מוסר את החיבור לגרמין רק לבעליו.
# אין כאן סוד: המפתח הציבורי (anon) זהה לזה שב-index.html. האסימון של גרמין לא מוחזר לדפדפן ולא נרשם בלוג.
import json
from http.server import BaseHTTPRequestHandler

import requests
from garminconnect import Garmin

SUPABASE_URL = 'https://mrhxhzddibgpfnlwzbiq.supabase.co'
ANON_KEY = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im1yaHhoemRkaWJncGZubHd6YmlxIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTU0NTQwMDEsImV4cCI6MjExMTAzMDAwMX0.GTmXJQaw9NhM5TZ5sn992tR02Xm0pdZurer5VYCLysI'


def rpc(jwt, name, args=None):
    r = requests.post(f'{SUPABASE_URL}/rest/v1/rpc/{name}', json=args or {}, timeout=15,
                      headers={'apikey': ANON_KEY, 'Authorization': 'Bearer ' + jwt, 'Content-Type': 'application/json'})
    return r.status_code, (r.json() if r.content else None)


def run(jwt, body):
    action = body.get('action')
    if action != 'probe':
        return 400, {'ok': False, 'error': 'unknown_action'}
    code, old = rpc(jwt, 'garmin_token_get')
    if code != 200 or not isinstance(old, str) or not old:
        return 403, {'ok': False, 'error': 'not_allowed'}
    g = Garmin()
    try:
        g.login(old)
        out = {'ok': True, 'name': g.get_full_name()}
        status = 200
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
