import asyncio, os, uuid
import httpx

ASR_URL='https://openspeech.bytedance.com/api/v3/auc/bigmodel/'
def asr_headers(task):
    key=os.getenv('DOUBAO_VOICE_API','').strip()
    if not key: raise RuntimeError('未配置豆包录音识别 API Key')
    return {'X-Api-Key':key,'X-Api-Resource-Id':'volc.seedasr.auc','X-Api-Request-Id':task,'X-Api-Sequence':'-1'}

async def submit_asr(task,url):
    body={'user':{'uid':'evidenceflow'},'audio':{'url':url,'format':'mp3'},'request':{'model_name':'bigmodel','enable_speaker_info':True,'show_utterances':True}}
    async with httpx.AsyncClient(timeout=30) as client:
        resp=await client.post(ASR_URL+'submit',headers=asr_headers(task),json=body)
    code=resp.headers.get('X-Api-Status-Code','')
    if resp.status_code!=200 or code!='20000000': raise RuntimeError(f'录音识别提交失败（HTTP {resp.status_code}，状态 {code}：{resp.headers.get("X-Api-Message", "请检查资源权限")}）')

async def query_asr(task):
    async with httpx.AsyncClient(timeout=30) as client:
        resp=await client.post(ASR_URL+'query',headers=asr_headers(task),json={})
    code=resp.headers.get('X-Api-Status-Code','')
    if resp.status_code!=200: raise ConnectionError(f'语音服务 HTTP {resp.status_code}')
    if code in ('20000001','20000002'): return None
    if code!='20000000': raise RuntimeError(f'录音识别失败（状态 {code}：{resp.headers.get("X-Api-Message", "未知错误")}）')
    return resp.json().get('result',{})

async def chat(messages,max_tokens=1500):
    key=os.getenv('DEEPSEEK_API','').strip()
    if not key: raise RuntimeError('未配置 DeepSeek API Key')
    payload={'model':os.getenv('DEEPSEEK_MODEL','deepseek-flash'),'messages':messages,'max_tokens':max_tokens,'temperature':0.2,'thinking':{'type':'disabled'}}
    async with httpx.AsyncClient(timeout=120) as client:
        resp=await client.post('https://api.deepseek.com/chat/completions',headers={'Authorization':f'Bearer {key}'},json=payload)
    if resp.status_code!=200: raise RuntimeError(f'DeepSeek 服务失败（HTTP {resp.status_code}）')
    content=resp.json()['choices'][0]['message']['content']
    if not isinstance(content,str) or not content.strip(): raise RuntimeError('DeepSeek 返回了空内容')
    return content
