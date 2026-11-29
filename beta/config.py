import hashlib
import json

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Mode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    goal: str
    proactive_contact: bool = False
    response_style: str = '你在即时聊天中接待客人。先直接回答他眼前的问题，通常两三小段就够；客人主动要详细介绍、比较表或完整行程时再展开。资料目录供查阅，不需要逐项复述。是否追问由这轮实际需要决定，不把聊天变成连续问卷。'


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_rounds: int = Field(5, ge=1, le=8)
    timeout_seconds: int = Field(90, ge=10, le=180)
    max_output_tokens: int = Field(1800, ge=100, le=4096)
    daily_followups: int = Field(1, ge=0, le=1)
    timezone: str = "Asia/Taipei"
    quiet_start: int = Field(1, ge=0, le=23)
    quiet_end: int = Field(7, ge=0, le=23)

    @field_validator('timezone')
    @classmethod
    def valid_timezone(cls, value):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError('Unknown policy timezone') from exc
        return value


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
