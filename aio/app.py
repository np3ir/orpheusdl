"""FastAPI app. Run: uvicorn --factory aio.app:app_from_env"""
import json
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import i18n, naming, settingsfile
from .accounts import Accounts
from .apple import ALL_SERVICES, Apple
from .jobs import QUALITIES, JobQueue
from .qobuz_login import QobuzLoginError
from .security import LocalOnly

HERE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=HERE / 'templates')


class SettingsIn(BaseModel):
    quality: str = 'best'
    disabled_services: list[str] = []


class NamingIn(BaseModel):
    folders: str = ''
    names: str = ''


class JobIn(BaseModel):
    url: str
    quality: str = 'best'


def _job_out(job):
    return {'id': job.id, 'url': job.url, 'quality': job.quality, 'state': job.state,
            'progress': job.progress, 'summary': job.summary}


def create_app(data_dir: Path, music_dir: Path, abq_cmd: list[str], orpheus_cmd: list[str] = ('orpheus',),
               **queue_kwargs) -> FastAPI:
    data_dir, music_dir = Path(data_dir), Path(music_dir)
    config_dir = data_dir / 'config'

    @asynccontextmanager
    async def lifespan(app):
        queue_kwargs.setdefault('services', lambda: app.state.apple.services())
        app.state.queue = JobQueue(abq_cmd, music_dir=music_dir, log_dir=config_dir / 'logs',
                                   stage_dir=config_dir / 'staging', config_dir=config_dir,
                                   **queue_kwargs)
        yield
        app.state.queue.close()

    app = FastAPI(title='elvigilante-aio', docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.data_dir, app.state.music_dir = data_dir, music_dir
    app.state.accounts = Accounts(data_dir, list(orpheus_cmd))
    app.state.apple = Apple(data_dir)
    app.add_middleware(LocalOnly)
    app.mount('/static', StaticFiles(directory=HERE / 'static'), name='static')
    settings_path = config_dir / 'settings.json'

    def settings_of(section: str) -> dict:
        try:
            return (settingsfile.read(settings_path).get('global') or {}).get(section) or {}
        except (OSError, ValueError):
            return {}

    def abq_settings() -> dict:
        return settings_of('artist_best_quality')

    def render(request: Request, page: str, **extra):
        lang = i18n.pick_lang(request.query_params.get('lang'), request.headers.get('accept-language'))
        texts = i18n.TEXT[lang]
        cfg = abq_settings()
        ctx = {'lang': lang, 'other_lang': 'en' if lang == 'es' else 'es', 'page': page,
               't': texts.__getitem__, 'version': os.environ.get('AIO_VERSION', 'dev'),
               'texts_json': json.dumps(texts, ensure_ascii=False).replace('</', '<\\/'),
               'quality': cfg.get('default_quality', 'best'),
               'disabled': cfg.get('disabled_services') or [], **extra}
        return templates.TemplateResponse(request, page + '.html', ctx)

    @app.get('/', response_class=HTMLResponse)
    def home(request: Request):
        # Qobuz sends the browser back here with a one-time code; the redirect takes it out of the address.
        code = request.query_params.get('code_autorisation') or request.query_params.get('code')
        if code:
            return RedirectResponse(f'/cuentas?qobuz={app.state.accounts.qobuz_finish(code) or "ok"}', 303)
        st = app.state.accounts.status()
        any_account = any(st[s] == 'ok' for s in ('tidal', 'qobuz', 'deezer')) or \
            app.state.apple.status() == 'logged_in'
        return render(request, 'inicio', any_account=any_account)

    @app.get('/cuentas', response_class=HTMLResponse)
    def accounts_page(request: Request):
        result = request.query_params.get('qobuz', '')
        reason = result if result in ('qobuz_expired', 'qobuz_refused', 'qobuz_no_subscription') else ''
        return render(request, 'cuentas', qobuz_ok=result == 'ok', qobuz_reason=reason)

    @app.get('/apple', response_class=HTMLResponse)
    def apple_page(request: Request):
        return render(request, 'apple')

    @app.get('/ajustes', response_class=HTMLResponse)
    def settings_page(request: Request):
        folders, names = naming.split(settings_of('formatting').get(naming.SETTING))
        return render(request, 'ajustes', naming=naming, groups=[
            ('folders', naming.FOLDERS, folders, naming.FOLDER_PIECES), ('names', naming.NAMES, names, naming.NAME_PIECES)])

    @app.get('/api/settings')
    def get_settings():
        cfg = abq_settings()
        return {'quality': cfg.get('default_quality', 'best'),
                'disabled_services': cfg.get('disabled_services') or []}

    @app.post('/api/settings')
    def save_settings(body: SettingsIn):
        if body.quality not in QUALITIES:
            raise HTTPException(400, 'unknown quality')
        off = [s for s in ALL_SERVICES if s in body.disabled_services]
        if len(off) == len(ALL_SERVICES):
            raise HTTPException(400, 'at least one service must stay on')

        def change(s):
            cfg = s.setdefault('global', {}).setdefault('artist_best_quality', {})
            cfg['default_quality'], cfg['disabled_services'] = body.quality, off
        settingsfile.update(settings_path, change)
        return {'ok': True}

    @app.post('/api/naming')
    def save_naming(body: NamingIn):
        try:
            template = naming.join(body.folders, body.names)
        except ValueError as e:
            raise HTTPException(400, str(e))
        settingsfile.update(settings_path, lambda s: s.setdefault('global', {}).setdefault('formatting', {})
                            .update({naming.SETTING: template}))
        return {'ok': True}

    @app.get('/health')
    def health():
        return {'ok': True}

    @app.post('/api/jobs')
    def submit(body: JobIn):
        try:
            return {'id': app.state.queue.submit(body.url, body.quality)}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get('/api/jobs')
    def jobs():
        q = app.state.queue
        return {'preparing': q.preparing, 'jobs': [_job_out(j) for j in q.list()]}

    @app.get('/api/jobs/{job_id}')
    def job(job_id: str):
        j = app.state.queue.get(job_id)
        if j is None:
            raise HTTPException(404, 'no such job')
        return _job_out(j)

    @app.post('/api/jobs/{job_id}/cancel')
    def cancel(job_id: str):
        if not app.state.queue.cancel(job_id):
            raise HTTPException(409, 'nothing to cancel')
        return {'ok': True}

    @app.get('/api/accounts')
    def accounts_status():
        return app.state.accounts.status()

    @app.post('/api/accounts/tidal/start')
    def tidal_start():
        try:
            return app.state.accounts.tidal_start()
        except RuntimeError as e:
            raise HTTPException(502, str(e))

    @app.get('/api/accounts/tidal/poll')
    def tidal_poll():
        return {'state': app.state.accounts.tidal_poll()}

    @app.post('/api/accounts/qobuz/start')
    def qobuz_start(request: Request):
        try:
            return {'url': app.state.accounts.qobuz_start(f'http://localhost:{request.url.port or 80}')}
        except QobuzLoginError as e:
            raise HTTPException(502, str(e))

    @app.post('/api/accounts/{service}')
    def save_account(service: str, body: dict):
        a = app.state.accounts
        if service not in ('deezer', 'spotify'):
            raise HTTPException(404, 'unknown service')
        fields = {'deezer': ('email', 'password', 'arl'),
                  'spotify': ('username', 'client_id', 'client_secret')}[service]
        values = {k: str(body.get(k) or '') for k in fields}
        getattr(a, f'save_{service}')(**values)
        ok, message = a.check(service)
        return {'state': 'ok' if ok else 'error', 'message': '' if ok else message}

    @app.get('/api/apple')
    def apple_status():
        return {'state': app.state.apple.status()}

    @app.post('/api/apple/login')
    def apple_login(body: dict):
        return {'state': app.state.apple.login(str(body.get('apple_id') or ''), str(body.get('password') or ''))}

    @app.post('/api/apple/challenge')
    def apple_challenge(body: dict):
        return {'state': app.state.apple.challenge(str(body.get('code') or ''))}

    return app


def _prepare_cmd(music_dir: Path):
    """First start: build the library ISRC index if it does not exist yet."""
    try:
        from orpheus.isrc_library_index import IsrcLibraryIndex
        idx = IsrcLibraryIndex(str(music_dir), 'config', print_fn=lambda *a, **k: None)
        built = idx.is_built()
        idx.close()
    except Exception:
        built = False
    if built:
        return None
    return [sys.executable, '/app/isrc_index_tool.py', '--dir', str(music_dir), '--build']


def app_from_env() -> FastAPI:
    music = Path(os.environ.get('AIO_MUSIC', '/music'))
    return create_app(Path(os.environ.get('AIO_DATA', '/data')), music,
                      os.environ.get('ABQ_CMD', 'abq').split(), prepare_cmd=_prepare_cmd(music))
