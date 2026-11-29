"""Bounded schema repair for offline work, not customer intent classification."""
import json

class StructuredOutputError(ValueError):
    def __init__(self,message,attempts):
        super().__init__(message)
        self.attempts=attempts

async def generate(provider, instruction, data, schema, model, max_tokens=2200, validator=None):
    messages=[{'role':'user','content':json.dumps(data,ensure_ascii=False)}]
    system=instruction+'\n返回符合schema的数据实例，不要返回schema本身，不加Markdown围栏。JSON schema: '+json.dumps(schema,ensure_ascii=False)
    attempts=[]
    for attempt in range(2):
        text=''
        async for e in provider.stream(system,messages,[],max_tokens,90):
            if e['type']=='text':text+=e['text']
        value=text.strip()
        if value.startswith('```') and value.endswith('```'):
            value='\n'.join(value.splitlines()[1:-1])
        try:
            result=model.model_validate_json(value)
            if validator:validator(result)
            return result
        except ValueError as exc:
            attempts.append({'output':text,'validation_error':str(exc)})
            if attempt:raise StructuredOutputError(str(exc),attempts) from exc
            messages += [{'role':'assistant','content':text},{'role':'user','content':'结构校验没有通过，请仅修正格式或枚举，不能扩大原始证据范围：'+str(exc)[:1200]}]
    raise RuntimeError('Unreachable')
