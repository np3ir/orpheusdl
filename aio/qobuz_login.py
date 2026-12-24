"""Qobuz sign-in in the user's own browser: the OAuth flow of the Qobuz module, with this
page as the address Qobuz sends the browser back to. No password goes through here."""
from urllib.parse import quote


class QobuzLoginError(Exception):
    """str(e) is the i18n key of the reason."""


def _session():
    from modules.qobuz.qobuz_api import Qobuz
    return Qobuz('', '', RuntimeError)


def link(page_url: str) -> str:
    try:
        app_id = _session().get_bundle_info()['app_id']
    except Exception:
        raise QobuzLoginError('qobuz_no_answer') from None
    return f'https://www.qobuz.com/signin/oauth?ext_app_id={app_id}&redirect_url={quote(page_url, safe=":/")}'


def finish(code: str) -> dict:
    """The one-time code -> the values the Qobuz module reads in settings.json. An error
    text of Qobuz can carry the code, so it is never passed on."""
    from modules.qobuz.interface import QOBUZ_APP_SECRETS
    session = _session()
    try:
        info = session.login_with_oauth_code(code)
        user, token = info.get('user') or {}, info.get('user_auth_token') or session.auth_token
    except Exception:
        raise QobuzLoginError('qobuz_refused') from None
    if not (user.get('credential') or {}).get('parameters'):
        raise QobuzLoginError('qobuz_no_subscription')
    values = {'username': '', 'password': '', 'user_id': str(user.get('id') or ''), 'auth_token': token,
              'app_id': session.app_id}
    if session.app_id in QOBUZ_APP_SECRETS:      # the token only works with the pair it was made with
        values['app_secret'] = QOBUZ_APP_SECRETS[session.app_id]
    return values
