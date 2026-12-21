# בדיקה זמנית: האם גרמין עונה לפניות משרתי Vercel. בלי אסימון, בלי סוד, בלי כתיבה. למחוק אחרי הבדיקה.
import json
from http.server import BaseHTTPRequestHandler
from curl_cffi import requests

def check(method, url, **kw):
    try:
        r = requests.request(method, url, impersonate='chrome', timeout=20, **kw)
        body = r.text[:2000].lower()
        return {'status': r.status_code, 'challenge': 'just a moment' in body or 'cf-chl' in body}
    except Exception as e:
        return {'error': type(e).__name__}

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        out = {
            'api': check('GET', 'https://connectapi.garmin.com/userprofile-service/socialProfile'),
            'auth': check('POST', 'https://diauth.garmin.com/di-oauth2-service/oauth/token',
                          data={'grant_type': 'refresh_token', 'refresh_token': 'probe', 'client_id': 'probe'}),
        }
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 's-maxage=600')
        self.end_headers()
        self.wfile.write(json.dumps(out).encode())
