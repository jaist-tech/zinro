import json,time,http.cookiejar,urllib.request
from pathlib import Path
reports=[]
for language in ['zh','en']:
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def api(path,body=None):
        request=urllib.request.Request('http://127.0.0.1:7862/api/'+path,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
        with opener.open(request,timeout=10) as response:return json.load(response)
    api('bootstrap')
    api('start',{'provider':'custom','base_url':'http://127.0.0.1:8000/v1','model':'nemotron-3.5-lightning','rounds':1,'seed':6,'role':'占い師','language':language})
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        state=api('state')
        if state['done'] and not state['busy']:break
        if state['pending']:
            p=state['pending']; value=('我想听听大家夜间获得的线索。' if language=='zh' else 'I would like to hear what everyone learned last night.') if p['free_text'] else p['options'][0]
            api('reply',{'value':value,'revision':state['revision']})
        time.sleep(.4)
    speeches=[e['text'] for e in state['events'] if e['type']=='Speech']
    outcome=next((e for e in state['events'] if e['type']=='GameOver'),None)
    report={'language':language,'done':state['done'],'error':state['error'],'outcome':outcome,'speeches':speeches}
    reports.append(report);print(json.dumps(report,ensure_ascii=False),flush=True)
    assert state['done'] and not state['error'] and outcome
(Path(__file__).resolve().parents[2] / 'docs' / 'language-smoke.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2))
