import os
from tenacity import (
    retry,
    stop_after_attempt,
    wait_random_exponential,
)

from dataclasses import dataclass
from pydantic import BaseModel

if all([os.getenv(v) for v in ["LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"]]):
    from langfuse.openai import openai
else:
    import openai

from typing import ClassVar, Type

import time

LANGFUSE_SESSION_ID = str(time.time_ns())
DEFAULT_MAX_STEPS = 10

@retry(wait=wait_random_exponential(min=1, max=60), stop=stop_after_attempt(6))
def chat_completions(**kwargs):
    # TODO: better session id implementation for langfuse
    # TODO: better error logging
    response = openai.beta.chat.completions.parse(
        extra_headers={
            "HTTP-Referer": "https://fyx.me",
            "X-Title": "fyx.me",
        },
        metadata={"langfuse_session_id": LANGFUSE_SESSION_ID},
        **kwargs
    )

    return response.choices[0].message

@dataclass
class Model(object):
    model_name: str
    # TODO: add model parameters like p value etc

    def query(self, system, user, response_format):
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        resp = chat_completions(
            model=self.model_name,
            messages=messages,
            response_format=response_format,
        )
        return messages, resp, resp.parsed


