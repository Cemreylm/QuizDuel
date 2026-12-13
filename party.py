import random,secrets,time,threading
from flask import request,render_template
from flask_socketio import join_room

def install(app,sio):
    rooms={}; lock=threading.RLock()
    modes={'agent':'Gizli Ajan','lie':'Yalanı Yakala','fun':'En Komik Cevap','bomb':'Bomba Kimde?','vote':'Kim Daha Çok?','risk':'Risk Arenası','mini':'Mini Oyun Partisi'}
    words=['Kütüphane','Penguen','Yanardağ','Havalimanı','Pusula','Kamp','Robot','Kaktüs','Denizaltı','Teleskop','Lunapark','Şelale']
    trivia=[('Ahtapotun kaç kalbi vardır?','3',['2','4','5']),('Altının kimyasal simgesi?','Au',['Ag','Al','At']),('Kanada başkenti?','Ottawa',['Toronto','Vancouver','Montreal']),('En büyük gezegen?','Jüpiter',['Satürn','Neptün','Mars']),('Bir satranç tahtasında kaç kare vardır?','64',['48','72','81']),('İnsan vücudunun en büyük organı?','Deri',['Karaciğer','Akciğer','Kalp']),('Işık yılı neyi ölçer?','Mesafe',['Zaman','Hız','Enerji'])]
    prompts=['Bir uzaylıya dünyayı tek cümleyle anlat.','En kötü süper kahraman gücü ne olurdu?','Bir kedi iş görüşmesinde ne söylerdi?','Dünyanın en gereksiz icadı?','Bir penguenin gizli mesleği ne?','En komik restoran adı?']
    votes=['Kim yanlış otobüse binip fark etmez?','Kim zombi istilasında en uzun dayanır?','Kim bir adada en iyi kampı kurar?','Kim en çok güler?','Kim uzaylılarla arkadaş olur?','Kim en iyi dedektif olur?']
    @app.route('/party')
    def party_page():return render_template('party.html')
    def find():return next(((c,r) for c,r in rooms.items() if request.sid in r['p']),(None,None))
    def send(c,r):
        for sid,p in r['p'].items():
            g=r.get('g',{}); phase=r['phase']; opts=[]; prompt=g.get('prompt',''); enabled=phase not in ('lobby','end','result') and sid not in g.get('a',{})
            if phase=='clue':prompt+=' | '+('Sen ajansın!' if sid==g['agent'] else 'Kelime: '+g['word'])
            if phase in ('agentvote','vote'):opts=[(k,v['name']) for k,v in r['p'].items() if phase=='vote' or k!=sid]
            if phase=='lievote':opts=[(str(i),v) for i,v in enumerate(g['options']) if v!=g['lies'].get(sid)]
            if phase=='funwrite':enabled=enabled and sid!=g['judge']
            if phase=='funvote':enabled=sid==g['judge'];opts=[(k,v) for k,v in g['texts'].items()]
            if phase=='bomb':enabled=sid==g['turn'];prompt+=' | Sıra: '+r['p'][g['turn']]['name']
            if phase=='risk':opts=[(v,v) for v in g['options']]
            if phase=='mini' and g.get('options'):opts=[(v,v) for v in g['options']]
            sio.emit('party_state',dict(code=c,host=sid==r['host'],players=[dict(name=v['name'],score=v['score']) for v in r['p'].values()],phase=phase,mode=r.get('mode'),round=r.get('round',0),total=r.get('total',5),prompt=prompt,options=opts,enabled=enabled,token=r.get('token'),clues=g.get('clues',[]),message=r.get('message',''),seconds=max(0,round(g.get('deadline',0)-time.monotonic())) if phase!='bomb' else 0),to=sid)
    def timer(c,r,seconds):
        token=secrets.token_hex(8);r['token']=token;r['g']['deadline']=time.monotonic()+seconds
        def work():
            sio.sleep(seconds)
            with lock:
                if rooms.get(c) is r and r['token']==token: advance(c,r)
        sio.start_background_task(work)
    def phase(c,r,p,seconds):r['phase']=p;r['g']['a']={};timer(c,r,seconds);send(c,r)
    def finish(c,r,msg):
        r['message']=msg;r['phase']='result';timer(c,r,5);send(c,r)
    def new(c,r):
        r['round']+=1
        if r['round']>r['total']:
            r['round']=r['total'];r['phase']='end';r['token']='';top=max(v['score'] for v in r['p'].values());r['message']='Kazanan: '+', '.join(v['name'] for v in r['p'].values() if v['score']==top);send(c,r);return
        m=r['mode']; ids=list(r['p']);g=r['g']={};r['message']=''
        if m=='agent':g.update(agent=random.choice(ids),word=random.choice(words),prompt='Kelimeyi söylemeden ipucu yaz.');phase(c,r,'clue',35)
        elif m=='lie':q,a,_=random.choice(trivia);g.update(prompt=q,correct=a);phase(c,r,'liewrite',30)
        elif m=='fun':g.update(prompt=random.choice(prompts),judge=ids[(r['round']-1)%3]);phase(c,r,'funwrite',35)
        elif m=='vote':g['prompt']=random.choice(votes);phase(c,r,'vote',25)
        elif m=='bomb':g.update(prompt='Bu harfle başlayan kelime yaz: '+random.choice('ABDEKMS T'.replace(' ','')),turn=random.choice(ids),used=[]);phase(c,r,'bomb',random.randint(15,30))
        elif m=='risk':q,a,o=random.choice(trivia);o=[a]+o;random.shuffle(o);g.update(prompt=q,correct=a,options=o);phase(c,r,'risk',25)
        else:
            typ=r['round']%3
            if typ==0:g.update(prompt='Aynen yaz: '+(w:=random.choice(words)),correct=w)
            elif typ==1:
                a,b=random.randint(12,45),random.randint(3,19);g.update(prompt=f'{a} + {b} = ?',correct=str(a+b))
            else:
                a=random.randint(20,99);g.update(prompt=f'{a} sayısının tersini yaz',correct=str(a)[::-1])
            phase(c,r,'mini',15)
    def advance(c,r):
        g=r['g'];a=g.get('a',{});p=r['p'];ph=r['phase']
        if ph=='result':new(c,r);return
        if ph=='clue':g['clues']=[p[k]['name']+': '+v for k,v in a.items()];g['prompt']='Ajan kim?';phase(c,r,'agentvote',25);return
        if ph=='agentvote':
            for k in p:
                if k!=g['agent'] and a.get(k)==g['agent']:p[k]['score']+=100
            if sum(v==g['agent'] for v in a.values())<2:p[g['agent']]['score']+=200
            finish(c,r,'Ajan: '+p[g['agent']]['name']+' | Kelime: '+g['word']);return
        if ph=='liewrite':g['lies']=a;g['options']=list(set(a.values())|{g['correct']});random.shuffle(g['options']);phase(c,r,'lievote',25);return
        if ph=='lievote':
            for k,v in a.items():
                if v==g['correct']:p[k]['score']+=100
                else:
                    for j,t in g['lies'].items():
                        if j!=k and t==v:p[j]['score']+=100
            finish(c,r,'Gerçek cevap: '+g['correct']);return
        if ph=='funwrite':g['texts']=a;g['prompt']='Jüri en komik cevabı seçsin!';phase(c,r,'funvote',25);return
        if ph=='funvote':
            winner=a.get(g['judge']);
            if winner in p:p[winner]['score']+=100
            finish(c,r,'Jüri kararı: '+(p[winner]['name'] if winner in p else 'Oy yok'));return
        if ph=='vote':
            for v in a.values():p[v]['score']+=1
            finish(c,r,'Oylar: '+', '.join(p[k]['name']+' → '+p[v]['name'] for k,v in a.items()));return
        if ph=='bomb':
            for k in p:
                if k!=g['turn']:p[k]['score']+=100
            finish(c,r,'💥 Bomba '+p[g['turn']]['name']+' oyuncusunda patladı!');return
        if ph=='risk':
            for k,(v,bet) in a.items():p[k]['score']+=bet if v==g['correct'] else -bet
            finish(c,r,'Doğru cevap: '+g['correct']);return
        if ph=='mini':
            for i,k in enumerate(a):
                if a[k].casefold()==g['correct'].casefold():p[k]['score']+=max(50,150-i*50)
            finish(c,r,'Cevap: '+g['correct'])
    @sio.on('party_enter')
    def enter(d):
        with lock:
            if find()[1]:return
            name=str(d.get('name','')).strip()[:20];c=str(d.get('code','')).strip()
            if not name:return sio.emit('party_error','Adını yaz.',to=request.sid)
            if not c:
                c=str(secrets.randbelow(900000)+100000)
                while c in rooms:c=str(secrets.randbelow(900000)+100000)
                rooms[c]=dict(host=request.sid,p={},phase='lobby',token='')
            r=rooms.get(c)
            if not r or r['phase']!='lobby' or len(r['p'])>=3:return sio.emit('party_error','Oda dolu veya bulunamadı.',to=request.sid)
            r['p'][request.sid]=dict(name=name,score=0);join_room('party'+c);send(c,r)
    @sio.on('party_start')
    def start(d):
        with lock:
            c,r=find();m=d.get('mode')
            if not r or r['host']!=request.sid or len(r['p'])!=3 or r['phase'] not in ('lobby','end') or m not in modes:return
            r.update(mode=m,round=0,total=10 if m=='mini' else 6)
            for p in r['p'].values():p['score']=1000 if m=='risk' else 0
            new(c,r)
    @sio.on('party_move')
    def move(d):
        with lock:
            c,r=find();sid=request.sid
            if not r or d.get('token')!=r['token'] or r['phase'] in ('lobby','end','result'):return
            g=r['g'];a=g['a'];ph=r['phase'];v=str(d.get('value','')).strip()[:150]
            if not v or sid in a:return
            if ph=='bomb':
                if sid!=g['turn'] or len(v)<2 or not v.isalpha() or v[0].upper()!=g['prompt'][-1] or v.casefold() in g['used']:return sio.emit('party_error','Uygun, yeni bir kelime yaz.',to=sid)
                g['used'].append(v.casefold());ids=list(r['p']);g['turn']=ids[(ids.index(sid)+1)%3];send(c,r);return
            if ph in ('vote','agentvote') and (v not in r['p'] or (ph=='agentvote' and v==sid)):return
            if ph=='liewrite' and v.casefold()==g['correct'].casefold():return sio.emit('party_error','Farklı bir sahte cevap yaz.',to=sid)
            if ph=='lievote':
                if not v.isdigit() or int(v)>=len(g['options']):return
                v=g['options'][int(v)]
                if v==g['lies'].get(sid):return
            if ph=='funwrite' and sid==g['judge']:return
            if ph=='funvote' and (sid!=g['judge'] or v not in g['texts']):return
            if ph=='risk':
                bet=d.get('bet');
                if v not in g['options'] or type(bet)!=int or not 0<=bet<=min(300,r['p'][sid]['score']):return sio.emit('party_error','Geçerli jeton miktarı gir (0–300).',to=sid)
                v=(v,bet)
            a[sid]=v
            if len(a)>=(1 if ph=='funvote' else 2 if ph=='funwrite' else 3):advance(c,r)
            else:send(c,r)
    def leave(sid):
        with lock:
            for c,r in list(rooms.items()):
                if sid in r["p"]:
                    del r["p"][sid]
                    if not r["p"]:del rooms[c]
                    else:
                        r.update(host=next(iter(r["p"])),phase="lobby",token="",g={},message="Bir oyuncu ayrıldı.");send(c,r)
                    break
    return leave
