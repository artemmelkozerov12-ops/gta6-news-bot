import sys,json,subprocess,numpy as np
from faster_whisper import WhisperModel
m=WhisperModel('medium',device='cpu',compute_type='int8',cpu_threads=8)
for n in sys.argv[1:]:
    raw=subprocess.run(['ffmpeg','-nostdin','-v','error','-i',n+'.mp4','-ac','1','-ar','16000','-f','f32le','-'],capture_output=True).stdout
    au=np.frombuffer(raw,dtype=np.float32)
    seg,info=m.transcribe(au,language='ru',word_timestamps=True,vad_filter=True,condition_on_previous_text=False,beam_size=1,initial_prompt='Стрим, разговорный русский и украинский язык, мат.')
    out=[{'s':s.start,'e':s.end,'t':s.text,'w':[(w.word,w.start,w.end) for w in s.words]} for s in seg]
    json.dump(out,open(n+'m.json','w'),ensure_ascii=False)
    print('==',n,flush=True)
    for o in out: print(f"{o['s']:.1f}-{o['e']:.1f} {o['t']}",flush=True)
