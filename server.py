import os,json,time,sqlite3,threading,urllib.request,hmac,re
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
DB=os.getenv('DB_PATH','events.sqlite'); lock=threading.Lock()
def db(): return sqlite3.connect(DB,timeout=10)
with db() as c:c.execute('CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, kind TEXT, source TEXT, seconds INTEGER, created REAL, sent INTEGER DEFAULT 0)')
def worker():
 while True:
  try:
   with db() as c:
    c.execute('DELETE FROM events WHERE created < ?',(time.time()-86400,)); rows=c.execute('SELECT kind,source,count(*),sum(seconds) FROM events WHERE sent=0 GROUP BY kind,source').fetchall(); ids=c.execute('SELECT id FROM events WHERE sent=0').fetchall()
    if rows:
     msg='Статистика лендинга (за интервал)\n'+'\n'.join(f'{k} / {s}: {n}'+(f', суммарно {sec} сек.' if k=='leave' else '') for k,s,n,sec in rows)
     token=os.environ['TELEGRAM_BOT_TOKEN']; payload=json.dumps({'chat_id':os.environ['TELEGRAM_CHAT_ID'],'text':msg}).encode(); req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=payload,headers={'Content-Type':'application/json'}); result=json.load(urllib.request.urlopen(req,timeout=15));
     if result.get('ok'):c.executemany('UPDATE events SET sent=1 WHERE id=?',ids)
  except Exception:pass
  time.sleep(60)
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def reply(self,status):self.send_response(status);self.end_headers()
 def do_GET(self):self.reply(200 if self.path=='/health' else 404)
 def do_POST(self):
  secret=os.getenv('ANALYTICS_SECRET','');
  if self.path!='/event' or not secret or not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+secret):return self.reply(403)
  try:
   size=int(self.headers.get('Content-Length','0')); assert 0<size<=2048
   d=json.loads(self.rfile.read(size)); assert re.fullmatch(r'[0-9a-f-]{36}',d['id']); assert d['type'] in ('visit','click','leave'); assert d['source'] in ('vk','telegram','direct','other'); assert type(d['seconds']) is int and 0<=d['seconds']<=3600
   with lock,db() as c:
    if c.execute('SELECT count(*) FROM events WHERE created>?',(time.time()-60,)).fetchone()[0]>=3000:return self.reply(429)
    c.execute('INSERT OR IGNORE INTO events(id,kind,source,seconds,created) VALUES(?,?,?,?,?)',(d['id'],d['type'],d['source'],d['seconds'],time.time()))
   self.reply(204)
  except Exception:self.reply(400)
if __name__=='__main__':
 threading.Thread(target=worker,daemon=True).start();ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8080'))),Handler).serve_forever()
