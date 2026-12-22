from __future__ import annotations

import json

import httpx
import pytest

from budian_harness.providers.anthropic_messages import AnthropicMessagesProvider
from budian_harness.providers.base import ChatRequest, Message, ProviderError
from budian_harness.providers.openai_responses import OpenAIResponsesProvider


ANTHROPIC_SSE = (
    "event: message_start\n"
    'data: {"type":"message_start","message":{"id":"msg_1","usage":'
    '{"input_tokens":5,"output_tokens":0,"cache_read_input_tokens":2}}}\n\n'
    "event: content_block_start\n"
    'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":'
    '{"type":"thinking_delta","thinking":"内部思考"}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":'
    '{"type":"text_delta","text":"你"}}\n\n'
    "event: content_block_delta\n"
    'data: {"type":"content_block_delta","index":0,"delta":'
    '{"type":"text_delta","text":"好"}}\n\n'
    "event: message_delta\n"
    'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},'
    '"usage":{"output_tokens":2}}\n\n'
    "event: message_stop\n"
    'data: {"type":"message_stop"}\n\n'
)


RESPONSES_SSE = (
    "event: response.created\n"
    'data: {"type":"response.created","response":{"id":"resp_1","status":"in_progress"}}\n\n'
    "event: response.output_text.delta\n"
    'data: {"type":"response.output_text.delta","item_id":"msg_1","delta":"你"}\n\n'
    "event: response.output_text.delta\n"
    'data: {"type":"response.output_text.delta","item_id":"msg_1","delta":"好"}\n\n'
    "event: response.completed\n"
    'data: {"type":"response.completed","response":{"id":"resp_1","status":"completed",'
    '"usage":{"input_tokens":4,"output_tokens":2,"total_tokens":6}}}\n\n'
)


@pytest.mark.asyncio
async def test_anthropic_messages_contract_and_sse_parsing():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=ANTHROPIC_SSE.encode(),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="claude-haiku-5-5",
        messages=[
            Message(role="system", content="规则一"),
            Message(role="system", content="规则二"),
            Message(role="user", content="你好"),
        ],
        session_id="ses_abc",
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert captured["url"].endswith("/anthropic/v1/messages")
    assert captured["headers"]["x-api-key"] == "test-key"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["headers"]["user-agent"] == "budian-harness/1.0"
    assert captured["headers"]["x-opencode-session"] == "ses_abc"

    assert captured["body"]["model"] == "claude-haiku-5-5"
    assert captured["body"]["max_tokens"] == 4096
    assert captured["body"]["stream"] is True
    assert captured["body"]["system"] == [{
        "type": "text",
        "text": "规则一\n\n规则二",
        "cache_control": {"type": "ephemeral"},
    }]
    assert captured["body"]["messages"] == [{"role": "user", "content": "你好"}]

    assert "".join(c.text or "" for c in chunks if c.type == "text") == "你好"
    assert [c.text for c in chunks if c.type == "reasoning"] == ["内部思考"]

    usage = [c.usage for c in chunks if c.type == "usage"][-1]
    # Anthropic 的 input_tokens 不含缓存；统计口径的 prompt_tokens 是「全部输入」，
    # 所以 = 5 + cache_read 2 = 7（缓存命中率才不会被算错）。
    assert usage["prompt_tokens"] == 7
    assert usage["completion_tokens"] == 2
    assert usage["total_tokens"] == 9
    assert usage["cache_read_input_tokens"] == 2
    assert usage["prompt_tokens_details"]["cached_tokens"] == 2

    assert chunks[-1].type == "done"
    assert chunks[-1].finish_reason == "end_turn"


@pytest.mark.asyncio
async def test_anthropic_thinking_deltas_are_not_duplicated_into_text():
    sse = (
        'data: {"type":"content_block_delta","index":0,"delta":'
        '{"type":"thinking_delta","thinking":"甲"}}\n\n'
        'data: {"type":"content_block_delta","index":0,"delta":'
        '{"type":"thinking_delta","thinking":"乙"}}\n\n'
        'data: {"type":"content_block_delta","index":0,"delta":'
        '{"type":"text_delta","text":"答"}}\n\n'
        'data: {"type":"message_stop"}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse.encode())

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="test-key", client=client)
    request = ChatRequest(model="claude-haiku-5-5", messages=[], session_id="ses_think")

    chunks = [chunk async for chunk in provider.stream(request)]

    assert [c.text for c in chunks if c.type == "reasoning"] == ["甲", "乙"]
    assert [c.text for c in chunks if c.type == "text"] == ["答"]


@pytest.mark.asyncio
async def test_anthropic_uses_request_max_tokens():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=b'data: {"type":"message_stop"}\n\n',
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="claude-haiku-5-5",
        messages=[Message(role="user", content="hi")],
        session_id="ses_1",
        max_tokens=123,
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert captured["body"]["max_tokens"] == 123
    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_anthropic_401_is_not_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            content=b'{"type":"error","error":{"type":"authentication_error","message":"bad key"}}',
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = AnthropicMessagesProvider(api_key="bad", client=client)
    request = ChatRequest(model="claude-haiku-5-5", messages=[], session_id="ses_1")

    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(request)]
    assert caught.value.status_code == 401
    assert caught.value.retryable is False


@pytest.mark.asyncio
async def test_openai_responses_contract_and_sse_parsing():
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=RESPONSES_SSE.encode(),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="gpt-6-luna",
        messages=[
            Message(role="system", content="系统规则"),
            Message(role="user", content="你好"),
        ],
        session_id="ses_def",
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert captured["url"].endswith("/openai/v1/responses")
    assert captured["headers"]["authorization"] == "Bearer test-key"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["headers"]["user-agent"] == "budian-harness/1.0"
    assert captured["headers"]["x-opencode-session"] == "ses_def"

    assert captured["body"]["model"] == "gpt-6-luna"
    assert captured["body"]["stream"] is True
    assert captured["body"]["instructions"] == "系统规则"
    assert captured["body"]["input"] == [{"role": "user", "content": "你好"}]

    assert "".join(c.text or "" for c in chunks if c.type == "text") == "你好"

    usage = [c.usage for c in chunks if c.type == "usage"][-1]
    assert usage["input_tokens"] == 4
    assert usage["output_tokens"] == 2
    assert usage["total_tokens"] == 6
    assert usage["prompt_tokens"] == 4
    assert usage["completion_tokens"] == 2

    assert chunks[-1].type == "done"


@pytest.mark.asyncio
async def test_openai_responses_reasoning_deltas_and_usage():
    """Responses 的 summary/reasoning_text 增量要转发，且终态 item 不能重复。"""

    sse = (
        'data: {"type":"response.reasoning_summary_text.delta","item_id":"rs_1",'
        '"output_index":0,"summary_index":0,"delta":"先想"}\n\n'
        'data: {"type":"response.reasoning_text.delta","item_id":"rs_1",'
        '"output_index":0,"content_index":0,"delta":"细节"}\n\n'
        'data: {"type":"response.output_text.delta","item_id":"msg_1","delta":"答案"}\n\n'
        'data: {"type":"response.output_item.done","output_index":0,"item":'
        '{"type":"reasoning","id":"rs_1","summary":[{"type":"summary_text","text":"先想"}],'
        '"content":[{"type":"reasoning_text","text":"细节"}]}}\n\n'
        'data: {"type":"response.completed","response":{"usage":{"input_tokens":3,'
        '"output_tokens":4,"total_tokens":7,"output_tokens_details":{"reasoning_tokens":2}}}}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse.encode())

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="test-key", client=client)
    request = ChatRequest(
        model="gpt-6-luna",
        messages=[Message(role="user", content="你好")],
        session_id="ses_reasoning",
    )

    chunks = [chunk async for chunk in provider.stream(request)]

    assert [c.text for c in chunks if c.type == "reasoning"] == ["先想", "细节"]
    assert "".join(c.text or "" for c in chunks if c.type == "text") == "答案"
    usage = next(c.usage for c in chunks if c.type == "usage")
    # Responses 原生字段 output_tokens_details.reasoning_tokens 需归一到
    # runtime 读取的 completion_tokens_details。
    assert usage["completion_tokens_details"]["reasoning_tokens"] == 2


@pytest.mark.asyncio
async def test_openai_responses_reasoning_item_without_deltas():
    """只发 output_item.done 的兼容实现：终态 reasoning summary 仍要产出 chunk。"""

    sse = (
        'data: {"type":"response.output_item.done","output_index":0,"item":'
        '{"type":"reasoning","id":"rs_2","summary":['
        '{"type":"summary_text","text":"只想一次"}]}}\n\n'
        'data: {"type":"response.completed","response":{}}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse.encode())

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="test-key", client=client)
    request = ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_item")

    chunks = [chunk async for chunk in provider.stream(request)]

    assert [c.text for c in chunks if c.type == "reasoning"] == ["只想一次"]


@pytest.mark.asyncio
async def test_openai_responses_401_is_not_retryable():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, content=b'{"error":{"message":"bad key"}}')

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="bad", client=client)
    request = ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_1")

    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(request)]
    assert caught.value.status_code == 401
    assert caught.value.retryable is False


@pytest.mark.asyncio
async def test_openai_responses_failed_event_raises():
    sse = (
        "event: response.failed\n"
        'data: {"type":"response.failed","response":{"id":"resp_1","status":"failed",'
        '"error":{"message":"boom"}}}\n\n'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=sse.encode(),
            headers={"content-type": "text/event-stream"},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = OpenAIResponsesProvider(api_key="test-key", client=client)
    request = ChatRequest(model="gpt-6-luna", messages=[], session_id="ses_1")

    with pytest.raises(ProviderError) as caught:
        _ = [chunk async for chunk in provider.stream(request)]
    assert "boom" in str(caught.value)
    assert caught.value.retryable is False

@pytest.mark.asyncio
async def test_responses_tool_roundtrip_and_image_effort():
    sse = ('data: {"type":"response.output_item.done","output_index":1,"item":{"type":"function_call","call_id":"call_1","name":"read_file","arguments":"{\\"path\\":\\"a\\"}"}}\n\n'
           'data: {"type":"response.completed","response":{}}\n\n')
    captured = {}
    def handler(request):
        captured['body'] = json.loads(request.content)
        return httpx.Response(200, content=sse)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenAIResponsesProvider(api_key='key', client=client)
        req = ChatRequest(model='gpt-6-luna', session_id='s', effort='none', messages=[
            Message(role='user',content=[{'type':'text','text':'hi'},{'type':'image_url','image_url':{'url':'data:image/png;base64,AA=='}}]),
            Message(role='assistant',content='',tool_calls=[{'id':'call_0','function':{'name':'read_file','arguments':'{}'}}]),
            Message(role='tool',content='done',tool_call_id='call_0'),
        ], tools=[{'type':'function','function':{'name':'read_file','parameters':{'type':'object'}}}])
        chunks = [c async for c in provider.stream(req)]
    body = captured['body']
    assert body['reasoning'] == {'effort':'none'}
    assert body['input'][0]['content'][1] == {'type':'input_image','image_url':'data:image/png;base64,AA=='}
    assert body['input'][1]['type'] == 'function_call'
    assert body['input'][2] == {'type':'function_call_output','call_id':'call_0','output':'done'}
    assert body['tools'][0]['name'] == 'read_file'
    call = next(c.tool_call for c in chunks if c.type == 'tool_call')
    assert call['id'] == 'call_1' and json.loads(call['function']['arguments']) == {'path':'a'}


@pytest.mark.asyncio
async def test_anthropic_tool_roundtrip_and_image_effort():
    events = [
        {'type':'content_block_start','index':1,'content_block':{'type':'tool_use','id':'call_1','name':'read_file','input':{}}},
        {'type':'content_block_delta','index':1,'delta':{'type':'input_json_delta','partial_json':'{"path":"a"}'}},
        {'type':'content_block_stop','index':1}, {'type':'message_stop'},
    ]
    captured = {}
    def handler(request):
        captured['body'] = json.loads(request.content); captured['headers'] = dict(request.headers)
        return httpx.Response(200, content=''.join('data: '+json.dumps(e)+'\n\n' for e in events))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = AnthropicMessagesProvider(api_key='key',client=client,bearer_auth=True)
        req = ChatRequest(model='claude-haiku-5-5',session_id='s',effort='high',messages=[
            Message(role='user',content=[{'type':'text','text':'hi'},{'type':'image_url','image_url':{'url':'data:image/png;base64,AA=='}}]),
            Message(role='assistant',content='',tool_calls=[{'id':'call_0','function':{'name':'read_file','arguments':'{}'}}]),
            Message(role='tool',content='done',tool_call_id='call_0'),
        ],tools=[{'type':'function','function':{'name':'read_file','parameters':{'type':'object'}}}])
        chunks = [c async for c in provider.stream(req)]
    body=captured['body']
    assert captured['headers']['authorization'] == 'Bearer key'
    assert body['output_config'] == {'effort':'high'}
    assert body['messages'][0]['content'][1]['source']['data'] == 'AA=='
    assert body['messages'][1]['content'][0]['type'] == 'tool_use'
    assert body['messages'][2]['content'][0]['type'] == 'tool_result'
    assert body['tools'][0]['input_schema'] == {'type':'object'}
    call=next(c.tool_call for c in chunks if c.type == 'tool_call')
    assert call['id'] == 'call_1' and json.loads(call['function']['arguments']) == {'path':'a'}

def test_multimodal_tool_results_convert_to_provider_formats():
    parts = [{'type': 'text', 'text': 'image'},
             {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,AA=='}}]
    req = ChatRequest(model='fixture', session_id='s', messages=[
        Message(role='assistant', content='', tool_calls=[{'id': 'call_1', 'function': {'name': 'read_image', 'arguments': '{}'}}]),
        Message(role='tool', content=parts, tool_call_id='call_1'),
    ])
    anthropic = AnthropicMessagesProvider(api_key='key')._body(req)
    blocks = anthropic['messages'][1]['content'][0]['content']
    assert blocks == [{'type': 'text', 'text': 'image'}, {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'AA=='}}]
    responses = OpenAIResponsesProvider(api_key='key')._body(req)
    assert responses['input'][1]['output'] == [
        {'type': 'input_text', 'text': 'image'},
        {'type': 'input_image', 'image_url': 'data:image/png;base64,AA=='},
    ]


@pytest.mark.asyncio
async def test_anthropic_tool_start_with_complete_input():
    events = [
        {'type':'content_block_start','index':0,'content_block':{'type':'tool_use','id':'call_1','name':'read_file','input':{'path':'a'}}},
        {'type':'content_block_stop','index':0}, {'type':'message_stop'},
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200,content=''.join('data: '+json.dumps(e)+'\n\n' for e in events)))) as client:
        provider=AnthropicMessagesProvider(api_key='key',client=client)
        chunks=[c async for c in provider.stream(ChatRequest(model='fixture',messages=[],session_id='s'))]
    call=next(c.tool_call for c in chunks if c.type=='tool_call')
    assert json.loads(call['function']['arguments']) == {'path':'a'}
