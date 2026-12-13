import json, random, secrets, time, threading
from pathlib import Path
from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit, join_room
app=Flask(__name__)
app.config['SECRET_KEY']=secrets.token_hex(32)
socketio=SocketIO(app,async_mode='threading')
rooms={}; lock=threading.RLock(); BASE=Path(__file__).resolve().parent
@app.route('/')
def index(): return render_template('index.html')
def err(s): emit('error_message',{'message':s})
def locate():
    return next(((c,r) for c,r in rooms.items() if request.sid in r['players']),(None,None))
def player(name): return dict(name=name,score=0,right=0,wrong=0,missed=0,jokers={'half':True,'double':True},double=False,last_emoji=0)
def scores(r): return [{k:p[k] for k in ('name','score','right','wrong','missed')} for p in r['players'].values()]
def lobby(c,r): socketio.emit('lobby',dict(code=c,host=r['host'],players=scores(r),capacity=r['capacity']),to=c)
@socketio.on('enter')
def enter(d):
    with lock:
        if locate()[1]: return err('Zaten odadasın.')
        name=str(d.get('name','')).strip()[:20]; c=str(d.get('code','')).strip()
        if not name: return err('Adını yaz.')
        if not c:
            c=str(secrets.randbelow(900000)+100000)
            while c in rooms: c=str(secrets.randbelow(900000)+100000)
            rooms[c]=dict(host=request.sid,players={},active=False,round='',capacity=3 if d.get('capacity')==3 else 2)
        r=rooms.get(c)
        if not r or r['active'] or len(r['players'])>=r['capacity']: return err('Oda bulunamadı veya dolu.')
        r['players'][request.sid]=player(name); join_room(c); lobby(c,r)
@socketio.on('start')
def start(d):
    with lock:
        c,r=locate()
        if not r or r['host']!=request.sid or r['active'] or len(r['players'])!=r['capacity']: return
        try:
            qs=json.loads((BASE/'questions.json').read_text(encoding='utf-8-sig')); count=int(d.get('count',10))
            if count not in (10,20,30): count=10
            cat=d.get('category','Karışık'); qs=[q for q in qs if cat=='Karışık' or q['category']==cat]
        except (OSError,ValueError,KeyError,TypeError): return err('Soru bankası okunamadı.')
        if not qs: return err('Bu kategoride soru yok.')
        r['mode']='quiz'; r['questions']=random.sample(qs,min(count,len(qs))); r['index']=0; r['active']=True
        for sid,p in list(r['players'].items()): r['players'][sid]=player(p['name'])
        question(c,r)
def question(c,r):
    if r['index']>=len(r['questions']):
        r['active']=False; socketio.emit('end',{'players':sorted(scores(r),key=lambda p:p['score'],reverse=True)},to=c); return
    q=r['questions'][r['index']]; opts=list(q['options']); correct=opts[q['correct']]; random.shuffle(opts)
    r.update(round=secrets.token_hex(8),correct=opts.index(correct),answers={},closed=False,deadline=time.monotonic()+20)
    for sid,p in r['players'].items():
        p['double']=False
        socketio.emit('question',dict(question=q['question'],options=opts,category=q['category'],difficulty=q['difficulty'],number=r['index']+1,total=len(r['questions']),round=r['round'],players=scores(r),jokers=p['jokers']),to=sid)
    socketio.start_background_task(timer,c,r['round'])
def timer(c,token):
    socketio.sleep(20)
    with lock:
        r=rooms.get(c)
        if r and r['active'] and r['round']==token: finish(c,r)
@socketio.on('joker')
def joker(d):
    with lock:
        c,r=locate(); sid=request.sid; kind=d.get('kind')
        if not r or not r['active'] or r.get('mode')!='quiz' or r['closed'] or d.get('round')!=r['round'] or sid in r['answers'] or time.monotonic()>=r['deadline']: return
        p=r['players'][sid]
        if kind not in ('half','double') or not p['jokers'][kind]: return
        p['jokers'][kind]=False
        if kind=='double': p['double']=True
        emit('joker_used',dict(kind=kind,hidden=random.sample([i for i in range(4) if i!=r['correct']],2) if kind=='half' else []))
@socketio.on('answer')
def answer(d):
    with lock:
        c,r=locate(); sid=request.sid; a=d.get('answer')
        if not r or not r['active'] or r.get('mode')!='quiz' or r['closed'] or d.get('round')!=r['round'] or sid in r['answers'] or type(a)!=int or a not in range(4): return
        remaining=r['deadline']-time.monotonic()
        if remaining<=0: return finish(c,r)
        p=r['players'][sid]; correct=a==r['correct']; pts=(100+int(100*remaining/20))*(2 if p['double'] else 1) if correct else 0
        p['score']+=pts; p['right' if correct else 'wrong']+=1; r['answers'][sid]=dict(answer=a,points=pts)
        socketio.emit('count',{'count':len(r['answers'])},to=c)
        if len(r['answers'])==len(r['players']): finish(c,r)
def finish(c,r):
    if r['closed']: return
    r['closed']=True
    for sid,p in r['players'].items():
        if sid not in r['answers']: p['missed']+=1
        socketio.emit('result',dict(correct=r['correct'],mine=r['answers'].get(sid),players=scores(r)),to=sid)
    socketio.start_background_task(advance,c,r['round'])
def advance(c,token):
    socketio.sleep(5)
    with lock:
        r=rooms.get(c)
        if r and r['active'] and r['round']==token: r['index']+=1; question(c,r)
@socketio.on('emoji')
def emoji(d):
    with lock:
        c,r=locate(); e=d.get('emoji')
        if not r or e not in ['❤️','😂','😎','🔥','😱']: return
        p=r['players'][request.sid]; now=time.monotonic()
        if now-p['last_emoji']<2: return
        p['last_emoji']=now; socketio.emit('reaction',dict(name=p['name'],emoji=e),to=c)
@socketio.on('rematch')
def rematch():
    with lock:
        c,r=locate()
        if r and not r['active']: lobby(c,r)
@socketio.on('disconnect')
def disconnect():
    party_leave(request.sid)
    with lock:
        c,r=locate()
        if not r: return
        del r['players'][request.sid]
        if not r['players']: del rooms[c]; return
        r['active']=False; r['round']=''; r['host']=next(iter(r['players'])); lobby(c,r)
WORDS={'Hayvan':['zürafa','penguen','bukalemun','karınca','ahtapot','sincap','gergedan','kelebek','flamingo','kaplumbağa'],'Eşya':['şemsiye','dürbün','pusula','makas','buzdolabı','mikroskop','teleskop','çamaşır','anahtar','sandalye'],'Doğa':['yanardağ','gökkuşağı','şelale','okyanus','buzul','orman','yıldırım','gezegen','mercan','kanyon']}
ALPHABET='abcçdefgğhıijklmnoöprsştuüvyz'
def hang_state(c,r):
    h=r['hang']; word=h['word']; used=h['used']; done=h['done']
    socketio.emit('hang_state',dict(mask=' '.join(x if x in used or done else '_' for x in word),used=list(used),wrong=h['wrong'],category=h['category'],turn=h['turn'],turnName=r['players'][h['turn']]['name'],done=done,winner=h.get('winner'),players=scores(r)),to=c)
@socketio.on('hang_start')
def hang_start():
    with lock:
        c,r=locate()
        if not r or r['host']!=request.sid or r['active'] or len(r['players'])!=r['capacity']:return
        cat=random.choice(list(WORDS)); r.update(mode='hang',active=True,round=secrets.token_hex(8))
        for sid,p in list(r['players'].items()):r['players'][sid]=player(p['name'])
        r['hang']=dict(word=random.choice(WORDS[cat]),category=cat,used=set(),wrong=0,turn=random.choice(list(r['players'])),done=False)
        hang_state(c,r)
@socketio.on('hang_guess')
def hang_guess(d):
    with lock:
        c,r=locate(); letter=d.get('letter')
        if not r or not r['active'] or r.get('mode')!='hang' or not isinstance(letter,str) or len(letter)!=1 or letter not in ALPHABET:return
        h=r['hang']; sid=request.sid
        if h['turn']!=sid or letter in h['used']:return
        h['used'].add(letter); p=r['players'][sid]
        if letter in h['word']:p['score']+=h['word'].count(letter)*10; p['right']+=1
        else:h['wrong']+=1; p['wrong']+=1
        solved=set(h['word'])<=h['used']
        if solved or h['wrong']>=6:
            h['done']=True;r['active']=False
            if solved:p['score']+=20
            ranked=sorted(r['players'].values(),key=lambda p:p['score'],reverse=True)
            h['winner']=ranked[0]['name'] if solved and ranked[0]['score']!=ranked[1]['score'] else None
        else:h['turn']=other(r,sid)
        hang_state(c,r)
MODES=('memory','number','draw','connect','mine')
def other(r,sid):
    ids=list(r['players']); return ids[(ids.index(sid)+1)%len(ids)]
def leader(r):
    ids=sorted(r['players'],key=lambda x:r['players'][x]['score'],reverse=True)
    return ids[0] if r['players'][ids[0]]['score']>r['players'][ids[1]]['score'] else None
def mini_state(c,r):
    g=r['mini']; mode=r['mode']
    for sid in r['players']:
        d=dict(mode=mode,turn=g['turn'],done=g.get('done',False),winner=g.get('winner'),players=scores(r),token=r['round'])
        if mode=='memory': d.update(board=[v if i in g['open'] or i in g['matched'] else '' for i,v in enumerate(g['board'])],matched=list(g['matched']),busy=len(g['open'])==2)
        if mode=='number': d.update(history=g['history'],secret=g['secret'] if d['done'] else None)
        if mode=='connect': d.update(board=g['board'],cols=g['cols'])
        if mode=='mine': d.update(board=['💣' if i in g['hit'] or (d['done'] and i in g['mines']) else '✓' if i in g['opened'] else '' for i in range(25)],eliminated=[r['players'][x]['name'] for x in g['out']])
        if mode=='draw': d.update(word=g['word'] if sid==g['turn'] or d['done'] else None,history=g['history'],strokes=g['strokes'])
        socketio.emit('mini_state',d,to=sid)
def mini_end(r,sid=None):
    r['active']=False; r['mini'].update(done=True,winner=r['players'][sid]['name'] if sid else None)
@socketio.on('mini_start')
def mini_start(d):
    with lock:
        c,r=locate(); mode=d.get('mode')
        if not r or r['host']!=request.sid or r['active'] or len(r['players'])!=r['capacity'] or mode not in MODES:return
        r.update(mode=mode,active=True,round=secrets.token_hex(8)); g=r['mini']=dict(turn=random.choice(list(r['players'])))
        for sid,p in list(r['players'].items()):r['players'][sid]=player(p['name'])
        if mode=='memory':
            g.update(board=list('🍎🍌🍇🍓🍒🍋🥝🍉🍍🥥🥑🍑')*2,open=[],matched=set());random.shuffle(g['board'])
        if mode=='number':g.update(secret=random.randint(1,100),history=[])
        if mode=='connect':
            g['cols'],g['rows']=(9,7) if r['capacity']==3 else (7,6);g['board']=[0]*(g['cols']*g['rows'])
        if mode=='mine':g.update(mines=set(random.sample(range(25),5)),opened=set(),out=set(),hit=set())
        if mode=='draw':g.update(word=random.choice(['şemsiye','bisiklet','zürafa','uçak','balık','gitar','ev','ağaç','kedi','gemi','saat','kelebek','robot','tren','gözlük']),history=[],strokes=[])
        mini_state(c,r)
def memory_close(c,token):
    socketio.sleep(1.2)
    with lock:
        r=rooms.get(c)
        if r and r['active'] and r['round']==token:
            g=r['mini'];g['open']=[];g['turn']=other(r,g['turn']);mini_state(c,r)
@socketio.on('mini_move')
def mini_move(d):
    with lock:
        c,r=locate();sid=request.sid
        if not r or not r['active'] or r.get('mode') not in MODES or d.get('token')!=r['round']:return
        g=r['mini'];mode=r['mode'];v=d.get('value');p=r['players'][sid]
        if mode=='draw':
            if sid==g['turn'] or not isinstance(v,str) or not v.strip() or len(v)>60 or len(g['history'])>=200:return
            g['history'].append(v.strip()); norm=lambda x:x.strip().replace('I','ı').replace('İ','i').lower()
            if norm(v)==norm(g['word']):p['score']+=10;mini_end(r,sid)
        elif sid!=g['turn']:return
        elif mode=='memory':
            if type(v)!=int or not 0<=v<24 or v in g['matched'] or v in g['open'] or len(g['open'])==2:return
            g['open'].append(v)
            if len(g['open'])==2:
                a,b=g['open']
                if g['board'][a]==g['board'][b]:
                    g['matched'].update([a,b]);g['open']=[];p['score']+=1
                    if len(g['matched'])==24:
                        mini_end(r,leader(r))
                else:socketio.start_background_task(memory_close,c,r['round'])
        elif mode=='number':
            if type(v)!=int or not 1<=v<=100 or any(x['value']==v for x in g['history']):return
            hint='Doğru!' if v==g['secret'] else 'Daha büyük' if v<g['secret'] else 'Daha küçük';g['history'].append(dict(name=p['name'],value=v,hint=hint))
            if v==g['secret']:p['score']+=1;mini_end(r,sid)
            else:g['turn']=other(r,sid)
        elif mode=='mine':
            if type(v)!=int or not 0<=v<25 or v in g['opened'] or v in g['hit']:return
            if v in g['mines']:
                g['hit'].add(v);g['out'].add(sid)
                alive=[x for x in r['players'] if x not in g['out']]
                if len(alive)==1:mini_end(r,alive[0])
            else:
                g['opened'].add(v);p['score']+=1
            if r['active']:
                nxt=other(r,sid)
                while nxt in g['out']:nxt=other(r,nxt)
                g['turn']=nxt
        elif mode=='connect':
            cols,rows=g['cols'],g['rows']
            if type(v)!=int or not 0<=v<cols:return
            b=g['board'];idx=next((i*cols+v for i in range(rows-1,-1,-1) if not b[i*cols+v]),None)
            if idx is None:return
            color=list(r['players']).index(sid)+1;b[idx]=color;y,x=divmod(idx,cols)
            def count(dy,dx):
                n=0;yy=y+dy;xx=x+dx
                while 0<=yy<rows and 0<=xx<cols and b[yy*cols+xx]==color:n+=1;yy+=dy;xx+=dx
                return n
            if any(1+count(a,b_)+count(-a,-b_)>=4 for a,b_ in [(1,0),(0,1),(1,1),(1,-1)]):p['score']+=1;mini_end(r,sid)
            elif all(b):mini_end(r)
            else:g['turn']=other(r,sid)
        mini_state(c,r)
@socketio.on('stroke')
def stroke(d):
    with lock:
        c,r=locate()
        if not r or not r['active'] or r.get('mode')!='draw' or r['mini']['turn']!=request.sid or d.get('token')!=r['round']:return
        g=r['mini'];v=d.get('line')
        if v=='clear':g['strokes']=[]
        elif isinstance(v,list) and len(v)==4 and all(type(x) in (int,float) and 0<=x<=1 for x in v) and len(g['strokes'])<5000:g['strokes'].append(v)
        else:return
        socketio.emit('stroke',dict(line=v,token=r['round']),to=c)

from party import install
party_leave=install(app,socketio)

if __name__=='__main__': socketio.run(app,host='0.0.0.0',port=5000,allow_unsafe_werkzeug=True)
