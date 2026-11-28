import json,re,subprocess,sys,math
W='/home/claude/w/'
BAD=re.compile(r'(бля|хуй|хуя|хуе|хул|нахуй|пизд|ебан|еб[аиуо]?$|^ой,? еб|сука|ебат|^еб)',re.I)
def isbad(w):
    w=re.sub(r'[^\w]','',w.lower())
    return bool(re.match(r'(бля|ху[йяел]|нах|пизд|ебан|ебат|еб$|еба|ебу|сук)',w)) or w.startswith('хули')
def run(c):
    r=subprocess.run(c,capture_output=True,text=True)
    if r.returncode: print(r.stderr[-1500:]); sys.exit(1)
def build(name,src,hook,main,hooktxt,zoom_out,focus,sub=True,amp=0.4,js=None):
    words=json.load(open(W+(js or src+'.mp4.json')))
    allw=[(w,s,e) for seg in words for (w,s,e) in seg['w']]
    segs=[hook]+main
    # layout: game y150-960 (810), cam y960-1565 (605); output 1080x1920
    fc=[]
    n=len(segs)
    for i,(s,e) in enumerate(segs):
        fc.append(f"[0:v]trim={s}:{e},setpts=PTS-STARTPTS,fps=30,split=3[a{i}][b{i}][c{i}]")
        fc.append(f"[a{i}]crop=1080:605:0:960,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=40:8,eq=brightness=-0.2[bg{i}]")
        fc.append(f"[b{i}]crop=1080:810:0:150[g{i}]")
        fc.append(f"[c{i}]crop=1080:605:0:960[m{i}]")
        fc.append(f"[bg{i}][g{i}]overlay=0:200[t{i}]")
        fc.append(f"[t{i}][m{i}]overlay=0:1010[v{i}]")
        fc.append(f"[{i+1}:a]asetpts=PTS-STARTPTS,afade=t=in:d=0.03,afade=t=out:st={e-s-0.04:.3f}:d=0.04[au{i}]")
    cat=''.join(f"[v{i}][au{i}]" for i in range(n))
    fc.append(f"{cat}concat=n={n}:v=1:a=1[vc][ac]")
    hd=hook[1]-hook[0]
    fc.append(f"[vc]eq=brightness='min(1,max(0,1-abs(t-{hd:.3f})/0.12)*1.2)':eval=frame,eq=contrast=1.06:saturation=1.15,unsharp=5:5:0.6,vignette=PI/6[vf]")
    fc.append(f"anoisesrc=d=0.6:c=pink:a=0.5,highpass=f=400,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.3,adelay={int((hd-0.3)*1000)}|{int((hd-0.3)*1000)},aformat=sample_rates=44100:channel_layouts=stereo[wh]")
    fc.append("[ac]aformat=sample_rates=44100:channel_layouts=stereo[a2];[a2][wh]amix=inputs=2:duration=first:normalize=0[ao]")
    ain=[]
    for (s,e) in segs: ain+=['-ss',str(s),'-t',f"{e-s:.3f}",'-i',W+src+'.mp4']
    run(['ffmpeg','-nostdin','-v','error','-y','-i',W+src+'.mp4']+ain+['-filter_complex',';'.join(fc),'-map','[vf]','-map','[ao]','-c:v','libx264','-preset','veryfast','-crf','18','-c:a','pcm_s16le',W+f'out/{name}_p1.mkv'])
    # time map
    offs=[];t=0
    for s,e in segs: offs.append(t); t+=e-s
    total=t
    def mapw(ws,we):
        r=[]
        for i,(s,e) in enumerate(segs):
            if ws>=s-0.02 and we<=e+0.05:
                r.append((offs[i]+ws-s,offs[i]+min(we,e)-s))
        return r
    # words in each seg
    items=[]  # (text,start,end,bad)
    for i,(s,e) in enumerate(segs):
        for (w,ws,we) in allw:
            if ws>=s-0.02 and ws<e-0.05:
                items.append((w.strip(),offs[i]+ws-s,offs[i]+min(we,e)-s,isbad(w)))
    items.sort(key=lambda x:x[1])
    def cens(w): return w if not isbad(w) else re.sub(r'\w','*',w) if len(w)<3 else w[0]+'*'*(len(re.sub(r'[^\w]','',w))-1)
    # ASS
    def ts(x): h=int(x//3600);m=int(x%3600//60);s=x%60;return f"{h}:{m:02d}:{s:05.2f}"
    ass=["[Script Info]","ScriptType: v4.00+","PlayResX: 1080","PlayResY: 1920","[V4+ Styles]",
     "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
     "Style: Sub,Montserrat ExtraBold,78,&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,7,2,2,60,60,150,1",
     "Style: Hook,Montserrat ExtraBold,96,&H0000F0FF,&H0000F0FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,9,3,8,60,60,60,1",
     "[Events]","Format: Layer,Start,End,Style,Effect,Text"]
    if hooktxt: ass.append(f"Dialogue: 1,{ts(0)},{ts(hd+0.1)},Hook,,{{\\fad(0,150)}}{hooktxt}")
    if sub:
        grp=[];cur=[]
        for it in items:
            if cur and (it[1]-cur[-1][2]>0.6 or len(cur)>=3): grp.append(cur);cur=[]
            cur.append(it)
        if cur: grp.append(cur)
        for g in grp:
            st=g[0][1];en=max(g[-1][2],st+0.5)
            txt=' '.join(cens(x[0]).upper() for x in g)
            ass.append(f"Dialogue: 0,{ts(st)},{ts(en)},Sub,,{{\\fad(40,40)}}{txt}")
    open(W+f'out/{name}.ass','w').write('\n'.join(ass))
    FX,FY=focus
    pul=f"min(clip((t-{zoom_out})/0.25,0,1),clip(({zoom_out}+1.5-t)/0.35,0,1))"
    Z=f"(1+{amp}*{pul})"
    zf=(f"scale=w='trunc(1080*{Z}/2)*2':h='trunc(1920*{Z}/2)*2':eval=frame,"
        f"crop=1080:1920:x='min(max(0,{FX}*{Z}-540),1080*{Z}-1080)':y='min(max(0,{FY}*{Z}-960),1920*{Z}-1920)'")
    base=['ffmpeg','-nostdin','-v','error','-y','-i',W+f'out/{name}_p1.mkv']
    enc=['-c:v','libx264','-preset','veryfast','-crf','19','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-af','loudnorm=I=-14:TP=-1.5','-movflags','+faststart','-map_metadata','-1']
    # social
    run(base+['-vf',zf+f",ass={W}out/{name}.ass:fontsdir=/usr/share/fonts"]+enc+[W+f'out/{name}_social.mp4'])
    # youtube: bleep
    bl=[(s,e) for (w,s,e,b) in items if b]
    af="loudnorm=I=-14:TP=-1.5"
    if bl:
        en='+'.join(f"between(t,{s-0.03:.2f},{e+0.05:.2f})" for s,e in bl)
        af=f"volume='if({en},0,1)':eval=frame,loudnorm=I=-14:TP=-1.5"
        fcb=f"[0:a]volume='if({en},0,1)':eval=frame[x];sine=f=1000:d={total+1},volume=0.25,aformat=sample_rates=44100:channel_layouts=stereo[sn];[sn]volume='if({en},1,0)':eval=frame[sn2];[x]aformat=sample_rates=44100:channel_layouts=stereo[x2];[x2][sn2]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[ay]"
        run(['ffmpeg','-nostdin','-v','error','-y','-i',W+f'out/{name}_p1.mkv','-filter_complex',f"[0:v]{zf},ass={W}out/{name}.ass:fontsdir=/usr/share/fonts[vy];"+fcb,'-map','[vy]','-map','[ay]','-c:v','libx264','-preset','veryfast','-crf','19','-pix_fmt','yuv420p','-c:a','aac','-b:a','160k','-movflags','+faststart','-map_metadata','-1',W+f'out/{name}_youtube.mp4'])
    else:
        run(['cp',W+f'out/{name}_social.mp4',W+f'out/{name}_youtube.mp4'])
    print(name,'total',round(total,1),'bleeps',[(round(s,1),round(e,1)) for s,e in bl],'zoom',zoom_out)
if __name__=='__main__':
    build('clip1','a',(23.3,26.4),[(10.2,26.6)],'ПРОЙДУ ИЛИ НЕТ? 3 ПОПЫТКИ',15.6,(540,610),js='am.json')
    build('clip2','a',(105.2,107.7),[(88.0,107.7)],'ЧТО С ОЛЕГОМ?!',20.3,(540,1310),js='a2m.json')
    build('clip3','c',(28.0,30.5),[(22.0,38.0)],'ЛИЦОМ ПО КЛАВЕ',9.4,(540,1310),sub=False)
