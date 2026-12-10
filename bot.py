import os, sqlite3, time, random, json, io, logging
from contextlib import contextmanager
from urllib.request import urlopen
from urllib.parse import quote
from PIL import Image, ImageDraw, ImageFont, ImageOps

URL=os.getenv('MNFL_SITE_URL','').rstrip('/')
DB=os.getenv('CARDS_DB_PATH','mnfl_cards.sqlite3')
ADMINS={int(x) for x in os.getenv('ADMIN_IDS','').split(',') if x.strip()}
TIERS=[('Бронзовая',50,59,45,'#bc8966'),('Серебряная',60,69,35,'#b9c5d6'),('Золотая',70,79,15,'#e7bd56'),('Эпическая',80,89,4,'#a875ff'),('Легендарная',90,100,1,'#ff746f')]
@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row
    try:
        with c: yield c
    finally:c.close()
def init():
    with db() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS users(uid INTEGER PRIMARY KEY,name TEXT,last_open INTEGER DEFAULT 0,points INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS collection(uid INTEGER,pid TEXT,snapshot TEXT,qty INTEGER NOT NULL,PRIMARY KEY(uid,pid));''')
def fetch():
    if not URL.startswith(('https://','http://')):raise ValueError('Укажите MNFL_SITE_URL')
    with urlopen(URL+'/api/mnfl/cards',timeout=12) as r: data=json.loads(r.read(4_000_000))
    if not isinstance(data,list):raise ValueError('Некорректный ответ сайта')
    return [p for p in data if isinstance(p,dict) and {'id','name','position','rating','club_id','club_name'}<=p.keys() and isinstance(p['rating'],int) and 50<=p['rating']<=100]
def tier(p):return next(t for t in TIERS if t[1]<=p['rating']<=t[2])
def choose(players):
    groups=[(t,[p for p in players if tier(p)==t]) for t in TIERS]; groups=[g for g in groups if g[1]]
    if not groups:raise ValueError('В лиге пока нет футболистов.')
    return random.choice(random.choices(groups,weights=[g[0][3] for g in groups],k=1)[0][1])
def register(uid,name):
    with db() as c:c.execute('INSERT INTO users(uid,name) VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET name=excluded.name',(uid,name))
def open_pack(uid,players,now=None):
    now=int(time.time()) if now is None else now
    with db() as c:
        c.execute('BEGIN IMMEDIATE'); u=c.execute('SELECT * FROM users WHERE uid=?',(uid,)).fetchone()
        if u is None:raise ValueError('Нажмите /start')
        left=3600-(now-u['last_open']) if u['last_open'] else 0
        if left>0:return None,left,0
        p=choose(players); points=TIERS.index(tier(p))*10+10
        c.execute('UPDATE users SET last_open=?,points=points+? WHERE uid=?',(now,points,uid))
        c.execute('INSERT INTO collection VALUES(?,?,?,1) ON CONFLICT(uid,pid) DO UPDATE SET qty=qty+1,snapshot=excluded.snapshot',(uid,str(p['id']),json.dumps(p,ensure_ascii=False)))
        return p,0,points
def font(size,bold=False):
    for path in ['/usr/share/fonts/truetype/dejavu/DejaVuSans'+('-Bold' if bold else '')+'.ttf','/usr/share/fonts/truetype/liberation2/LiberationSans-'+('Bold' if bold else 'Regular')+'.ttf','DejaVuSans'+('-Bold' if bold else '')+'.ttf']:
        try:return ImageFont.truetype(path,size)
        except OSError:pass
    return ImageFont.load_default(size=size)
def media(kind,ident):
    try:
        with urlopen(URL+'/media/'+kind+'?id='+quote(str(ident),safe=''),timeout=5) as r: raw=r.read(5*1024*1024+1)
        if len(raw)>5*1024*1024:return None
        im=Image.open(io.BytesIO(raw)); im.thumbnail((1200,1200));return im.convert('RGBA')
    except Exception:return None
def render(p,photo=None,logo=None):
    t=tier(p); color=t[4]; im=Image.new('RGB',(720,900),'#101019'); d=ImageDraw.Draw(im)
    shape=[(72,100),(360,42),(648,100),(648,735),(360,858),(72,735)]
    d.polygon(shape,fill='#211b30',outline=color,width=5)
    d.line([(95,115),(360,62),(625,115)],fill=color,width=2)
    d.text((360,105),'MNFL  CARDS',font=font(25,True),anchor='mm',fill=color)
    d.text((120,160),str(p['rating']),font=font(100,True),fill='white');d.text((128,275),str(p['position'])[:12],font=font(31,True),fill=color)
    if photo:
        portrait=ImageOps.contain(photo,(355,400)); im.paste(portrait,(420-portrait.width//2,205+(400-portrait.height)//2),portrait)
    else:
        d.ellipse((355,230,525,400),fill='#393344');d.rounded_rectangle((295,395,585,600),radius=100,fill='#393344')
    if logo:
        logo=ImageOps.contain(logo,(90,90));im.paste(logo,(130,350),logo)
    d.rectangle((95,615,625,716),fill='#14121d'); name=str(p['name']); size=58
    while size>16 and d.textlength(name,font=font(size,True))>510:size-=2
    d.text((360,665),name,font=font(size,True),anchor='mm',fill='white')
    club=str(p['club_name']);size=30
    while size>14 and d.textlength(club,font=font(size))>480:size-=2
    d.text((360,741),club,font=font(size),anchor='mm',fill='#ddd7e5');d.text((360,785),t[0].upper(),font=font(22,True),anchor='mm',fill=color)
    out=io.BytesIO();im.save(out,'PNG');out.seek(0);out.name='card.png';return out

def main():
    import asyncio
    from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K
    from telegram.ext import Application,CommandHandler,CallbackQueryHandler
    token=os.environ['CARDS_BOT_TOKEN'];init()
    def menu(uid):
        rows=[[B('Открыть пак',callback_data='pack')],[B('Коллекция',callback_data='col:0'),B('Моя статистика',callback_data='stats')],[B('Топ',callback_data='top'),B('Информация',callback_data='info')]]
        if uid in ADMINS:rows.append([B('Админ-панель',callback_data='admin')])
        return K(rows)
    async def start(u,ctx):
        a=u.effective_user;register(a.id,a.full_name);await u.effective_message.reply_text('MNFL Cards\nСобирай футболистов лиги.',reply_markup=menu(a.id))
    async def callback(u,ctx):
        q=u.callback_query;await q.answer();a=u.effective_user;uid=a.id;register(uid,a.full_name);action=q.data
        async def say(t,k=None):await q.message.reply_text(t,reply_markup=k or menu(uid))
        try:
            if action=='pack':
                players=await asyncio.to_thread(fetch);p,left,points=open_pack(uid,players)
                if not p:return await say(f'Следующий пак через {(left+59)//60} мин.')
                def picture():return render(p,media('player',p['id']),media('club',p['club_id']))
                await q.message.reply_photo(await asyncio.to_thread(picture),caption=f"{p['name']} · {p['rating']}\n{p['club_name']} · {p['position']}\n{tier(p)[0]}\n+{points} очков\nСледующий пак через час.",reply_markup=menu(uid))
            elif action.startswith('col:'):
                page=max(0,int(action.split(':')[1]));
                with db() as c: rows=c.execute('SELECT * FROM collection WHERE uid=? ORDER BY pid',(uid,)).fetchall()
                if not rows:return await say('Коллекция пока пуста.')
                live={str(p['id']):p for p in await asyncio.to_thread(fetch)};page=min(page,len(rows)-1);r=rows[page];p=live.get(r['pid'],json.loads(r['snapshot']));nav=[]
                if page:nav.append(B('‹',callback_data=f'col:{page-1}'))
                if page+1<len(rows):nav.append(B('›',callback_data=f'col:{page+1}'))
                def picture():return render(p,media('player',p['id']),media('club',p['club_id']))
                await q.message.reply_photo(await asyncio.to_thread(picture),caption=f'{page+1}/{len(rows)} · Экземпляров: {r["qty"]}'+ ('\nАрхивная карточка' if r['pid'] not in live else ''),reply_markup=K(([nav] if nav else [])+[[B('Меню',callback_data='home')]]))
            elif action=='stats':
                with db() as c:
                    r=c.execute('SELECT COUNT(*),COALESCE(SUM(qty),0) FROM collection WHERE uid=?',(uid,)).fetchone();p=c.execute('SELECT points FROM users WHERE uid=?',(uid,)).fetchone()[0]
                await say(f'Уникальных карточек: {r[0]}\nВсего карточек: {r[1]}\nОчки: {p}')
            elif action=='top':
                with db() as c:r=c.execute('SELECT name,points FROM users ORDER BY points DESC,uid LIMIT 10').fetchall()
                await say('Топ коллекционеров\n\n'+'\n'.join(f'{i}. {x[0]} — {x[1]}' for i,x in enumerate(r,1)))
            elif action=='info':await say('Один бесплатный пак в час. Редкость зависит от OVR. Если редкость отсутствует в лиге, её шанс распределяется между доступными. Обычные карточки обновляются при просмотре коллекции. Удалённые игроки остаются архивными карточками.')
            elif action=='admin' and uid in ADMINS:
                with db() as c:n=c.execute('SELECT COUNT(*) FROM users').fetchone()[0];m=c.execute('SELECT COALESCE(SUM(qty),0) FROM collection').fetchone()[0]
                players=await asyncio.to_thread(fetch);await say(f'Админ-панель\nПользователей: {n}\nКарточек: {m}\nИгроков в базе лиги: {len(players)}')
            else:await say('MNFL Cards')
        except Exception:
            logging.exception('Cards callback failed');await say('Не удалось выполнить действие. Проверьте подключение к сайту или повторите позже.')
    app=Application.builder().token(token).build();app.add_handler(CommandHandler('start',start));app.add_handler(CallbackQueryHandler(callback));app.run_polling()
if __name__=='__main__':main()
