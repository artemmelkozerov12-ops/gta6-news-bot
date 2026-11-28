import sys,json,subprocess,numpy as np
from faster_whisper import WhisperModel
m=WhisperModel('medium',device='cpu',compute_type='int8',cpu_threads=8)
for n,(a,b) in {'a':(8,30),'a2':(85,110)}.items():
    src='a.mp4'
    raw=subprocess.run(['ffmpeg','-nostdin','-v','error','-ss',str(a),'-t',str(b-a),'-i',src,'-ac','1','-ar','16000','-f','f32le','-'],capture_output=True).stdout
    au=np.frombuffer(raw,dtype=np.float32)
    seg,info=m.transcribe(au,language='ru',word_timestamps=True,vad_filter=True,initial_prompt='Стрим, разговорный русский и украинский язык, мат.')
    out=[{'s':s.start+a,'e':s.end+a,'t':s.text,'w':[(w.word,w.start+a,w.end+a) for w in s.words]} for s in seg]
    json.dump(out,open(n+'m.json','w'),ensure_ascii=False)
    print('==',n)
    for o in out: print(f"{o['s']:.1f}-{o['e']:.1f} {o['t']}")
