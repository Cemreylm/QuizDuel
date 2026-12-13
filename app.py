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
def lobby(c,r): socketio.emit('lobby',dict(code=c,host=r['host'],players=scores(r)),to=c)
@socketio.on('enter')
def enter(d):
    with lock:
        if locate()[1]: return err('Zaten odadasın.')
        name=str(d.get('name','')).strip()[:20]; c=str(d.get('code','')).strip()
        if not name: return err('Adını yaz.')
        if not c:
            c=str(secrets.randbelow(900000)+100000)
            while c in rooms: c=str(secrets.randbelow(900000)+100000)
            rooms[c]=dict(host=request.sid,players={},active=False,round='')
        r=rooms.get(c)
        if not r or r['active'] or len(r['players'])>=2: return err('Oda bulunamadı veya dolu.')
        r['players'][request.sid]=player(name); join_room(c); lobby(c,r)
@socketio.on('start')
def start(d):
    with lock:
        c,r=locate()
        if not r or r['host']!=request.sid or r['active'] or len(r['players'])!=2: return
        try:
            qs=json.loads((BASE/'questions.json').read_text(encoding='utf-8-sig')); count=int(d.get('count',10))
            if count not in (10,20,30): count=10
            cat=d.get('category','Karışık'); qs=[q for q in qs if cat=='Karışık' or q['category']==cat]
        except (OSError,ValueError,KeyError,TypeError): return err('Soru bankası okunamadı.')
        if not qs: return err('Bu kategoride soru yok.')
        r['questions']=random.sample(qs,min(count,len(qs))); r['index']=0; r['active']=True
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
        if not r or not r['active'] or r['closed'] or d.get('round')!=r['round'] or sid in r['answers'] or time.monotonic()>=r['deadline']: return
        p=r['players'][sid]
        if kind not in ('half','double') or not p['jokers'][kind]: return
        p['jokers'][kind]=False
        if kind=='double': p['double']=True
        emit('joker_used',dict(kind=kind,hidden=random.sample([i for i in range(4) if i!=r['correct']],2) if kind=='half' else []))
@socketio.on('answer')
def answer(d):
    with lock:
        c,r=locate(); sid=request.sid; a=d.get('answer')
        if not r or not r['active'] or r['closed'] or d.get('round')!=r['round'] or sid in r['answers'] or type(a)!=int or a not in range(4): return
        remaining=r['deadline']-time.monotonic()
        if remaining<=0: return finish(c,r)
        p=r['players'][sid]; correct=a==r['correct']; pts=(100+int(100*remaining/20))*(2 if p['double'] else 1) if correct else 0
        p['score']+=pts; p['right' if correct else 'wrong']+=1; r['answers'][sid]=dict(answer=a,points=pts)
        socketio.emit('count',{'count':len(r['answers'])},to=c)
        if len(r['answers'])==2: finish(c,r)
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
    with lock:
        c,r=locate()
        if not r: return
        del r['players'][request.sid]
        if not r['players']: del rooms[c]; return
        r['active']=False; r['round']=''; r['host']=next(iter(r['players'])); lobby(c,r)
if __name__=='__main__': socketio.run(app,host='0.0.0.0',port=5000,allow_unsafe_werkzeug=True)
