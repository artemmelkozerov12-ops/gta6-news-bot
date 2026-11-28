import sys,json,subprocess,numpy as np
from faster_whisper import WhisperModel
m=WhisperModel('small',device='cpu',compute_type='int8')
for n in sys.argv[1:]:
    raw=subprocess.run(['ffmpeg','-nostdin','-v','error','-i',n,'-ac','1','-ar','16000','-f','f32le','-'],capture_output=True).stdout
    au=np.frombuffer(raw,dtype=np.float32)
    seg,info=m.transcribe(au,language='ru',word_timestamps=True,vad_filter=True)
    out=[]
    for s in seg:
        out.append({'s':s.start,'e':s.end,'t':s.text,'w':[(w.word,w.start,w.end) for w in s.words]})
    json.dump(out,open(n+'.json','w'),ensure_ascii=False)
    print('==',n)
    for o in out: print(f"{o['s']:.1f}-{o['e']:.1f} {o['t']}")
