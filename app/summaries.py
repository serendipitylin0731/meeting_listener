"""Bounded, evidence-preserving summarization of complete meeting transcripts."""
import math
from fastapi import HTTPException
from . import providers

CHUNK_BYTES=10000
MAX_CHUNKS=30
PARTIAL_BYTES=5000

def split_bytes(text,limit):
    part=[];size=0
    for char in text:
        n=len(char.encode('utf-8'))
        if part and size+n>limit:
            yield ''.join(part);part=[];size=0
        part.append(char);size+=n
    if part:yield ''.join(part)

def summary_plan(segments):
    if not segments:raise HTTPException(400,'请先完成转写')
    chunks=[];current=''
    for segment in segments:
        prefix=f'[{segment["id"][:8]} {segment["start_ms"]//1000}秒 {segment.get("recording_title","")[:80]} {segment["speaker"]}] '
        available=CHUNK_BYTES-len(prefix.encode())-1
        if available<100:raise HTTPException(400,'说话人名称过长')
        for piece in split_bytes(segment['text'],available):
            line=prefix+piece+'\n'
            if current and len((current+line).encode('utf-8'))>CHUNK_BYTES:
                chunks.append(current);current=''
            current+=line
    if current:chunks.append(current)
    if not chunks:raise HTTPException(400,'没有可总结的发言内容')
    if len(chunks)>MAX_CHUNKS:raise HTTPException(400,'本次转写超过自动纪要的处理上限')
    units=1
    if len(chunks)>1:
        count=len(chunks);units=count
        while count>3:
            count=math.ceil(count/3);units+=count
        units+=1
    return chunks,units

async def generate_summary_text(chunks):
    system=('你是会议纪要助手。依据原始发言生成中文 Markdown 会议纪要，包括概述、议题、决策、行动任务、风险和待确认问题。'
            '每项具体结论引用原文标识及时间，例如 [片段ID 30秒]；没有依据则标记待确认，不要编造。'
            '文末附一个 JSON 代码块，格式为 {"tasks":[{"title":"任务","owner":"负责人或空","due":"期限或空","source":"片段ID前8位"}]}，'
            '只抽取确实有明确行动的任务，无任务时为空数组。')
    async def call(instruction,content,max_tokens):
        result=await providers.chat([{'role':'system','content':instruction},{'role':'user','content':content}],max_tokens)
        if not isinstance(result,str) or not result.strip():raise RuntimeError('模型返回空纪要')
        return result.strip()
    if len(chunks)==1:return await call(system,chunks[0],2200)
    instruction=('请忠实整理这部分会议发言，保留所有重要决定、任务、未解决问题及每项对应的原始片段ID和秒数。'
                 '不猜测、不补充事实；保留原文证据标识以便最终汇总。')
    parts=[]
    for chunk in chunks:
        part=await call(instruction,chunk,600)
        if len(part.encode('utf-8'))>PARTIAL_BYTES:raise RuntimeError('中间纪要超过安全长度，请重试')
        parts.append(part)
    while len(parts)>3:
        reduced=[]
        for i in range(0,len(parts),3):
            part=await call(instruction,'\n\n'.join(parts[i:i+3]),600)
            if len(part.encode('utf-8'))>PARTIAL_BYTES:raise RuntimeError('中间纪要超过安全长度，请重试')
            reduced.append(part)
        parts=reduced
    return await call(system,'\n\n'.join(parts),2200)
