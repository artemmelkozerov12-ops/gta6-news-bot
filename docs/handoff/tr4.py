import sys,json,subprocess,numpy as np
from faster_whisper import WhisperModel
m=WhisperModel('medium',device='cpu',compute_type='int8',cpu_threads=8)
P='Стрим, разговорный русский и украинский, много мата: блядь, блять, нахуй, хуй, пиздец, сука, гандон, ебать, нахрен.'
for n in sys.argv[1:]:
    raw=subprocess.run(['ffmpeg','-nostdin','-v','error','-i',n,'-ac','1','-ar','16000','-f','f32le','-'],capture_output=True).stdout
    au=np.frombuffer(raw,dtype=np.float32)
    seg,_=m.transcribe(au,language='ru',word_timestamps=True,beam_size=5,initial_prompt=P,vad_filter=False,condition_on_previous_text=False)
    out=[(w.word.strip(),round(w.start,2),round(w.end,2)) for s in seg for w in s.words]
    json.dump(out,open(n+'.words.json','w'),ensure_ascii=False)
    print('==',n,flush=True); print(' '.join(f"{w}@{a}" for w,a,b in out),flush=True)
