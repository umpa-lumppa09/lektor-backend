import os,json,time,sqlite3,threading,urllib.request,hmac,re,logging
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
logging.basicConfig(level=logging.INFO)
DB=os.getenv('DB_PATH','events.sqlite'); lock=threading.Lock(); wake=threading.Event()
def db(): return sqlite3.connect(DB,timeout=10)
with db() as c:c.execute('CREATE TABLE IF NOT EXISTS notifications(id TEXT PRIMARY KEY, payload TEXT, created REAL, sent INTEGER DEFAULT 0)')
def format_message(d):
 a=d['campaign']; title='👋 Страница открыта' if d['type']=='visit' else '🖱 Клик по кнопке Telegram'
 return '\n'.join([title,'','🌐 Сайт: '+os.getenv('SITE_HOST','lektor-frontend.vercel.app'),'📄 Вариант: '+('С UTM' if d['variant']=='utm' else 'Без UTM'),'','📣 Реклама',*[(label+': '+(a.get(key) or '—')) for key,label in [('source','Источник'),('medium','Канал'),('campaign','Кампания'),('content','Объявление'),('term','Ключевое слово')]]])
def worker():
 while True:
  wake.wait(2);wake.clear()
  try:
   with db() as c:
    c.execute('DELETE FROM notifications WHERE created < ?',(time.time()-86400,));rows=c.execute('SELECT id,payload FROM notifications WHERE sent=0 ORDER BY created LIMIT 30').fetchall()
   for eid,payload in rows:
    token=os.environ['TELEGRAM_BOT_TOKEN']; body=json.dumps({'chat_id':os.environ['TELEGRAM_CHAT_ID'],'text':format_message(json.loads(payload)), 'reply_markup':{'inline_keyboard':[[{'text':'🌐 Информация о подключении','callback_data':'geo:'+eid}]]}}).encode();req=urllib.request.Request('https://api.telegram.org/bot'+token+'/sendMessage',data=body,headers={'Content-Type':'application/json'}); 
    with urllib.request.urlopen(req,timeout=15) as r: result=json.load(r)
    if not result.get('ok'):raise RuntimeError('Telegram rejected message')
    with db() as c:c.execute('UPDATE notifications SET sent=1 WHERE id=?',(eid,))
    time.sleep(1.1)
  except Exception as e:
   logging.warning('Notification delivery failed: %s status=%s',type(e).__name__,getattr(e,'code','unknown'));time.sleep(10)
def telegram(method, data):
 req=urllib.request.Request('https://api.telegram.org/bot'+os.environ['TELEGRAM_BOT_TOKEN']+'/'+method,data=json.dumps(data).encode(),headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=35) as r: result=json.load(r)
 if not result.get('ok'):raise RuntimeError('Telegram API rejected request')
 return result['result']
def callbacks():
 offset=0
 while True:
  try:
   for update in telegram('getUpdates',{'offset':offset,'timeout':20,'allowed_updates':['callback_query']}):
    offset=update['update_id']+1
    q=update.get('callback_query',{}); msg=q.get('message',{}); data=q.get('data','')
    if not q.get('id'):continue
    answer='Нет доступа'
    if str(msg.get('chat',{}).get('id'))==os.getenv('TELEGRAM_CHAT_ID') and re.fullmatch(r'geo:[0-9a-f-]{36}',data):
     with db() as c: row=c.execute('SELECT payload FROM notifications WHERE id=? AND created>?',(data[4:],time.time()-86400)).fetchone()
     country=json.loads(row[0]).get('country','') if row else ''
     answer=('Страна подключения (примерно): '+country) if country else 'Страна недоступна или срок хранения истёк.'
    telegram('answerCallbackQuery',{'callback_query_id':q['id'],'text':answer,'show_alert':True})
  except Exception as e:
   logging.warning('Callback polling failed: %s status=%s',type(e).__name__,getattr(e,'code','unknown'));time.sleep(10)
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def reply(self,status):self.send_response(status);self.end_headers()
 def do_GET(self):self.reply(200 if self.path=='/health' else 404)
 def do_POST(self):
  secret=os.getenv('ANALYTICS_SECRET','')
  if self.path!='/event' or not secret or not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+secret):return self.reply(403)
  try:
   size=int(self.headers.get('Content-Length','0'));assert 0<size<=2048
   d=json.loads(self.rfile.read(size));assert re.fullmatch(r'[0-9a-f-]{36}',d['id']);assert d['type'] in ('visit','click');assert d['variant'] in ('utm','base');a=d['campaign'];assert isinstance(a,dict) and set(a)<=set(('source','medium','campaign','content','term'));assert all(isinstance(v,str) and re.fullmatch(r'[a-zA-Z0-9_.-]{0,80}',v) for v in a.values())
   country=d.get('country','');assert isinstance(country,str) and re.fullmatch(r'(?:[A-Z]{2})?',country)
   d={k:d[k] for k in ('id','type','variant','campaign')};d['country']=country
   with lock,db() as c:
    if c.execute('SELECT count(*) FROM notifications WHERE created>?',(time.time()-60,)).fetchone()[0]>=300:return self.reply(429)
    c.execute('INSERT OR IGNORE INTO notifications(id,payload,created) VALUES(?,?,?)',(d['id'],json.dumps(d),time.time()))
   wake.set();self.reply(204)
  except Exception:self.reply(400)
if __name__=='__main__':
 threading.Thread(target=callbacks,daemon=True).start();threading.Thread(target=worker,daemon=True).start();ThreadingHTTPServer(('0.0.0.0',int(os.getenv('PORT','8080'))),Handler).serve_forever()
