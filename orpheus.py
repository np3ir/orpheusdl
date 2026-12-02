#!/usr/bin/env python3
import sys
import os

# Add script/application directory to sys.path for imports
if getattr(sys, 'frozen', False):
    application_path = os.path.dirname(sys.executable)
else:
    application_path = os.path.dirname(os.path.abspath(__file__))

if application_path not in sys.path:
    sys.path.insert(0, application_path)

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')


os.environ['PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION'] = 'python'

from utils.vendor_bootstrap import bootstrap_vendor_paths
bootstrap_vendor_paths()

import argparse
import re
import json
from urllib.parse import urlparse
# 0. Robust dependency check before starting orpheus core
try:
    import requests
    import urllib3
except ImportError as e:
    missing_module = str(e).split("'")[-2] if "'" in str(e) else str(e)
    print(f"\n[FATAL ERROR] Missing dependency: {missing_module}")
    print(f"Please install it using: pip install {missing_module}")
    print("Or run: pip install -r requirements.txt")
    sys.exit(1)

from orpheus.core import *
from orpheus.music_downloader import beauty_format_seconds
from utils.models import QualityEnum
from utils.utils import find_system_ffmpeg
try:
    from modules.spotify.spotify_api import SpotifyAuthError, SpotifyConfigError, SpotifyRateLimitDetectedError
except ModuleNotFoundError:
    SpotifyAuthError = None  # type: ignore
    SpotifyConfigError = None  # type: ignore
    SpotifyRateLimitDetectedError = None  # type: ignore

try:
    from modules.amazonmusic.interface import AmazonMusicConfigError
except ModuleNotFoundError:
    AmazonMusicConfigError = None  # type: ignore

from utils.module_settings import format_module_config_error

def setup_ffmpeg_path():
    """Setup FFmpeg path from settings.json to match GUI behavior.
    Also ensures common system paths (Homebrew, etc.) are checked."""
    try:
        from utils.utils import locate_ffmpeg

        current_path = os.environ.get("PATH", "")
        ffmpeg_path_setting = "ffmpeg"
        settings_path = os.path.join("config", "settings.json")
        if os.path.exists(settings_path):
            with open(settings_path, 'r', encoding='utf-8') as f:
                settings = json.load(f)
            ffmpeg_path_setting = (
                settings.get("global", {}).get("advanced", {}).get("ffmpeg_path")
                or settings.get("globals", {}).get("advanced", {}).get("ffmpeg_path", "ffmpeg")
            )

        search_dirs = [
            os.getcwd(),
            os.path.dirname(os.path.abspath(__file__)),
        ]
        resolved = locate_ffmpeg(ffmpeg_path_setting, extra_search_dirs=search_dirs)
        if resolved:
            ffmpeg_dir_added = os.path.dirname(resolved)
            if ffmpeg_dir_added and ffmpeg_dir_added not in current_path.split(os.pathsep):
                os.environ["PATH"] = ffmpeg_dir_added + os.pathsep + current_path
    except Exception as e:
        print(f"Warning: Could not setup FFmpeg path: {e}")

def main():
    # Setup FFmpeg path from settings.json (same as GUI)
    setup_ffmpeg_path()
    from utils.update_check import notify_if_outdated
    _here = os.path.dirname(os.path.abspath(__file__))
    notify_if_outdated(_here, os.path.join(_here, 'config'))
    
    help_ = 'Use "settings [option]" for orpheus controls (coreupdate, fullupdate, modinstall), "settings [module]' \
           '[option]" for module specific options (update, test, setup), searching by "[search/luckysearch] [module]' \
           '[track/artist/playlist/album] [query]", or just putting in URLs. On zsh/macOS, wrap URLs in quotes to avoid "no matches found" (e.g. \'https://...?v=...\').'
    parser = argparse.ArgumentParser(description='Orpheus: modular music archival')
    parser.add_argument('-p', '--private', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('-o', '--output', help='Select a download output path. Default is the provided download path in config/settings.py')
    parser.add_argument('-lr', '--lyrics', default='default', help='Set module to get lyrics from')
    parser.add_argument('-cv', '--covers', default='default', help='Override module to get covers from')
    parser.add_argument('-cr', '--credits', default='default', help='Override module to get covers from')
    parser.add_argument('-sd', '--separatedownload', default='default', help='Select a different module that will download the playlist instead of the main module. Only for playlists.')
    parser.add_argument('-sc', '--song-codec', help='Select song codec for Apple Music (e.g. atmos, alac, aac-legacy)')
    parser.add_argument('-uw', '--use-wrapper', action='store_true', help='Use wrapper for downloading (Apple Music)')
    parser.add_argument('-m', '--module', help='Force a specific module to be used for the given URL(s)')
    parser.add_argument('-q', '--quality', help='Override download quality for this run (lossless, hifi, high, low, atmos, …)')
    parser.add_argument('-ni', '--non-interactive', action='store_true', help='Skip interactive selection for search results.')
    parser.add_argument('--progress', action='store_true', default=None, help='Force enable progress bars.')
    parser.add_argument('--no-progress', action='store_false', dest='progress', help='Force disable progress bars.')
    parser.add_argument('arguments', nargs='*', help=help_)
    args = parser.parse_args()

    orpheus = Orpheus(args.private)
    explicit_quality_override = bool(args.quality)

    if args.quality:
        q = args.quality.strip().lower()
        valid = {m.name.lower() for m in QualityEnum}
        if q not in valid:
            raise Exception(f'Invalid --quality "{args.quality}". Choose one of: {", ".join(sorted(valid))}')
        orpheus.settings.setdefault('global', {}).setdefault('general', {})['download_quality'] = q
    
    if args.progress is not None:
        orpheus.settings.setdefault('global', {}).setdefault('general', {})['progress_bar'] = args.progress
    
    # Set global progress bar setting for the CLI
    from utils.utils import set_progress_bars_enabled
    progress_bar_setting = orpheus.settings.get('global', {}).get('general', {}).get('progress_bar', False)
    set_progress_bars_enabled(progress_bar_setting)
    if not args.arguments:
        parser.print_help()
        exit()

    orpheus_mode = args.arguments[0].lower()
    if orpheus_mode == 'settings': # These should call functions in a separate py file, that does not yet exist
        setting = args.arguments[1].lower()
        if setting == 'refresh':
            print('settings.json has been refreshed successfully.')
            return # Actually the only one that should genuinely return here after doing nothing
        elif setting == 'core_update':  # Updates only Orpheus
            return  # TODO
        elif setting == 'full_update':  # Updates Orpheus and all modules
            return  # TODO
            orpheus.update_setting_storage()
        elif setting == 'module_install':  # Installs a module with git
            return  # TODO
            orpheus.update_setting_storage()
        elif setting == 'test_modules':
            return # TODO
        elif setting in orpheus.module_list:
            orpheus.load_module(setting)
            modulesetting = args.arguments[2].lower()
            if modulesetting == 'update':
                return  # TODO
                orpheus.update_setting_storage()
            elif modulesetting == 'setup':
                return  # TODO
            elif modulesetting == 'adjust_setting':
                return  # TODO
            #elif modulesetting in [custom settings function list] TODO (here so test can be replaced)
            elif modulesetting == 'test': # Almost equivalent to sessions test
                return  # TODO
            else:
                raise Exception(f'Unknown setting "{modulesetting}" for module "{setting}"')
        else:
            raise Exception(f'Unknown setting: "{setting}"')
    elif orpheus_mode == 'sessions':
        module = args.arguments[1].lower()
        if module in orpheus.module_list:
            option = args.arguments[2].lower()
            if option == 'add':
                return  # TODO
            elif option == 'delete':
                return  # TODO
            elif option == 'list':
                return  # TODO
            elif option == 'test':
                session_name = args.arguments[3].lower()
                if session_name == 'all':
                    return  # TODO
                else:
                    return  # TODO, will also have a check for if the requested session actually exists, obviously
            else:
                raise Exception(f'Unknown option {option}, choose add/delete/list/test')
        else:
            raise Exception(f'Unknown module {module}') # TODO: replace with InvalidModuleError
    else:
        path = args.output if args.output else orpheus.settings['global']['general']['download_path']
        # Trailing '/' or '\\' removed, but a drive root stays a root ('Z:' -> 'Z:\\').
        from utils.out_path import normalize_out_path
        path = normalize_out_path(path)
        os.makedirs(path, exist_ok=True)

        media_types = '/'.join(i.name for i in DownloadTypeEnum)

        if orpheus_mode == 'search' or orpheus_mode == 'luckysearch':
            if len(args.arguments) > 3:
                modulename_input = args.arguments[1].lower()
                if modulename_input == 'all':
                    # All modules currently enabled and not hidden
                    modules_to_search = [m for m in orpheus.module_list if m != 'musixmatch' and ModuleFlags.hidden not in orpheus.module_settings[m].flags]
                    
                    # Filter OUT any platforms found in disabled_search_platforms (Opt-Out model)
                    disabled_platforms = orpheus.settings.get('global', {}).get('general', {}).get('disabled_search_platforms', [])
                    if disabled_platforms:
                        modules_to_search = [m for m in modules_to_search if m not in disabled_platforms]
                        
                        # Fallback (safety): if everything was disabled, revert to searching everything
                        if not modules_to_search:
                            modules_to_search = [m for m in orpheus.module_list if m != 'musixmatch' and ModuleFlags.hidden not in orpheus.module_settings[m].flags]
                    # Amazon Music requires a logged-in session in loginstorage.bin
                    if "amazonmusic" in modules_to_search:
                        try:
                            from modules.amazonmusic.interface import ModuleInterface
                            if not ModuleInterface.has_cached_credentials(orpheus.session_storage_location):
                                modules_to_search = [m for m in modules_to_search if m != "amazonmusic"]
                        except Exception:
                            modules_to_search = [m for m in modules_to_search if m != "amazonmusic"]
                elif modulename_input in orpheus.module_list:
                    modules_to_search = [modulename_input]
                else:
                    valid_modules = [m for m in orpheus.module_list if ModuleFlags.hidden not in orpheus.module_settings[m].flags]
                    raise Exception(f'Unknown module name "{modulename_input}". Must select from: {", ".join(valid_modules)}, all')
                
                try:
                    query_type = DownloadTypeEnum[args.arguments[2].lower()]
                except KeyError:
                    raise Exception(f'{args.arguments[2].lower()} is not a valid search type! Choose {media_types}')
                
                lucky_mode = True if orpheus_mode == 'luckysearch' else False
                query = ' '.join(args.arguments[3:])
                
                print("Searching... Please wait.")
                global_index = 1
                search_results_objects = []
                for modulename in modules_to_search:
                    try:
                        module = orpheus.load_module(modulename)
                        items = module.search(query_type, query, limit=(1 if lucky_mode else orpheus.settings['global']['general']['search_limit']))
                        if not items:
                            continue
                        for item in items:
                            additional_details = '🅴 ' if item.explicit else ''
                            additional_details += f'[{beauty_format_seconds(item.duration)}] ' if item.duration else ''
                            additional_details += f'[{item.year}] ' if item.year else ''
                            additional_details += ' '.join([f'[{i}]' for i in item.additional]) if item.additional else ''
                            
                            if query_type is not DownloadTypeEnum.artist:
                                artists_str = ", ".join(item.artists) if isinstance(item.artists, list) else item.artists
                                line = f'{str(global_index)}. {item.name} |ARTIST|{artists_str}| |PLATFORM|{modulename}| {additional_details}'
                            else:
                                line = f'{str(global_index)}. {item.name} |PLATFORM|{modulename}| {additional_details}'
                            
                            # Append result_id (usually URL) for WebUI parsing
                            if item.result_id:
                                line += f' |ID|{item.result_id}|'
                                
                            if item.image_url:
                                line += f' |IMAGE|{item.image_url}|'
                                
                            print(line)
                            search_results_objects.append((modulename, query_type, item))
                            global_index += 1
                            
                    except Exception as e:
                        err_str = format_module_config_error(modulename, e)
                        err_lower = err_str.lower()
                        if modulename_input == 'all':
                            if "user authentication is required" in err_lower or '"code":401' in err_str.replace(" ", ""):
                                print(f"Error searching {modulename}: Authentication required (token invalid or expired).")
                            elif (
                                err_str.startswith("Amazon Music:")
                                or "amazon music:" in err_lower
                                or "amazon music is not set up" in err_lower
                            ):
                                print(f"Error searching {modulename}: {err_str}")
                            elif isinstance(e, PermissionError) and modulename == 'amazonmusic':
                                print(
                                    f"Error searching {modulename}: Widevine device file (.wvd) missing or invalid. "
                                    "Set wvd_path in settings (modules → amazonmusic)."
                                )
                            else:
                                print(f"Error searching {modulename}: {err_str}")
                            continue
                        else:
                            if (
                                err_str.startswith("Amazon Music:")
                                or "amazon music:" in err_lower
                                or "amazon music is not set up" in err_lower
                                or (AmazonMusicConfigError is not None and isinstance(e, AmazonMusicConfigError))
                            ):
                                print(f'\n{err_str}')
                                exit(1)
                            if isinstance(e, PermissionError) and modulename == 'amazonmusic':
                                print(
                                    "\nAmazon Music: Widevine device file (.wvd) missing or invalid.\n"
                                    "Set wvd_path in settings (modules → amazonmusic)."
                                )
                                exit(1)
                            raise e

                if global_index == 1:
                    print(f'\nNo search results for {query_type.name}: {query}')
                    exit(1)

                if args.non_interactive:
                    print("\nNon-interactive mode: Exiting after search.")
                    exit(0)

                if lucky_mode:
                    selection_index = 0
                else:
                    selection_input = input('Selection: ').strip('\r\n ')
                    try:
                        selection_index = int(selection_input) - 1
                    except ValueError:
                        print("Invalid input. Please enter a number.")
                        exit(1)

                if 0 <= selection_index < len(search_results_objects):
                    selected_modulename, selected_type, selected_item = search_results_objects[selection_index]
                    
                    # Prepare media_to_download
                    media_to_download = {
                        selected_modulename: [
                            MediaIdentification(
                                media_type=selected_type,
                                media_id=selected_item.result_id,
                                extra_kwargs=selected_item.extra_kwargs
                            )
                        ]
                    }
                else:
                    print("Invalid selection.")
                    exit(1)
            else:
                print(f'Search must be done as orpheus.py [search/luckysearch] [module] [{media_types}] [query]')
                exit() # TODO: replace with InvalidInput
        elif orpheus_mode == 'download':
            if len(args.arguments) > 3:
                modulename = args.arguments[1].lower()
                if modulename in orpheus.module_list:
                    try:
                        media_type = DownloadTypeEnum[args.arguments[2].lower()]
                    except KeyError:
                        raise Exception(f'{args.arguments[2].lower()} is not a valid download type! Choose {media_types}')
                    extra_kwargs = {}
                    if modulename == 'applemusic':
                        if args.song_codec: extra_kwargs['song_codec'] = args.song_codec
                        if args.use_wrapper: extra_kwargs['use_wrapper'] = args.use_wrapper
                    
                    media_to_download = {modulename: [MediaIdentification(media_type=media_type, media_id=i, extra_kwargs=extra_kwargs) for i in args.arguments[3:]]}
                else:
                    modules = [i for i in orpheus.module_list if ModuleFlags.hidden not in orpheus.module_settings[i].flags]
                    raise Exception(f'Unknown module name "{modulename}". Must select from: {", ".join(modules)}') # TODO: replace with InvalidModuleError
            else:
                print(f'Download must be done as orpheus.py [download] [module] [{media_types}] [media ID 1] [media ID 2] ...')
                exit() # TODO: replace with InvalidInput
        else:  # if no specific modes are detected, parse as urls, but first try loading as a list of URLs
            arguments = tuple(open(args.arguments[0], 'r', encoding='utf-8')) if len(args.arguments) == 1 and os.path.exists(args.arguments[0]) else args.arguments
            # Strip whitespace from lines read from file
            if isinstance(arguments, tuple) and len(args.arguments) == 1 and os.path.exists(args.arguments[0]):
                arguments = tuple(line.strip() for line in arguments if line.strip()) # Also filter out empty lines
            
            media_to_download = {}
            for link in arguments:
                link = link.strip() # Ensure individual link is also stripped if coming from args
                if not link: # Skip empty lines that might still be present if not from file
                    continue

                if link.startswith('http'):
                    try:
                        from utils.utils import resolve_platform_share_url
                        expanded = resolve_platform_share_url(link)
                        if expanded and expanded != link:
                            print(f'Expanded share link to: {expanded}')
                            link = expanded
                    except Exception:
                        pass
                    url = urlparse(link)
                    components = url.path.split('/')

                    service_name = args.module.lower() if args.module else None
                    if not service_name:
                        for i in orpheus.module_netloc_constants:
                            if re.findall(i, url.netloc): service_name = orpheus.module_netloc_constants[i]
                    if not service_name:
                        raise Exception(f'URL location "{url.netloc}" is not found in modules!')
                    if service_name not in media_to_download: media_to_download[service_name] = []

                    if orpheus.module_settings[service_name].url_decoding is ManualEnum.manual:
                        module = orpheus.load_module(service_name)
                        try:
                            mediamatch = module.custom_url_parse(link)
                        except Exception as e:
                            err_str = str(e)
                            err_lower = err_str.lower()
                            if service_name == 'soundcloud' and ('unauthorized (401)' in err_lower or 'invalid or expired' in err_lower):
                                print(
                                    f'Could not parse SoundCloud URL "{link}": '
                                    'SoundCloud credentials are required. Please set a valid web_access_token in settings.'
                                )
                            else:
                                print(f'Could not parse URL "{link}": {e}')
                            continue
                        if service_name == 'applemusic':
                            if args.song_codec: mediamatch.extra_kwargs['song_codec'] = args.song_codec
                            if args.use_wrapper: mediamatch.extra_kwargs['use_wrapper'] = args.use_wrapper
                        media_to_download[service_name].append(mediamatch)
                    else:
                        if not components or len(components) <= 2:
                            print(f'\tInvalid URL: "{link}"')
                            exit() # TODO: replace with InvalidInput
                        
                        url_constants = orpheus.module_settings[service_name].url_constants
                        if not url_constants:
                            url_constants = {
                                'track': DownloadTypeEnum.track,
                                'album': DownloadTypeEnum.album,
                                'playlist': DownloadTypeEnum.playlist,
                                'artist': DownloadTypeEnum.artist
                            }

                        type_matches = [media_type for url_check, media_type in url_constants.items() if url_check in components]

                        if not type_matches:
                            print(f'Invalid URL: "{link}"')
                            exit()


                        extra_kwargs = {}
                        if service_name == 'applemusic':
                            if args.song_codec: extra_kwargs['song_codec'] = args.song_codec
                            if args.use_wrapper: extra_kwargs['use_wrapper'] = args.use_wrapper
                        if service_name == 'spotify' and 'episode' in components:
                            extra_kwargs['is_episode'] = True
                            extra_kwargs['spotify_media_type'] = 'episode'

                        media_to_download[service_name].append(MediaIdentification(media_type=type_matches[-1], media_id=components[-1], extra_kwargs=extra_kwargs))
                else:
                    raise Exception(f'Invalid argument: "{link}"')

        # Prepare the third-party modules similar to above
        tpm = {ModuleModes.covers: '', ModuleModes.lyrics: '', ModuleModes.credits: ''}
        for i in tpm:
            moduleselected = getattr(args, i.name).lower()
            if moduleselected == 'default':
                moduleselected = orpheus.settings['global']['module_defaults'][i.name]
            if moduleselected == 'default':
                moduleselected = None
            tpm[i] = moduleselected
        sdm = args.separatedownload.lower()

        # Spotify = metadata only: never stream audio via librespot (protects the
        # account). Fetch each track's ISRC and download the exact recording as
        # FLAC from other services. Controlled by formatting.spotify_metadata_only.
        spotify_handled = False
        if ('spotify' in media_to_download
                and orpheus.settings['global'].get('formatting', {}).get('spotify_metadata_only', True)):
            spotify_handled = True
            try:
                _spotify_isrc_only(orpheus, media_to_download.pop('spotify'), path)
            except Exception as _sp_e:
                print(f'Spotify metadata-only handling failed: {_sp_e}')

        if not media_to_download and not spotify_handled:
            print('No links given')

        if media_to_download:
            # Beatport quality workaround: high and low quality fail, fallback to lossless FLAC.
            # Only apply this when quality wasn't explicitly overridden for this run
            # (GUI/webui use different code paths and expect LOW/HIGH to map to AAC).
            original_quality = None
            beatport_quality_override = False
            if (
                'beatport' in media_to_download
                and not explicit_quality_override
                and orpheus.settings['global']['general']['download_quality'] in ['high', 'low']
            ):
                original_quality = orpheus.settings['global']['general']['download_quality']
                orpheus.settings['global']['general']['download_quality'] = 'lossless'
                beatport_quality_override = True
                print(f' Beatport: Automatically switching from "{original_quality}" to "lossless" quality')

            stage = _start_stage(orpheus.settings, path)
            try:
                orpheus_core_download(orpheus, media_to_download, tpm, sdm,
                                      stage.run_dir if stage else path,
                                      on_album_done=(lambda: _deliver_stage(stage)) if stage else None)
            finally:
                if stage:
                    _finish_stage(stage)
                # Restore original quality setting if we overrode it
                if beatport_quality_override and original_quality:
                    orpheus.settings['global']['general']['download_quality'] = original_quality

            # Automatic ISRC fallback: re-download failed tracks from other services,
            # matched by ISRC (the exact recording). Enabled via formatting.isrc_fallback.
            if orpheus.settings['global'].get('formatting', {}).get('isrc_fallback', False):
                try:
                    _run_isrc_fallback(path)
                except Exception as _isrc_e:
                    print(f'ISRC fallback skipped: {_isrc_e}')


def _start_stage(settings, path):
    """Same staging as abq (utils/stage_publish.py): when the library is on a network
    drive, download and tag in a local folder, then deliver each finished album to the
    library verified (size + SHA-256) and never overwriting. None = write straight to path."""
    from utils import stage_publish as sp
    here = os.path.dirname(os.path.abspath(__file__))
    # abq runs orpheus.py itself and already stages (or was told not to): leave it alone.
    stage_dir = sp.resolve_stage_dir(settings, path, no_stage=bool(os.environ.get('ORPHEUS_NO_STAGE')),
                                     project_dir=here)
    if not stage_dir:
        return None
    config_dir = os.path.join(here, 'config')
    try:
        upgrade = bool((((settings or {}).get('global') or {}).get('general') or {}).get('isrc_library_upgrade', False))
        sp.recover_leftovers(stage_dir, path, config_dir, print, upgrade=upgrade)
        stage = sp.Stage(stage_dir, path, config_dir, print, upgrade=upgrade)
    except Exception as e:
        print(f'  [stage] could not start staging ({e}); downloading straight into {path}')
        return None
    # File names are sized for, and duplicates checked against, the real library.
    os.environ['ORPHEUS_DEDUP_ROOT'] = path
    print(f'  [stage] downloads are prepared in {stage.run_dir} and delivered to {path} '
          f'after each album (verified, never overwriting)')
    return stage


def _deliver_stage(stage):
    try:
        stage.publish()
    except Exception as e:
        print(f'  [stage] delivery failed ({e}); files stay in staging and are retried')


def _finish_stage(stage):
    try:
        st = stage.finish()
        print(f'  [stage] delivered {st["moved"]} file(s)'
              f'{", " + str(st["reused"]) + " already identical in the library" if st["reused"] else ""}'
              f'{", " + str(st["skipped"]) + " dropped (recording already in the library)" if st["skipped"] else ""}'
              f'{", " + str(st.get("upgraded", 0)) + " replaced a lower-quality copy" if st.get("upgraded") else ""}'
              f'{", " + str(len(st["failed"])) + " kept in staging for retry" if st["failed"] else ""}')
    except Exception as e:
        print(f'  [stage] final delivery failed ({e}); files stay in staging and are retried next run')
    finally:
        os.environ.pop('ORPHEUS_DEDUP_ROOT', None)


def _spotify_isrc_only(orpheus, media_list, path):
    """Spotify = metadata only. Read each track's ISRC via the Web API (no librespot
    audio) and download the exact recordings as FLAC from other services
    (Deezer -> Tidal) via isrc_recover.py. Protects the Spotify account from
    ripping-detection while still yielding lossless files."""
    import os, sys, subprocess, tempfile
    from utils.models import DownloadTypeEnum
    mod = orpheus.load_module('spotify') or orpheus.loaded_modules.get('spotify')

    api = mod.spotify_api

    # ISRC via the Web API (Client Credentials = a Spotify *app*'s client_id/secret,
    # NOT the user's login) -- throttled, bulk playlist reads, stopped on a 429
    # (utils/spotify_isrc.py). The anonymous embed GraphQL does not expose ISRC,
    # and get_track_info would trigger OAuth.
    from utils.spotify_isrc import SpotifyIsrcLookup
    lookup = SpotifyIsrcLookup(api, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config'))

    def _name_of(t, fallback):
        arts = ', '.join(t.artists) if getattr(t, 'artists', None) else ''
        nm = getattr(t, 'name', None) or fallback
        return f'{arts} - {nm}' if arts else nm

    entries = []
    for m in media_list:
        mt, mid = m.media_type, m.media_id
        try:
            if mt == DownloadTypeEnum.track:
                # single-track URL: media_id is the bare Spotify id
                isrc = lookup.isrc(mid)
                name = str(mid)
                try:
                    if not lookup.stopped and api._init_web_api_client() and getattr(api, 'client', None):
                        tr = api.client.track(str(mid)) or {}
                        a = [x.get('name') for x in (tr.get('artists') or []) if x.get('name')]
                        nm = tr.get('name') or str(mid)
                        name = f"{', '.join(a)} - {nm}" if a else nm
                except Exception:
                    pass
                entries.append((str(mid), isrc, name))
            elif mt in (DownloadTypeEnum.playlist, DownloadTypeEnum.album):
                if mt == DownloadTypeEnum.playlist:
                    lookup.prefetch_playlist(str(mid))  # 50 ISRCs per Web API call
                info = (mod.get_playlist_info(str(mid)) if mt == DownloadTypeEnum.playlist
                        else mod.get_album_info(str(mid)))
                # get_playlist_info/get_album_info return TrackInfo objects (metadata only)
                tracks = list(getattr(info, 'tracks', None) or [])
                print(f'Spotify (metadata only): reading ISRC for {len(tracks)} tracks (Web API, no account login)...')
                for t in tracks:
                    tid = getattr(t, 'id', None)
                    isrc = (getattr(getattr(t, 'tags', None), 'isrc', None)
                            or lookup.isrc(tid))
                    entries.append((str(tid or _name_of(t, '?')), isrc, _name_of(t, str(tid))))
            else:
                print(f'Spotify metadata-only: unsupported type {getattr(mt, "name", mt)} for {mid} (skipped)')
        except Exception as e:
            print(f'Spotify metadata error for {mid}: {e}')
    lookup.save()
    print(lookup.summary())

    have = [(i, s, n) for i, s, n in entries if s]
    missing = len(entries) - len(have)
    print(f'\nSpotify metadata-only: {len(have)}/{len(entries)} tracks have an ISRC; '
          f'downloading the exact recordings as FLAC from other services...')
    if missing:
        cfg = getattr(api, 'config', {}) or {}
        if not (str(cfg.get('client_id', '')).strip() and str(cfg.get('client_secret', '')).strip()):
            print(f'  ({missing} track(s) had no ISRC from the free embed API. For full coverage '
                  f'WITHOUT logging into your Spotify account, set a Spotify app client_id/client_secret '
                  f'in config/settings.json > modules > spotify — that uses the Web API (metadata only, '
                  f'app-level, no account access).)')
    if not have:
        print('No ISRCs found - nothing to download.')
        return
    fd, tmp = tempfile.mkstemp(suffix='.txt', prefix='spotify_isrc_')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write('# OrpheusDL - Spotify metadata-only ISRC recovery\n# Service: spotify\n#\n')
            for i, s, n in have:
                f.write(f'[track 1/1] {n} (id={i}) [ISRC:{s}]\n  Reason: spotify metadata-only\n\n')
        tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'isrc_recover.py')
        if os.path.isfile(tool):
            env = dict(os.environ, ORPHEUS_ISRC_RECOVERING='1')
            subprocess.run([sys.executable, tool, tmp], env=env)
    finally:
        try:
            os.remove(tmp)
        except Exception:
            pass


def _run_isrc_fallback(path):
    """After a download, re-download the tracks that failed (listed in error.txt)
    from other services matched by ISRC. Delegates to isrc_recover.py.

    Walks the download base for error.txt files carrying ``[ISRC:...]`` so it covers
    every link type: playlists / single tracks (base) and albums / artist
    discographies (nested folders). Only files touched by this run are used (mtime
    cutoff), and an env guard prevents recursion when the recovery invokes orpheus.py."""
    import os, sys, subprocess, time
    if os.environ.get('ORPHEUS_ISRC_RECOVERING'):
        return
    from utils.out_path import normalize_out_path
    base = normalize_out_path(str(path))   # 'Z:\\' stays the drive root, not 'Z:'
    if not os.path.isdir(base):
        return
    tool = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'isrc_recover.py')
    if not os.path.isfile(tool):
        return
    cutoff = time.time() - 6 * 3600  # only error.txt files from this run (last 6h)
    targets = []
    for dirpath, _dirs, files in os.walk(base):
        if 'error.txt' not in files:
            continue
        err = os.path.join(dirpath, 'error.txt')
        try:
            if os.path.getmtime(err) < cutoff:
                continue
            with open(err, encoding='utf-8', errors='ignore') as f:
                if '[ISRC:' not in f.read():
                    continue
        except Exception:
            continue
        targets.append(err)
    if not targets:
        return
    print('\n=== ISRC fallback: recovering failed tracks from other services (by ISRC) ===')
    env = dict(os.environ, ORPHEUS_ISRC_RECOVERING='1')
    for err in targets:
        subprocess.run([sys.executable, tool, err], stdin=subprocess.DEVNULL, env=env)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print('\n\t^C pressed - abort')
        exit()
    except Exception as e:
        if AmazonMusicConfigError is not None and isinstance(e, AmazonMusicConfigError):
            print(f'\n{e}')
            exit(1)
        if SpotifyConfigError is not None and isinstance(e, SpotifyConfigError):
            print(f'\n{e}')
            exit(1)
        if SpotifyAuthError is not None and isinstance(e, SpotifyAuthError):
            print(f'\nSpotify Authentication Error: {e}')
            print('Please try the command again. If the issue persists, you may need to check your Spotify credentials or network connection.')
            exit(1) # Exit with a non-zero code to indicate an error
        # Module credential/config messages: show message only, no traceback (search + download, all types)
        err_str = str(e)
        err_lower = err_str.lower()
        if err_str:
            if "credentials are missing" in err_lower and "settings.json" in err_lower:
                print(f'\n{e}')
                exit(1)
            if "credentials are required" in err_lower:
                print(f'\n{e}')
                exit(1)
            if " --> " in err_str and ("credentials" in err_lower or "cookies" in err_lower or "settings.json" in err_str):
                print(f'\n{e}')
                exit(1)
            # Friendly auth errors for modules like Qobuz returning JSON 401s
            if "user authentication is required" in err_lower or '"code":401' in err_str.replace(" ", ""):
                print(f'\nAuthentication Error: The modular login token is invalid or has expired.')
                print('Please check your credentials in settings.json or refresh your session.')
                exit(1)
        # User-facing guidance (e.g. no modules installed): show message only, no traceback
        if err_str and "No modules are installed" in err_str:
            print(f'\n{e}')
            exit(1)
        friendly = format_module_config_error("", e) if err_str else ""
        if friendly and friendly != err_str:
            print(f'\n{friendly}')
            exit(1)
        if err_str and (
            err_str.startswith("Amazon Music:")
            or "amazon music:" in err_lower
            or "amazon music is not set up" in err_lower
            or "shaka packager executable not found" in err_lower
        ):
            print(f'\n{e}')
            exit(1)
        if isinstance(e, PermissionError) and "wvd" in err_lower:
            print(
                "\nAmazon Music: Could not read the Widevine device file (.wvd).\n"
                "Check wvd_path in settings (modules → amazonmusic) and ensure the path points to a .wvd file, not a folder."
            )
            exit(1)
        # Catch-all for other exceptions
        import traceback
        print("\nAn unexpected error occurred:")
        traceback.print_exc()
