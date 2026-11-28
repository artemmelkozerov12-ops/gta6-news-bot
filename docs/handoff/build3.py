import subprocess,sys
W='/home/claude/w/'
SP=1.02
LAY={'A':([(277,611),(888,603)],0,505),'G4':([(159,608),(767,801)],0,504),'B':([(149,810),(959,607)],1,1313)}
def run(c):
    r=subprocess.run(c,capture_output=True,text=True)
    if r.returncode: print(r.stderr[-1500:]); sys.exit(1)
def build(name,src,lay,hook,main,text,zoom_out,amp=0.4,bleeps=None):
    rects,bgi,FY=LAY[lay]; FX=540
    segs=[hook]+main; n=len(segs); fc=[]; ins=[]
    for s,e in segs: ins+=['-ss',str(s),'-t',f"{e-s:.3f}",'-i',W+src+'.mp4']
    for i,(s,e) in enumerate(segs):
        d=(e-s)/SP
        fc.append(f"[{i}:v]setpts=(PTS-STARTPTS)/{SP},fps=30,split=3[a{i}][b{i}][c{i}]")
        by,bh=rects[bgi]
        fc.append(f"[a{i}]crop=1080:{bh}:0:{by},scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=40:8,eq=brightness=-0.2[bg{i}]")
        (y0,h0),(y1,h1)=rects
        fc.append(f"[b{i}]crop=1080:{h0}:0:{y0}[p{i}]")
        fc.append(f"[c{i}]crop=1080:{h1}:0:{y1}[q{i}]")
        fc.append(f"[bg{i}][p{i}]overlay=0:200[t{i}]")
        fc.append(f"[t{i}][q{i}]overlay=0:{200+h0}[v{i}]")
        fc.append(f"[{i}:a]atempo={SP},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo,afade=t=in:d=0.03,afade=t=out:st={d-0.04:.3f}:d=0.04[au{i}]")
    cat=''.join(f"[v{i}][au{i}]" for i in range(n))
    fc.append(f"{cat}concat=n={n}:v=1:a=1[vc][ac]")
    hd=(hook[1]-hook[0])/SP
    total=sum(e-s for s,e in segs)/SP
    fc.append(f"[vc]eq=brightness='min(1,max(0,1-abs(t-{hd:.3f})/0.12)*1.2)':eval=frame,eq=contrast=1.07:saturation=1.16:gamma=0.97,unsharp=5:5:0.6,vignette=PI/6,noise=alls=3:allf=t[vg]")
    pul=f"min(clip((t-{zoom_out})/0.25,0,1),clip(({zoom_out}+1.5-t)/0.35,0,1))"
    Z=f"(1+{amp}*{pul})"
    ass=W+f'out/{name}.ass'
    ts=lambda x:f"0:00:{x:05.2f}"
    open(ass,'w').write("\n".join(["[Script Info]","ScriptType: v4.00+","PlayResX: 1080","PlayResY: 1920","[V4+ Styles]",
     "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
     "Style: Hook,Montserrat ExtraBold,88,&H0000F0FF,&H0000F0FF,&H00000000,&H90000000,1,0,0,0,100,100,0,0,1,10,4,8,50,50,40,1",
     "[Events]","Format: Layer,Start,End,Style,Effect,Text",
     f"Dialogue: 0,{ts(0)},{ts(hd)},Hook,,{{\\fad(150,0)\\t(0,0.25,\\fscx108\\fscy108)\\t(0.25,0.5,\\fscx100\\fscy100)}}{text}"]))
    fc.append(f"[vg]scale=w='trunc(1080*{Z}/2)*2':h='trunc(1920*{Z}/2)*2':eval=frame,crop=1080:1920:x='min(max(0,{FX}*{Z}-540),1080*{Z}-1080)':y='min(max(0,{FY}*{Z}-960),1920*{Z}-1920)',ass={ass}:fontsdir=/usr/share/fonts,format=yuv420p[vf]")
    ms=int((hd-0.3)*1000)
    fc.append(f"anoisesrc=d=0.6:c=pink:a=0.5,highpass=f=400,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.3,adelay={ms}|{ms},aformat=sample_rates=44100:channel_layouts=stereo[wh]")
    ac='[ac]'
    if bleeps:
        offs=[];t=0
        for a,b in segs: offs.append(t); t+=(b-a)/SP
        win=[]
        for i,(a,b) in enumerate(segs):
            for (bs,be) in bleeps:
                if bs>=a-0.05 and be<=b+0.05:
                    win.append((offs[i]+(max(bs,a)-a)/SP-0.04,offs[i]+(min(be,b)-a)/SP+0.06))
        en='+'.join(f"between(t,{x:.3f},{y:.3f})" for x,y in win)
        print('bleeps out',[(round(x,2),round(y,2)) for x,y in win])
        fc.append(f"[ac]volume='if({en},0,1)':eval=frame[acm]")
        fc.append(f"sine=f=1000:d={total+1},volume=0.25,aformat=sample_rates=44100:channel_layouts=stereo,volume='if({en},1,0)':eval=frame[sn]")
        fc.append("[acm][sn]amix=inputs=2:duration=first:normalize=0[acb]")
        ac='[acb]'
    fc.append(ac+"[wh]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[ao]")
    run(['ffmpeg','-nostdin','-v','error','-y']+ins+['-filter_complex',';'.join(fc),'-map','[vf]','-map','[ao]','-c:v','libx264','-preset','veryfast','-crf','19','-c:a','aac','-b:a','160k','-movflags','+faststart','-map_metadata','-1',W+f'out/{name}.mp4'])
    print(name,round(total,1),'s zoom',zoom_out)
if __name__=='__main__':
    which=sys.argv[1:] 
    J={
     'million':('g6','B',(12.3,15.6),[(5.0,16.6),(27.2,37.0)],"ОЛЕГУ СКИНУЛИ\\NФЕЙКОВЫЙ МИЛЛИОН",11.5),
     'kokos':('g3','A',(29.0,32.0),[(5.5,14.2),(22.6,38.8)],"РАСПАКОВКА КОКОСА\\NНА СТРИМЕ",17.7),
     'duhi':('g5','B',(27.1,29.5),[(4.4,13.0),(16.8,25.3),(26.9,36.0)],"«ВАШИ НОГИ\\NОЧЕНЬ ПАХНУТ»",19.4),
     'ak':('g4','G4',(16.0,19.1),[(3.8,20.3)],"«У МЕНЯ ЗЛОСТИ\\NБОЛЬШЕ»",8.8),
     'brit':('g1','A',(11.4,14.4),[(0.3,19.0)],"ПОБРИЛИ НАЛЫСО\\NНА СТРИМЕ",14.2),
    }
    for k,v in J.items():
        if not which or k in which: build('v_'+k,*v)
