import subprocess,sys
W='/home/claude/w/'
def run(c):
    r=subprocess.run(c,capture_output=True,text=True)
    if r.returncode: print(r.stderr[-1500:]); sys.exit(1)
def build(name,segs,zoom_out,focus,amp=0.4,gain=None,text=None):
    gain=gain or {}
    """segs: [(file,start,end)], first = hook. No subs, no bleeps."""
    n=len(segs); fc=[]; ins=[]
    for f,s,e in segs: ins+=['-ss',str(s),'-t',f"{e-s:.3f}",'-i',W+f]
    for i,(f,s,e) in enumerate(segs):
        d=e-s
        fc.append(f"[{i}:v]setpts=PTS-STARTPTS,fps=30,split=3[a{i}][b{i}][c{i}]")
        fc.append(f"[a{i}]crop=1080:605:0:960,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=40:8,eq=brightness=-0.2[bg{i}]")
        fc.append(f"[b{i}]crop=1080:810:0:150[g{i}]")
        fc.append(f"[c{i}]crop=1080:605:0:960[m{i}]")
        fc.append(f"[bg{i}][g{i}]overlay=0:200[t{i}]")
        fc.append(f"[t{i}][m{i}]overlay=0:1010[v{i}]")
        fc.append(f"[{i}:a]asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo,{('volume='+str(gain[f])+'dB,alimiter=limit=0.9,') if f in gain else ''}afade=t=in:d=0.03,afade=t=out:st={d-0.04:.3f}:d=0.04[au{i}]")
    cat=''.join(f"[v{i}][au{i}]" for i in range(n))
    fc.append(f"{cat}concat=n={n}:v=1:a=1[vc][ac]")
    hd=segs[0][2]-segs[0][1]
    total=sum(e-s for _,s,e in segs)
    fc.append(f"[vc]eq=brightness='min(1,max(0,1-abs(t-{hd:.3f})/0.12)*1.2)':eval=frame,eq=contrast=1.06:saturation=1.15,unsharp=5:5:0.6,vignette=PI/6[vg]")
    pul=f"min(clip((t-{zoom_out})/0.25,0,1),clip(({zoom_out}+1.5-t)/0.35,0,1))"
    Z=f"(1+{amp}*{pul})"; FX,FY=focus
    if text:
        def ts(x): return f"0:00:{x:05.2f}"
        open(W+f'out/{name}.ass','w').write("\n".join(["[Script Info]","ScriptType: v4.00+","PlayResX: 1080","PlayResY: 1920","[V4+ Styles]",
         "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
         "Style: Hook,Montserrat ExtraBold,84,&H0000F0FF,&H0000F0FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,9,3,8,50,50,45,1",
         "[Events]","Format: Layer,Start,End,Style,Effect,Text",
         f"Dialogue: 0,{ts(0)},{ts(hd)},Hook,,{{\\fad(120,0)}}{text}"]))
    fc.append(f"[vg]scale=w='trunc(1080*{Z}/2)*2':h='trunc(1920*{Z}/2)*2':eval=frame,crop=1080:1920:x='min(max(0,{FX}*{Z}-540),1080*{Z}-1080)':y='min(max(0,{FY}*{Z}-960),1920*{Z}-1920)',format=yuv420p{(",ass="+W+"out/"+name+".ass:fontsdir=/usr/share/fonts") if text else ""}[vf]")
    ms=int((hd-0.3)*1000)
    fc.append(f"anoisesrc=d=0.6:c=pink:a=0.5,highpass=f=400,afade=t=in:d=0.3,afade=t=out:st=0.3:d=0.3,adelay={ms}|{ms},aformat=sample_rates=44100:channel_layouts=stereo[wh]")
    fc.append("[ac][wh]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5[ao]")
    run(['ffmpeg','-nostdin','-v','error','-y']+ins+['-filter_complex',';'.join(fc),'-map','[vf]','-map','[ao]','-c:v','libx264','-preset','veryfast','-crf','19','-c:a','aac','-b:a','160k','-movflags','+faststart','-map_metadata','-1',W+f'out/{name}.mp4'])
    print(name,'total',round(total,1),'zoom',zoom_out)
if __name__=='__main__':
    build('t_zarplata',[('e.mp4',186.0,190.0),('e.mp4',163.8,174.6),('e.mp4',181.3,193.8)],10.0,(540,1310),text="ГАМОСУ ПЛАТЯТЬ\\N6 ТИСЯЧ ГРН")
    build('t_secret',[('e.mp4',231.1,235.5),('e.mp4',205.7,214.6),('e.mp4',220.6,235.9)],23.7,(540,1310),text="У ГАМОСА Є\\NСЕКРЕТНИЙ КАНАЛ")
