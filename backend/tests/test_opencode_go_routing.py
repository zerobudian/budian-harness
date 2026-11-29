import pytest

from budian_harness.providers.base import ChatRequest, Chunk, Message, ProviderError
from budian_harness.providers.opencode_go import OpenCodeGoProvider
import budian_harness.providers.opencode_go as routing


@pytest.mark.asyncio
@pytest.mark.parametrize(('protocol','base','expected_path','auth'), [
    ('chat-completions','https://opencode.ai/inference/go/openai/v1','/chat/completions',False),
    ('responses','https://opencode.ai/inference/go/openai/v1','/responses',False),
    ('messages','https://opencode.ai/inference/go/anthropic/v1','/messages',True),
])
async def test_live_catalog_routes_by_model_protocol(monkeypatch, protocol, base, expected_path, auth):
    captured = {}
    class Adapter:
        def __init__(self, **kwargs): captured.update(kwargs)
        async def stream(self, request):
            captured['model'] = request.model
            captured['session'] = request.session_id
            yield Chunk(type='done')
    monkeypatch.setattr(routing, {'chat-completions':'OpenAIChatProvider','responses':'OpenAIResponsesProvider','messages':'AnthropicMessagesProvider'}[protocol], Adapter)
    provider = OpenCodeGoProvider(api_key='secret',base_url='https://opencode.ai/inference/go',user_agent='budian-harness/1.0',timeout=5)
    async def catalog(**kwargs):
        return ([{'id':'example','protocol':protocol,'base_url':base,'source':'live','efforts':['low','high']}], 'live')
    monkeypatch.setattr(provider.catalog,'list_models',catalog)
    request = ChatRequest(model='example',messages=[Message(role='user',content='hi')],session_id='stable-id',effort='high')
    assert [c.type async for c in provider.stream(request)] == ['done']
    assert captured['base_url'] == base and captured['model'] == 'example' and captured['session'] == 'stable-id'
    assert captured[{'chat-completions':'chat_path','responses':'responses_path','messages':'messages_path'}[protocol]] == expected_path
    if auth: assert captured['bearer_auth'] is True
    request.effort = 'max'
    with pytest.raises(ProviderError, match='unsupported effort'):
        _ = [c async for c in provider.stream(request)]


@pytest.mark.asyncio
async def test_catalog_cannot_send_key_to_another_host(monkeypatch):
    provider = OpenCodeGoProvider(api_key='secret',base_url='https://opencode.ai/inference/go',user_agent='test',timeout=5)
    async def catalog(**kwargs):
        return ([{'id':'example','protocol':'messages','base_url':'https://evil.test/v1','source':'live'}], 'live')
    monkeypatch.setattr(provider.catalog,'list_models',catalog)
    with pytest.raises(ProviderError, match='configured OpenCode host'):
        _ = [c async for c in provider.stream(ChatRequest(model='example',messages=[],session_id='s'))]

@pytest.mark.parametrize('protocol', ['responses', 'messages'])
def test_go_native_protocol_executes_tool_roundtrip(monkeypatch, tmp_path, protocol):
    import json
    import time
    import httpx
    from fastapi.testclient import TestClient
    from budian_harness.app import create_app
    from budian_harness.config import Settings
    from budian_harness.settings_store import MemorySecretStore

    requests = []
    def handle(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            if protocol == 'responses':
                events = [{'type':'response.output_item.done','output_index':0,'item':{'type':'function_call','call_id':'call_1','name':'write_file','arguments':json.dumps({'path':'roundtrip.txt','content':'verified'})}}, {'type':'response.completed','response':{}}]
            else:
                events = [{'type':'content_block_start','index':0,'content_block':{'type':'tool_use','id':'call_1','name':'write_file','input':{}}}, {'type':'content_block_delta','index':0,'delta':{'type':'input_json_delta','partial_json':json.dumps({'path':'roundtrip.txt','content':'verified'})}}, {'type':'content_block_stop','index':0}, {'type':'message_stop'}]
        else:
            events = ([{'type':'response.output_text.delta','delta':'done'}, {'type':'response.completed','response':{}}] if protocol == 'responses' else [{'type':'content_block_delta','index':0,'delta':{'type':'text_delta','text':'done'}}, {'type':'message_stop'}])
        return httpx.Response(200, content=''.join('data: '+json.dumps(e)+'\n\n' for e in events))

    fake_client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    name = 'OpenAIResponsesProvider' if protocol == 'responses' else 'AnthropicMessagesProvider'
    original = getattr(routing, name)
    class Adapter(original):
        def __init__(self, **kwargs): super().__init__(client=fake_client, **kwargs)
    monkeypatch.setattr(routing, name, Adapter)
    provider = OpenCodeGoProvider(api_key='secret',base_url='https://opencode.ai/inference/go',user_agent='test',timeout=5)
    async def catalog(**kwargs):
        return ([{'id':'fixture','protocol':protocol,'base_url':'https://opencode.ai/inference/go/'+('openai' if protocol == 'responses' else 'anthropic')+'/v1','source':'live','efforts':['high']}], 'live')
    monkeypatch.setattr(provider.catalog, 'list_models', catalog)
    settings = Settings(data_dir=tmp_path/'data',provider='mock',serve_ui=False,retry_attempts=1)
    with TestClient(create_app(settings,provider=provider,secrets=MemorySecretStore())) as client:
        sid=client.post('/api/sessions',json={'workspace':str(tmp_path),'mode':'full','model':'fixture','effort':'high'}).json()['id']
        assert client.post(f'/api/sessions/{sid}/messages',json={'text':'write it'}).status_code == 200
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            events=client.get(f'/api/sessions/{sid}/events').json()['events']
            if any(e['type'] in ('run.completed','run.failed') for e in events): break
            time.sleep(.01)
        assert any(e['type']=='run.completed' for e in events), events
        assert (tmp_path/'roundtrip.txt').read_text() == 'verified'
        assert len(requests) == 2
        if protocol == 'responses':
            assert any(item.get('type')=='function_call_output' for item in requests[1]['input'])
        else:
            assert any(isinstance(item['content'], list) and any(part.get('type')=='tool_result' for part in item['content']) for item in requests[1]['messages'])
