"""Actionable argument errors stay distinct from execution outages."""
from pydantic import ValidationError


def tool_failure(exc):
    if hasattr(exc, 'tool_result'):
        return exc.tool_result
    if isinstance(exc, ValidationError):
        return {'status':'invalid_arguments','reason':'tool_parameters_failed_validation',
            'retryable':True,'state_changed':False,
            'fields':[{'path':list(e['loc']),'code':e['type'],'message':e['msg']}
                      for e in exc.errors(include_input=False,include_context=False,include_url=False)],
            'correction':'Correct the listed parameters using the tool schema. This is not a provider outage or missing business data.'}
    return {'status':'technical_failure','reason':str(exc)}


def invalid_json():
    return {'status':'invalid_arguments','reason':'invalid_json_parameters',
        'retryable':True,'state_changed':False,
        'correction':'Submit a complete JSON object matching this tool schema. No action has been executed.'}
