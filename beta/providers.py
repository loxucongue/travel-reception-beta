"""Provider-native SSE normalized into text/tool/usage events; no model secrets in DB."""
import json
import math
from contextlib import AsyncExitStack, asynccontextmanager
import os
from functools import lru_cache
from threading import Lock

import httpx


_tls_lock = Lock()


@lru_cache(maxsize=1)
def _trust_context(cafile, capath):
    # httpx still applies its normal verification rules, including custom roots.
    # Reuse trust material only, never sessions, headers, cookies or credentials.
    return httpx.create_ssl_context()


def model_tls_context():
    with _tls_lock:
        return _trust_context(os.getenv("SSL_CERT_FILE"), os.getenv("SSL_CERT_DIR"))


class ModelUnavailable(RuntimeError):
    pass


AUTHORIZED_MODEL = 'deepseek-flash'


def sampling_temperature(configuration):
    value = configuration.get('temperature')
    if value is not None and (type(value) not in (int, float) or
                              not math.isfinite(value) or not 0 <= value <= 2):
        raise ModelUnavailable('Temperature must be a finite number between 0 and 2')
    return value


def require_authorized_model(configuration):
    """Spending permission, not a semantic filter or a model fallback."""
    if configuration.get('model') != AUTHORIZED_MODEL:
        raise ModelUnavailable('当前仅授权 DeepSeek Flash；旧模型配置只保留历史记录，请编译新的 Flash 版本')


def configurations():
    # Environment contains JSON profiles and environment variable names, never client supplied URLs.
    return json.loads(os.getenv("MODEL_PROFILES", "{}"))


def available():
    return [{"id": key, "model": value.get("model"), "protocol": value.get("protocol"),
             "configured": bool(os.getenv(value.get("key_env", ""))),
             "paid_enabled": os.getenv("PAID_MODELS_ENABLED") == "true"}
            for key, value in configurations().items() if value.get('model') == AUTHORIZED_MODEL]


def public_profile(profile):
    value=configurations().get(profile)
    if not value:return None
    # Credential material may rotate without changing the declared model.
    return {'profile':profile,**{k:value.get(k) for k in
        ('model','protocol','base_url','thinking','reasoning_effort','temperature')}}


def verify_profile(provider, profile, expected):
    if expected and hasattr(provider, 'cfg'):
        actual = {'profile':profile, **{k:provider.cfg.get(k) for k in
                  ('model','protocol','base_url','thinking','reasoning_effort','temperature')}}
        if actual != expected:
            raise ModelUnavailable('Model profile changed; compile a new version')


def release_provider(factory, snapshot):
    """Bind reception and background work to the same frozen release settings."""
    profile = snapshot['config']['provider']
    provider = factory(profile)
    if isinstance(provider, Provider) and not snapshot.get('model_spec'):
        raise ModelUnavailable('Model settings were not frozen; compile a new version before paid execution')
    verify_profile(provider, profile, snapshot.get('model_spec'))
    return provider


@asynccontextmanager
async def _open_model_stream(client, url, headers, body):
    """Only retry connection establishment. Never replay an accepted POST or stream."""
    async with AsyncExitStack() as stack:
        for attempt in range(3):
            try:
                response = await stack.enter_async_context(
                    client.stream("POST", url, headers=headers, json=body))
                break
            except (httpx.ConnectTimeout, httpx.ConnectError):
                if attempt == 2:
                    raise
        # Keep consumption outside the retry block, even before the first token.
        yield response


class Provider:
    def __init__(self, profile, *, request_observer=None):
        # Explicit diagnostic injection only; ordinary reception stores no bodies.
        self.request_observer = request_observer
        if os.getenv("PAID_MODELS_ENABLED") != "true":
            raise ModelUnavailable("付费模型调用未启用。当前可维护资料、标注及运行免费回归；不能将占位回复作为模型效果。")
        self.cfg = configurations().get(profile)
        if not self.cfg or not os.getenv(self.cfg.get("key_env", "")):
            raise ModelUnavailable("模型未配置，不能执行真实模型演练")
        require_authorized_model(self.cfg)

    async def stream(self, system, messages, tools, max_tokens, timeout, *, allow_tools=True):
        from beta.budget import reserve, settle
        c = self.cfg
        # Background tasks may copy settings. Recheck before reservation or HTTP.
        require_authorized_model(c)
        temperature = sampling_temperature(c)
        usages = []
        completed = False
        output_truncated = False
        protocol_fault = False
        pending_text = ''
        key = os.environ[c["key_env"]]
        anthropic = c.get("protocol") == "anthropic"
        if anthropic:
            converted = []
            for m in messages:
                if m["role"] == "tool":
                    converted.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"]}]})
                elif m.get("tool_calls"):
                    blocks = ([{"type": "text", "text": m["content"]}] if m.get("content") else [])
                    blocks += [{"type": "tool_use", "id": t["id"], "name": t["function"]["name"], "input": json.loads(t["function"]["arguments"])} for t in m["tool_calls"]]
                    converted.append({"role": "assistant", "content": blocks})
                else:
                    converted.append(m)
            body = {"model": c["model"], "max_tokens": max_tokens, "stream": True,
                    "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}], "messages": converted,
                    "tools": [{"name": t["function"]["name"], "description": t["function"]["description"], "input_schema": t["function"]["parameters"]} for t in tools]}
            if not allow_tools: body['tool_choice'] = {'type': 'none'}
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
            path = "/messages"
        else:
            body = {"model": c["model"], "max_tokens": max_tokens, "stream": True,
                    "stream_options": {"include_usage": True}, "messages": [{"role": "system", "content": system}, *messages]}
            if tools:
                body["tools"] = tools
            if not tools or not allow_tools:
                body['tool_choice'] = 'none'
            if c.get('thinking') in ('disabled','enabled'):
                body['thinking'] = {'type':c['thinking']}
            if c.get('thinking')=='enabled':body['reasoning_effort']=c.get('reasoning_effort','low')
            elif temperature is not None:body['temperature']=temperature
            headers = {"Authorization": f"Bearer {key}"}
            path = "/chat/completions"
        if self.request_observer is not None:
            from copy import deepcopy
            observed = deepcopy(body)
            # Provider reasoning continuations are ephemeral, not audit content.
            for message in observed.get('messages', []):
                message.pop('reasoning_content', None)
            self.request_observer(observed)
        prices=c.get('prices_cny_million')
        # UTF-8 byte length plus framing is a conservative text-token bound.
        amount=None
        if prices:
            amount=((len(json.dumps(body,ensure_ascii=False).encode('utf8'))+4096)*prices['input']+max_tokens*prices['output'])/1e6
        trust = model_tls_context()
        reservation=reserve(c, amount)
        calls = {}
        response_metadata = set()
        reasoning = '' # Ephemeral provider continuation; never an audit/log field.
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10), verify=trust) as client:
            async with _open_model_stream(client, c["base_url"].rstrip("/") + path, headers, body) as response:
                if response.status_code >= 400:
                    # Do not include credentials/request bodies in error logs.
                    raise ModelUnavailable(f"Model HTTP {response.status_code}")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    raw = line[5:].strip()
                    if raw == "[DONE]":
                        completed = True
                        break
                    event = json.loads(raw)
                    header=event.get('message',{}) if anthropic else event
                    returned_model=header.get('model')
                    response_id=header.get('id')
                    identity=(returned_model,response_id)
                    if all(v is None or isinstance(v,str) for v in identity) and any(identity) and identity not in response_metadata:
                        response_metadata.add(identity)
                        yield {'type':'model_metadata','metadata':{'requested_model':c['model'],
                            'returned_model':returned_model,'response_id':response_id}}
                    if anthropic:
                        typ = event.get("type")
                        if typ == "content_block_start" and event["content_block"]["type"] == "tool_use":
                            b = event["content_block"]
                            calls[event["index"]] = {"id": b["id"], "name": b["name"], "arguments": ""}
                        if typ == "content_block_delta":
                            delta = event["delta"]
                            if delta.get("text"):
                                yield {"type": "text", "text": delta["text"]}
                            if "partial_json" in delta:
                                calls[event["index"]]["arguments"] += delta["partial_json"]
                        if typ == "content_block_stop" and event["index"] in calls:
                            yield {"type": "tool", **calls.pop(event["index"])}
                        if typ == "message_start":
                            usages.append(event["message"].get("usage", {}))
                            yield {"type": "usage", "usage": event["message"].get("usage", {})}
                        if typ == "message_delta":
                            if event.get("delta", {}).get("stop_reason") == "max_tokens":
                                raise ModelUnavailable("Model output truncated")
                            usages.append(event.get("usage", {}))
                            yield {"type": "usage", "usage": event.get("usage", {})}
                        if typ == "message_stop":
                            completed = True
                        if typ == "error":
                            raise ModelUnavailable("Provider stream error")
                    else:
                        if event.get("usage"):
                            usages.append(event["usage"])
                            yield {"type": "usage", "usage": event["usage"]}
                        if any(choice.get('finish_reason')=='length' for choice in event.get('choices', [])):
                            output_truncated=True
                            calls.clear()
                            reasoning=''
                        if output_truncated or protocol_fault:
                            # The final usage-only frame may follow the length
                            # marker. Drain this same bounded HTTP stream for
                            # accounting, but never emit truncated tool calls or
                            # accept its answer. No retry or extra request.
                            continue
                        for choice in event.get("choices", []):
                            delta = choice.get("delta", {})
                            reasoning += delta.get('reasoning_content') or ''
                            if delta.get("content"):
                                # A serialized tool envelope in text is a malformed
                                # frame, never a message or an executable call.
                                chunk = pending_text + delta["content"]
                                if '<｜｜DSML｜｜' in chunk or '</｜｜DSML｜｜' in chunk:
                                    protocol_fault=True
                                    calls.clear()
                                    pending_text=''
                                    break
                                tail=chunk[chunk.rfind('<'):] if '<' in chunk else ''
                                pending_text=tail if ('<｜｜DSML｜｜'.startswith(tail)
                                                       or '</｜｜DSML｜｜'.startswith(tail)) else ''
                                visible=chunk[:len(chunk)-len(pending_text)]
                                if visible:
                                    yield {"type":"text","text":visible}
                            for t in delta.get("tool_calls", []):
                                acc = calls.setdefault(t["index"], {"id": "", "name": "", "arguments": ""})
                                acc["id"] += t.get("id", "")
                                acc["name"] += t.get("function", {}).get("name", "")
                                acc["arguments"] += t.get("function", {}).get("arguments", "")
        if not completed:
            raise ModelUnavailable("Provider stream ended without completion; response not committed")
        settle(reservation, usages, c)
        if output_truncated:
            raise ModelUnavailable("模型输出被截断，本轮未完成")
        if protocol_fault:
            raise ModelUnavailable("Invalid tool envelope in message stream")
        if pending_text:
            yield {"type":"text","text":pending_text}
        if reasoning and calls:yield {'type':'continuation','data':{'reasoning_content':reasoning}}
        for call in calls.values():
            yield {"type": "tool", **call}
