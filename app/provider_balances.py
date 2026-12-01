"""Read-only provider balances for the developer billing page."""
import asyncio
import hashlib
import hmac
import json
import os
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import httpx

from .providers import FILE_RESOURCE, STREAM_RESOURCE
from .quota_report import quota_report

VOLC_HOST = 'open.volcengineapi.com'


def setting(name, default=''):
    return os.getenv(name, '').strip() or default


def quantity(value):
    if not isinstance(value, (str, float, int)) or isinstance(value, bool):
        raise ValueError('missing quantity')
    number = Decimal(str(value))
    if not number.is_finite() or abs(number.adjusted()) > 25:
        raise ValueError('invalid quantity')
    return number


def volc_headers(method, query, body, service, access, secret):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    region = setting('VOLCENGINE_REGION', 'cn-north-1')
    scope = f'{stamp[:8]}/{region}/{service}/request'
    digest = hashlib.sha256(body).hexdigest()
    headers = {'host': VOLC_HOST, 'x-content-sha256': digest, 'x-date': stamp}
    if body:
        headers['content-type'] = 'application/json'
    names = sorted(headers)
    signed = ';'.join(names)
    canonical_headers = ''.join(f'{name}:{headers[name]}\n' for name in names)
    canonical = '\n'.join([method, '/', query, canonical_headers, signed, digest])
    canonical_hash = hashlib.sha256(canonical.encode()).hexdigest()
    to_sign = f'HMAC-SHA256\n{stamp}\n{scope}\n{canonical_hash}'
    key = secret.encode()
    for part in scope.split('/'):
        key = hmac.digest(key, part.encode(), 'sha256')
    signature = hmac.new(key, to_sign.encode(), 'sha256').hexdigest()
    headers['Authorization'] = f'HMAC-SHA256 Credential={access}/{scope}, SignedHeaders={signed}, Signature={signature}'
    return headers


async def volc_result(client, action, version, service, payload=None):
    access, secret = setting('VOLCENGINE_ACCESS_KEY'), setting('VOLCENGINE_SECRET_KEY')
    if not access or not secret:
        raise MissingConfig('待配置火山引擎只读密钥')
    query = f'Action={action}&Version={version}'
    method = 'GET' if payload is None else 'POST'
    body = b'' if payload is None else json.dumps(payload, separators=(',', ':')).encode()
    response = await client.request(method, f'https://{VOLC_HOST}/?{query}', content=body,
                                    headers=volc_headers(method, query, body, service, access, secret))
    response.raise_for_status()
    return response.json()['Result']


class MissingConfig(Exception):
    pass


async def deepseek(client):
    key = setting('DEEPSEEK_API')
    if not key:
        raise MissingConfig('待配置 DeepSeek API Key')
    response = await client.get('https://api.deepseek.com/user/balance', headers={'Authorization': 'Bearer ' + key})
    response.raise_for_status()
    data = response.json()
    amounts = [{'value': format(quantity(row['total_balance']), 'f'), 'unit': row['currency']}
               for row in data['balance_infos'] if row['currency'] in ('CNY', 'USD')]
    return amounts, ('账号余额不足' if data.get('is_available') is False else '')


async def speech_packs(client, resource, project):
    result = await volc_result(client, 'ResourcePacksStatus', '2025-05-20', 'speech_saas_prod', {
        'ProjectName': project, 'ResourceIDs': [resource], 'Types': ['prepaid'], 'PageSize': 10, 'PageNumber': 1,
    })
    # TotalHarvests covers the full filtered result; Packs contains one page of instances.
    amounts = []
    total_minutes = None
    for row in result['TotalHarvests'] or []:
        if row['ResourceID'] != resource:
            continue
        unit = row['Unit']
        if not isinstance(unit, str) or not unit.strip():
            raise ValueError('missing unit')
        left = max(Decimal(0), quantity(row['PurchasedAmount']) - quantity(row['CurrentUsage']))
        unit = unit.strip()
        if unit.lower() in ('小时', '时', 'h', 'hour', 'hours'):
            minutes = left * 60
        elif unit.lower() in ('分钟', '分', 'min', 'minute', 'minutes'):
            minutes = left
        elif unit.lower() in ('秒', 's', 'second', 'seconds'):
            minutes = left / 60
        else:
            amounts.append({'value': format(left, 'f'), 'unit': unit})
            continue
        total_minutes = (total_minutes or Decimal(0)) + minutes
    if total_minutes is not None:
        amounts.insert(0, {'value': format(total_minutes.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP), 'f'),
                          'unit': '分钟'})
    return amounts, '' if amounts else '未查到该项目的预付资源包余额'


async def volc_wallet(client):
    result = await volc_result(client, 'QueryBalanceAcct', '2022-01-01', 'billing')
    return [{'value': format(quantity(result['AvailableBalance']), 'f'), 'unit': 'CNY'}], ''


async def read_balance(key, label, model, scope, query):
    amounts = []
    try:
        amounts, note = await query
        if not amounts and not note:
            note = '供应商未返回余额'
    except MissingConfig as exc:
        note = str(exc)
    except httpx.HTTPStatusError as exc:
        note = ('查询未获授权，请检查密钥及只读权限' if exc.response.status_code in (401, 403)
                else f'供应商查询失败（HTTP {exc.response.status_code}）')
    except httpx.RequestError:
        note = '暂时无法连接供应商'
    except (KeyError, ValueError, TypeError, InvalidOperation):
        note = '供应商未返回可识别的余额'
    return {'key': key, 'label': label, 'model': model, 'scope': scope, 'amounts': amounts, 'note': note}


async def provider_balances():
    async with httpx.AsyncClient(timeout=6, follow_redirects=False) as client:
        stream_project = setting('DOUBAO_STREAM_PROJECT', 'default')
        file_project = setting('DOUBAO_VOICE_PROJECT', 'default')
        model = setting('DEEPSEEK_MODEL','deepseek-flash')
        rows = await asyncio.gather(
            read_balance('chat', '会议问答与纪要', 'DeepSeek · ' + model,
                         '问答、纪要生成和改写共用账户余额', deepseek(client)),
            read_balance('stream', '实时转写', '豆包 · 流式识别', f'{stream_project} 项目 · 预付资源包',
                         speech_packs(client, STREAM_RESOURCE, stream_project)),
            read_balance('file', '录音转写', '豆包 · 文件识别', f'{file_project} 项目 · 预付资源包',
                         speech_packs(client, FILE_RESOURCE, file_project)),
            read_balance('wallet', '火山引擎账户', '按量付费', '同一账户下的服务共用余额', volc_wallet(client)),
        )
    report = await asyncio.to_thread(quota_report, model)
    return {'rows': rows, 'user_quota': report, 'checked_at': datetime.now(timezone.utc).isoformat()}
