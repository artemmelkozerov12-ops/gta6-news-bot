import json,re,subprocess,sys
def prof(w):
    x=re.sub(r'[^\w*]','',w.lower())
    if '*' in x: return True
    return bool(re.match(r'^(бля|блят|бляд|ху[йяеию]|нах[уy]|пизд|еб[аеёиоуы]|ебат|ебал|ебан|гандон|залуп|мудак|сука|суки|сукин|шлюх|пидор|пидар)',x)) or x in('еб','ебь')
EX={'g3_kokos.mp4':[(22.95,23.83)]}
def run(n):
    W=json.load(open(n+'.words.json')); dur=float(subprocess.run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',n],capture_output=True,text=True).stdout)
    win=[]
    for i,(w,a,b) in enumerate(W):
        if prof(w):
            nxt=W[i+1][1] if i+1<len(W) else dur
            s=max(0,a-0.08); e=a+min(max(b-a,0.35),0.75)+0.05
            win.append((round(s,2),round(e,2),w))
    for (s,e) in EX.get(n,[]): win.append((s,e,'manual'))
    out=n.replace('.mp4','_bleep.mp4')
    if win:
        en='+'.join(f"between(t,{s},{e})" for s,e,_ in win)
        fc=f"[0:a]volume='if({en},0,1)':eval=frame,aformat=sample_rates=44100:channel_layouts=stereo[x];sine=f=1000:d={dur+1},volume=0.22,aformat=sample_rates=44100:channel_layouts=stereo,volume='if({en},1,0)':eval=frame[sn];[x][sn]amix=inputs=2:duration=first:normalize=0[ao]"
        subprocess.run(['ffmpeg','-nostdin','-v','error','-y','-i',n,'-filter_complex',fc,'-map','0:v','-map','[ao]','-c:v','copy','-c:a','aac','-b:a','160k','-movflags','+faststart',out],check=True)
    else:
        subprocess.run(['cp',n,out])
    print(n,len(win),'bleeps',[(s,e,w) for s,e,w in win])
for n in sys.argv[1:]: run(n)
