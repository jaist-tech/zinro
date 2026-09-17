"""Same-origin API for the tabletop UI. Only UI-safe engine events cross this boundary."""
from __future__ import annotations

import copy
import os
import secrets
import threading
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from zinro.config import Settings, DEFAULT_MODEL, DEFAULT_OLLAMA_URL
from zinro.core.session import Session
from zinro.core import store
from zinro.llm import make_client
from zinro.rules import RULESETS
from zinro.rules.onuw import DECK_PRESETS

ROOT = Path(__file__).resolve().parent


class GameConfig(BaseModel):
    provider: str = 'ollama'
    base_url: str = DEFAULT_OLLAMA_URL
    model: str = DEFAULT_MODEL
    api_key: str = Field(default='', max_length=1000)
    variant: str = 'onuw'
    deck: str = '標準'
    role: str = ''
    rounds: int = Field(default=2, ge=1, le=4)
    seed: int | None = None
    language: str = 'ja'

    def settings(self, log_dir):
        if self.provider not in ('ollama', 'custom') or self.variant not in RULESETS:
            raise HTTPException(422, 'invalid_config')
        if self.language not in ('ja', 'zh', 'en'):
            raise HTTPException(422, 'invalid_language')
        parsed = urlsplit(self.base_url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username:
            raise HTTPException(422, 'invalid_url')
        options = {'human_role': self.role} if self.role else {}
        if self.variant == 'onuw':
            options['deck'] = self.deck
        return Settings(provider=self.provider, base_url=self.base_url, model=self.model,
                        api_key=self.api_key.strip() or None, ruleset=self.variant,
                        ruleset_options=options, talk_rounds=self.rounds, seed=self.seed,
                        language=self.language, log_dir=log_dir, timeout=90)


class Reply(BaseModel):
    value: str = Field(max_length=2000)
    revision: int


class Resume(GameConfig):
    game_id: str


class Room:
    def __init__(self):
        self.lock = threading.RLock()
        self.session = None
        self.events = []
        self.busy = False
        self.error = None
        self.revision = 0
        self.thread = None

    def snapshot(self):
        with self.lock:
            session = self.session
            return {'events': copy.deepcopy(self.events), 'busy': self.busy,
                    'error': self.error, 'revision': self.revision,
                    'done': bool(session and session.done),
                    'game_id': session.view.game_id if session else '',
                    'language': session.settings.language if session else 'ja',
                    'pending': session.pending.to_dict() if session and session.pending and not self.busy else None}

    def launch(self, iterator):
        self.busy = True
        self.error = None
        self.revision += 1

        def run():
            try:
                for event in iterator:
                    with self.lock:
                        payload = event.to_dict()
                        # Coalesce streaming chunks instead of retaining thousands of events.
                        if payload['type'] == 'SpeechDelta' and self.events and self.events[-1]['type'] == 'SpeechDelta' and self.events[-1]['speaker'] == payload['speaker']:
                            self.events[-1]['delta'] += payload['delta']
                        else:
                            self.events.append(payload)
                        self.revision += 1
            except Exception as exc:
                with self.lock:
                    message = str(exc)
                    key = self.session.settings.api_key or os.environ.get('ZINRO_API_KEY')
                    if key:
                        message = message.replace(key, '[redacted]')
                    self.error = message[:700]
                    self.session.cancel()
            finally:
                with self.lock:
                    self.busy = False
                    self.revision += 1
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()


def create_app(log_dir=None, client_factory=None):
    app = FastAPI(title='ZINRO Tabletop', docs_url=None, redoc_url=None)
    logs = Path(log_dir or os.environ.get('ZINRO_LOG_DIR', ROOT.parent / 'log'))
    rooms: dict[str, Room] = {}
    registry_lock = threading.RLock()
    names = {rid: role.name for cls in RULESETS.values() for rid, role in cls.roles.items()}

    @app.middleware('http')
    async def same_origin(request: Request, call_next):
        if request.method == 'POST':
            origin = request.headers.get('origin')
            if origin and urlsplit(origin).netloc != request.headers.get('host'):
                return Response(status_code=403)
        response = await call_next(request)
        if request.url.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    def room_for(request, response):
        ident = request.cookies.get('zinro_room')
        with registry_lock:
            if ident not in rooms:
                if len(rooms) >= 128:
                    raise HTTPException(503, 'room_limit')
                ident = secrets.token_urlsafe(32)
                rooms[ident] = Room()
                response.set_cookie('zinro_room', ident, httponly=True, samesite='strict', max_age=86400 * 30)
            return rooms[ident]

    def saved_game(ident):
        # Never let a user-supplied ID become an arbitrary filesystem path.
        matches = {s.id for s in store.list_games(logs, names)}
        if ident not in matches:
            raise HTTPException(404, 'game_not_found')
        return store.load(logs, ident)

    @app.get('/api/bootstrap')
    def bootstrap(request: Request, response: Response):
        room_for(request, response)
        return {'variants': {key: {'title': cls.title, 'roles': [r.name for r in cls.roles.values()]}
                             for key, cls in RULESETS.items()}, 'decks': DECK_PRESETS,
                'defaults': {'provider': 'ollama', 'base_url': DEFAULT_OLLAMA_URL, 'model': DEFAULT_MODEL}}

    @app.get('/api/state')
    def state(request: Request, response: Response):
        return room_for(request, response).snapshot()

    def start(config, request, response, resume=None):
        room = room_for(request, response)
        settings = config.settings(logs)
        with room.lock:
            if room.busy or (room.session and not room.session.done):
                raise HTTPException(409, 'game_active')
            try:
                client = client_factory(settings) if client_factory else None
                session = Session(settings, resume=resume, client=client)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            room.session, room.events = session, []
            room.launch(session.pump())
            return room.snapshot()

    @app.post('/api/start')
    def start_game(config: GameConfig, request: Request, response: Response):
        return start(config, request, response)

    @app.post('/api/reply')
    def reply(body: Reply, request: Request, response: Response):
        room = room_for(request, response)
        with room.lock:
            session = room.session
            if room.busy or not session or session.done or not session.pending or body.revision != room.revision:
                raise HTTPException(409, 'stale_reply')
            if not session.pending.free_text and body.value not in (session.pending.options or []):
                raise HTTPException(422, 'invalid_choice')
            room.launch(session.reply(body.value))
            return room.snapshot()

    @app.post('/api/stop')
    def stop(request: Request, response: Response):
        room = room_for(request, response)
        with room.lock:
            if room.session:
                room.session.cancel()
            room.revision += 1
            return room.snapshot()

    @app.post('/api/models')
    def models(config: GameConfig):
        settings = config.settings(logs)
        settings.timeout = 4
        try:
            return {'models': make_client(settings).available_models()}
        except Exception:
            raise HTTPException(502, 'connection_failed')

    @app.get('/api/history')
    def history():
        return [{'id': s.id, 'date': s.started_at, 'variant': s.ruleset,
                 'outcome': s.outcome, 'resumable': s.resumable, 'model': s.model}
                for s in store.list_games(logs, names)[:100]]

    @app.get('/api/history/detail')
    def history_detail(game_id: str):
        payload = saved_game(game_id)
        if payload.get('status') != store.STATUS_FINISHED:
            raise HTTPException(409, 'resume_to_view')
        return {'text': store.describe(payload, names)}

    @app.post('/api/resume')
    def resume(config: Resume, request: Request, response: Response):
        payload = saved_game(config.game_id)
        if payload.get('status') == store.STATUS_FINISHED:
            raise HTTPException(409, 'game_finished')
        # A saved game must have only one writer, even across browser sessions.
        with registry_lock:
            for room in rooms.values():
                with room.lock:
                    if room.session and (room.busy or not room.session.done) and room.session.view.game_id == config.game_id:
                        raise HTTPException(409, 'game_active')
            return start(config, request, response, store.open_game(logs, config.game_id))

    @app.get('/')
    def index():
        return FileResponse(ROOT / 'static' / 'index.html')

    app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')
    return app


app = create_app()


def main():
    import uvicorn
    uvicorn.run(app, host=os.environ.get('ZINRO_HOST', '0.0.0.0'), port=int(os.environ.get('ZINRO_PORT', '7862')))


if __name__ == '__main__':
    main()
