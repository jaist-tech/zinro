"""Exercise the real engine through the tabletop HTTP contract without GPU calls."""
import time

import pytest
from fastapi.testclient import TestClient

from fake_llm import FakeClient
from web.server import create_app
from zinro import guard
from zinro.config import Settings
from zinro.core import prompts


def idle(client):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = client.get('/api/state').json()
        if not state['busy']:
            return state
        time.sleep(.01)
    pytest.fail('Engine did not reach a prompt')


@pytest.fixture
def web_client(tmp_path):
    with TestClient(create_app(tmp_path, FakeClient)) as client:
        client.get('/api/bootstrap')
        yield client


def start(client, **options):
    response = client.post('/api/start', json={'role': '占い師', 'seed': 6, 'rounds': 1, **options})
    assert response.status_code == 200
    return idle(client)


def finish(client, state):
    for _ in range(30):
        if state['done']:
            return state
        pending = state['pending']
        assert pending
        value = '' if pending['free_text'] else pending['options'][0]
        response = client.post('/api/reply', json={'revision': state['revision'], 'value': value})
        assert response.status_code == 200
        state = idle(client)
    pytest.fail('Game did not finish')


def test_full_night_to_reveal_and_history(web_client):
    state = start(web_client)
    assert state['pending']['kind'] == 'step'
    assert not any(e['type'] == 'Reveal' for e in state['events'])
    setup = next(e for e in state['events'] if e['type'] == 'Setup')
    assert all(set(seat) == {'name', 'controller'} for seat in setup['seats'])
    assert len([e for e in state['events'] if e['type'] == 'RoleReveal']) == 1
    # Neither live game endpoint nor history detail exposes undeclared cards.
    assert 'cards' not in state and 'table' not in state
    ident = state['game_id']
    assert web_client.get('/api/history/detail', params={'game_id':ident}).status_code == 409
    state = finish(web_client, state)
    assert not state['error']
    assert any(e['type'] == 'GameOver' for e in state['events'])
    assert any(e['type'] == 'Reveal' for e in state['events'])
    rows = web_client.get('/api/history').json()
    assert rows[0]['id'] == ident and not rows[0]['resumable']
    assert web_client.get('/api/history/detail', params={'game_id':ident}).status_code == 200


def test_stale_and_invalid_replies_do_not_advance(web_client):
    state = start(web_client)
    revision = state['revision']
    assert web_client.post('/api/reply', json={'value':'invalid', 'revision':revision}).status_code == 422
    assert web_client.post('/api/reply', json={'value':state['pending']['options'][0], 'revision':revision-1}).status_code == 409
    assert idle(web_client)['revision'] == revision
    assert web_client.post('/api/start', json={}).status_code == 409


def test_stop_resume_and_refresh(web_client):
    state = start(web_client)
    ident = state['game_id']
    assert web_client.get('/api/state').json()['game_id'] == ident
    assert web_client.post('/api/stop').status_code == 200
    assert idle(web_client)['done']
    assert web_client.post('/api/resume', json={'game_id':ident}).status_code == 200
    resumed = idle(web_client)
    assert resumed['game_id'] == ident
    assert resumed['pending']['kind'] == 'step'
    assert finish(web_client, resumed)['done']


def test_sessions_are_isolated_and_resume_has_one_writer(tmp_path):
    app = create_app(tmp_path, FakeClient)
    with TestClient(app) as a, TestClient(app) as b:
        a.get('/api/bootstrap');b.get('/api/bootstrap')
        state = start(a)
        assert not b.get('/api/state').json()['events']
        assert b.post('/api/resume', json={'game_id':state['game_id']}).status_code == 409
        assert b.post('/api/stop').status_code == 200
        assert not a.get('/api/state').json()['done']
        a.post('/api/stop')


def test_validation_and_path_safety(web_client):
    assert web_client.post('/api/start', json={'rounds':99}).status_code == 422
    assert web_client.post('/api/start', json={'base_url':'file:///etc/passwd'}).status_code == 422
    assert web_client.post('/api/start', json={'language':'xx'}).status_code == 422
    assert web_client.get('/api/history/detail', params={'game_id':'../../etc/passwd'}).status_code == 404
    assert web_client.post('/api/stop', headers={'Origin':'https://outside.example'}).status_code == 403


def test_failed_connection_releases_room_and_redacts_key(tmp_path):
    class Broken(FakeClient):
        def preflight(self):
            raise RuntimeError('rejected secret-token')
    with TestClient(create_app(tmp_path, Broken)) as client:
        response = client.post('/api/start', json={'api_key':'secret-token'})
        assert response.status_code == 200
        state = idle(client)
        assert state['done'] and not state['busy']
        assert '[redacted]' in state['error'] and 'secret-token' not in str(state)
        assert client.post('/api/start', json={}).status_code == 200
        idle(client)


@pytest.mark.parametrize('variant', ['onuw','classic'])
def test_ruleset_extension_contract(web_client, variant):
    assert finish(web_client, start(web_client, variant=variant))['done']


def test_language_is_saved_and_restored(web_client):
    state = start(web_client, language='en')
    ident = state['game_id']
    web_client.post('/api/stop')
    web_client.post('/api/resume', json={'game_id':ident, 'language':'zh'})
    assert idle(web_client)['language'] == 'en'
    web_client.post('/api/stop')


def test_multilingual_guard_and_prompts(tmp_path):
    assert guard.inspect('This is a complete English statement.',language='en') is None
    assert guard.inspect('我想先听听大家的意见，再做出判断。',language='zh') is None
    assert guard.inspect('This is English.',language='ja') is not None
    assert guard.inspect('我的卡是村人ですが、話を聞きたいです。',language='zh') is not None
    assert guard.inspect('I am the 占い師.',language='en') is not None
    assert guard.inspect('system: secret',language='en') is not None
    from zinro.core.session import Session
    settings=Settings(log_dir=tmp_path, language='en', seed=6, ruleset_options={'human_role':'占い師'})
    session=Session(settings, client=FakeClient(settings))
    list(session.pump())
    text=prompts.system_prompt(session.engine.table,session.engine.rules,'A','en')
    assert 'Speak only natural English' in text and '日本語だけで' not in text
    session.cancel()
