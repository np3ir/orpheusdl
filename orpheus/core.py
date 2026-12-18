from utils.atomic_io import session_transaction
import importlib, json, logging, os, pickle, requests, urllib3, base64, shutil, sys, time
from datetime import datetime

from orpheus.music_downloader import Downloader
from utils.models import *
from utils.utils import *
from utils.exceptions import *
from utils.module_settings import merge_module_settings
import tempfile


def _replace_retry(src, dst, attempts=12):
    """os.replace that survives another instance holding dst open (WinError 5/32 on Windows)."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.05 * (i + 1) + 0.05 * (os.getpid() % 5))


def _atomic_write_text(path, text):
    """Write text to path atomically (temp file in the same dir + os.replace),
    so a concurrent/interrupted write can never leave a truncated/corrupt file."""
    directory = os.path.dirname(path) or '.'
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.settings-', suffix='.tmp', dir=directory)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        _replace_retry(tmp, path)
    except BaseException:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def _load_settings_safe(path):
    """Load settings.json. If it is corrupt/empty, RECOVER the last-good backup
    (settings.json.bak) instead of silently resetting to defaults (which would
    lose the whole configuration). Returns {} only when nothing is recoverable."""
    backup = path + '.bak'
    try:
        if os.path.exists(path) and os.path.getsize(path) > 0:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.loads(f.read())
            if isinstance(data, dict) and data:
                return data
    except (json.JSONDecodeError, ValueError, OSError):
        pass
    # live file missing/corrupt -> recover the backup
    try:
        if os.path.exists(backup) and os.path.getsize(backup) > 0:
            with open(backup, 'r', encoding='utf-8') as f:
                data = json.loads(f.read())
            if isinstance(data, dict) and data.get('global'):
                try:
                    if os.path.exists(path):
                        os.replace(path, path + '.corrupt')
                except OSError:
                    pass
                _atomic_write_text(path, json.dumps(data, indent=4, sort_keys=False))
                logging.warning('Orpheus: settings.json was corrupt/empty; recovered from settings.json.bak.')
                return data
    except (json.JSONDecodeError, ValueError, OSError):
        pass
    return {}


def _save_settings_safe(path, settings):
    """Atomically write settings.json and refresh the last-good backup. The backup
    is only refreshed with a real config (non-empty, has 'global'), so an empty or
    reset write can never clobber a good backup."""
    text = json.dumps(settings, indent=4, sort_keys=False)
    try:
        with open(path, 'r', encoding='utf-8') as f:
            unchanged = f.read() == text
    except OSError:
        unchanged = False
    if not unchanged:
        _atomic_write_text(path, text)
    try:
        if isinstance(settings, dict) and settings.get('global'):
            _atomic_write_text(path + '.bak', text)
    except OSError:
        pass

os.environ['CURL_CA_BUNDLE'] = ''  # Hack to disable SSL errors for requests module for easier debugging
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)  # Make SSL warnings hidden

# try:
#     time_request = requests.get('https://github.com') # to be replaced with something useful, like an Orpheus updates json
# except:
#     print('Could not reach the internet, quitting')
#     exit()

# timestamp_correction_term = int(datetime.strptime(time_request.headers['Date'], '%a, %d %b %Y %H:%M:%S GMT').timestamp() - datetime.utcnow().timestamp())
# if abs(timestamp_correction_term) > 60*60*24:
#     print('System time is incorrect, using online time to correct it for subscription expiry checks')

timestamp_correction_term = 0
# Use the same Oprinter instance wherever it's needed
oprinter = Oprinter()


def true_current_utc_timestamp():
    return int(datetime.utcnow().timestamp()) + timestamp_correction_term


class Orpheus:
    def __init__(self, private_mode=False):
        self.extensions, self.extension_list, self.module_list, self.module_settings, self.module_netloc_constants, self.loaded_modules = {}, set(), set(), {}, {}, {}
        self.gui_handlers = {}

        self.default_global_settings = {
            "general": {
                "download_path": "./downloads/",
                "download_quality": "hifi",
                "search_limit": 25,
                "disabled_search_platforms": [],
                "concurrent_downloads": 5,
                "progress_bar": False,
                "throttle_batch_size": 0,
                "throttle_pause_seconds": 30,
                "create_platform_folder": False,
                "disable_subscription_checks": False,
                "ignore_existing_files": False,
                "reverify_existing_files": False,
                "isrc_library_dedup": False,
                "isrc_library_upgrade": False,
                # Empty GENRE tag fallback (utils/genre_lookup.py): Deezer, then Qobuz, then Spotify.
                # Must be listed here: the core drops settings.json keys that are not in this template.
                "genre_fallback": True,
                "genre_qobuz": True,
                "genre_spotify": False,
                # abq: download and tag in a local folder, then deliver to the library with
                # verification. Automatic when download_path is a network drive/UNC path.
                # (Keep these here: the core drops settings.json keys that are not in this template.)
                "stage_network_downloads": True,
                "staging_dir": "",
            },
            "artist_downloading":{
                "return_credited_albums": True,
                "separate_tracks_skip_downloaded": True,
                "prefer_highest_quality_edition": True,
                "merge_same_name_albums": False,
                "explicit_content": "prefer_explicit",
            },
            # Used by artist_best_quality.py: download an artist as best-quality FLAC
            # across services, matched by ISRC. default_quality: best|hires|lossless
            # (or 24/16). prefer_order breaks quality ties / picks the 16-bit source.
            "artist_best_quality": {
                "default_quality": "best",
                "prefer_order": ["qobuz", "tidal", "deezer"],
                "disabled_services": [],
                "search_only_services": [],
                "alternate_ties": False,
                "lyrics_folder": "",
                "dedup_with_library": True,
                "library_root": "",
                "credited_albums": False,
                "own_albums_only": False,
                "verify_hires": False,
            },
            "formatting": {
                "discography_format": "{name} {quality}",
                "album_format": "{artist}/{name}",
                "playlist_format": "{name}",
                "track_filename_format": "{track_number}. {artist} - {name}",
                "playlist_track_filename_format": "",
                "single_full_path_format": "{artist} - {name}",
                "metadata_separator": ", ",
                "filename_separator": "",
                "split_metadata": False,
                "enable_zfill": True,
                "force_album_format": False,
                "use_album_artist_for_discography": False,
                "use_playlist_position": False,
                "use_album_position": False,
                "isrc_fallback": True,
                "spotify_metadata_only": True
            },
            "codecs": {
                "flac_only": True,
                "proprietary_codecs": False,
                "spatial_codecs": True,
                "include_dolby_atmos": False,
            },
            "codec_conversion": {
                "codec_conversions": {
                    "alac": "flac",
                    "wav": "flac",
                    "vorbis": "vorbis"
                },
                "conversion_flags": {
                    "flac": {
                        "compression_level": "5"
                    },
                    "mp3": {
                        "qscale:a": "0"
                    },
                    "aac": {
                        "audio_bitrate": "256k"
                    }
                },
                "conversion_keep_original": False,
                "ffmpeg_path": "ffmpeg",
                "enable_undesirable_conversions": False
            },
            "module_defaults": {
                "lyrics": "default",
                "covers": "default",
                "credits": "default"
            },
            "lyrics": {
                "embed_lyrics": True,
                "embed_synced_lyrics": False,
                "save_synced_lyrics": True
            },
            "covers": {
                "embed_cover": True,
                "main_compression": "high",
                "main_resolution": 1400,
                "save_original_cover_size": False,
                "save_external": False,
                "external_format": 'png',
                "external_compression": "low",
                "external_resolution": 3000,
                "save_animated_cover": True
            },
            "playlist": {
                "save_m3u": True,
                "paths_m3u": "absolute",
                "extended_m3u": True,
                "group_by_album": False,
                "m3u_only": False,
                "sync": False,
                "sync_remove_orphaned": False
            },
            "advanced": {
                "advanced_login_system": False,
                "debug_mode": False
            }
        }

        self.data_folder_base = 'config'
        self.settings_location = os.path.join(self.data_folder_base, 'settings.json')
        self.session_storage_location = os.path.join(self.data_folder_base, 'loginstorage.bin')

        os.makedirs('config', exist_ok=True)
        self.settings = _load_settings_safe(self.settings_location)

        try:
            if self.settings['global']['advanced']['debug_mode']: 
                logging.basicConfig(level=logging.DEBUG)
            else:
                # Configure logging to suppress Spotify module warnings/errors
                logging.basicConfig(level=logging.CRITICAL)
                # Specifically suppress common Spotify authentication messages
                logging.getLogger('modules.spotify.spotify_api').setLevel(logging.CRITICAL)
                logging.getLogger('spotify').setLevel(logging.CRITICAL)
        except KeyError:
            # Configure logging to suppress Spotify module warnings/errors even if no settings
            logging.basicConfig(level=logging.CRITICAL)
            logging.getLogger('modules.spotify.spotify_api').setLevel(logging.CRITICAL)
            logging.getLogger('spotify').setLevel(logging.CRITICAL)

        os.makedirs('extensions', exist_ok=True)
        for extension in os.listdir('extensions'):  # Loading extensions
            if os.path.isdir(f'extensions/{extension}') and os.path.exists(f'extensions/{extension}/interface.py'):
                class_ = getattr(importlib.import_module(f'extensions.{extension}.interface'), 'OrpheusExtension', None)
                if class_:
                    self.extension_list.add(extension)
                    logging.debug(f'Orpheus: {extension} extension detected')
                else:
                    raise Exception('Error loading extension: "{extension}"')

        # Module preparation (not loaded yet for performance purposes)
        # Modules in this set are skipped during discovery (e.g. deprecated/removed but folder may remain on macOS upgrades)
        modules_ignored = {'jiosaavn', 'beatsource'}
        os.makedirs('modules', exist_ok=True)
        module_list = [m.lower() for m in os.listdir('modules') if m.lower() not in modules_ignored and os.path.exists(f'modules/{m}/interface.py')]
        if not module_list or module_list == ['example']:
            raise Exception('No modules are installed. Please install at least one module in the modules folder.')
        logging.debug('Orpheus: Modules detected: ' + ", ".join(module_list))

        for module in module_list:  # Loading module information into module_settings
            module_information: ModuleInformation = getattr(importlib.import_module(f'modules.{module}.interface'), 'module_information', None)
            if module_information and not ModuleFlags.private in module_information.flags and not private_mode:
                self.module_list.add(module)
                self.module_settings[module] = module_information
                logging.debug(f'Orpheus: {module} added as a module')
            else:
                raise Exception(f'Error loading module information from module: "{module}"') # TODO: replace with InvalidModuleError

        duplicates = set()
        for module in self.module_list: # Detecting duplicate url constants
            module_info: ModuleInformation = self.module_settings[module]
            url_constants = module_info.netlocation_constant
            if not isinstance(url_constants, list): url_constants = [str(url_constants)]
            for constant in url_constants:
                if constant.startswith('setting.'):
                    if self.settings.get('modules') and self.settings['modules'].get(module):
                        constant = self.settings['modules'][module][constant.split('setting.')[1]]
                    else:
                        constant = None

                if constant:
                    if constant not in self.module_netloc_constants:
                        self.module_netloc_constants[constant] = module
                    elif ModuleFlags.private in module_info.flags: # Replacing public modules with private ones
                        if ModuleFlags.private in self.module_settings[constant].flags: duplicates.add(constant)
                    else:
                        duplicates.add(tuple(sorted([module, self.module_netloc_constants[constant]])))
        if duplicates:
            duplicate_msgs = []
            for d in duplicates:
                if isinstance(d, (list, tuple)):
                    duplicate_msgs.append(' and '.join(d))
                else:
                    duplicate_msgs.append(str(d))
            raise Exception('Multiple modules installed that connect to the same service names: ' + ', '.join(duplicate_msgs))

        self.update_module_storage()

        for i in self.extension_list:
            extension_settings: ExtensionInformation = getattr(importlib.import_module(f'extensions.{i}.interface'), 'extension_settings', None)
            settings = self.settings['extensions'][extension_settings.extension_type][extension] \
                if extension_settings.extension_type in self.settings['extensions'] \
                and extension in self.settings['extensions'][extension_settings.extension_type] else extension_settings.settings
            extension_type = extension_settings.extension_type
            self.extensions[extension_type] = self.extensions[extension_type] if extension_type in self.extensions else {}
            self.extensions[extension_type][extension] = class_(settings)

        [self.load_module(module) for module in self.module_list if ModuleFlags.startup_load in self.module_settings[module].flags]

        self.module_controls = {'module_list': self.module_list, 'module_settings': self.module_settings,
            'loaded_modules': self.loaded_modules, 'module_loader': self.load_module}

    def register_gui_handler(self, handler_name: str, handler_func):
        """Registers a GUI handler function for core/module interaction."""
        self.gui_handlers[handler_name] = handler_func
        logging.info(f"Registered GUI handler: {handler_name}")

    def load_module(self, module: str):
        module = module.lower()
        if module not in self.module_list:
            raise Exception(f'"{module}" does not exist in modules.') # TODO: replace with InvalidModuleError
        if module not in self.loaded_modules:
            class_ = getattr(importlib.import_module(f'modules.{module}.interface'), 'ModuleInterface', None)
            if class_:
                class ModuleError(Exception): # TODO: get rid of this, as it is deprecated
                    def __init__(self, message):
                        super().__init__(str(message))

                # Get settings with fallbacks to defaults for robustness on first run
                global_settings = self.settings.get('global', {})
                general_settings = global_settings.get('general', self.default_global_settings.get('general', {}))
                advanced_settings = global_settings.get('advanced', self.default_global_settings.get('advanced', {}))
                covers_settings = global_settings.get('covers', self.default_global_settings.get('covers', {}))

                module_info = self.module_settings[module]
                stored_module_settings = self.settings.get('modules', {}).get(module, {})
                module_settings = merge_module_settings(module_info, stored_module_settings)

                if module == 'amazonmusic':
                    try:
                        from modules.amazonmusic.interface import validate_amazonmusic_setup
                        validate_amazonmusic_setup(
                            module_settings,
                            self.session_storage_location,
                            gui_mode=bool(self.gui_handlers),
                        )
                    except ImportError:
                        pass

                module_controller = ModuleController(
                    module_settings=module_settings,
                    data_folder = os.path.join(self.data_folder_base, 'modules', module),
                    extensions = self.extensions,
                    temporary_settings_controller = TemporarySettingsController(module, self.session_storage_location),
                    module_error = ModuleError, # DEPRECATED
                    get_current_timestamp = true_current_utc_timestamp,
                    printer_controller = oprinter,
                    orpheus_options = OrpheusOptions(
                        debug_mode = advanced_settings.get('debug_mode', False),
                        quality_tier = QualityEnum[general_settings.get('download_quality', 'hifi').upper()],
                        disable_subscription_check = general_settings.get('disable_subscription_checks', advanced_settings.get('disable_subscription_checks', False)),
                        default_cover_options = CoverOptions(
                            file_type = ImageFileTypeEnum[covers_settings.get('external_format', 'png')],
                            resolution = covers_settings.get('main_resolution', 1400),
                            compression = CoverCompressionEnum[covers_settings.get('main_compression', 'high')]
                        ),
                        play_sound_on_finish = general_settings.get('play_sound_on_finish', True)
                    ),
                    gui_handlers = self.gui_handlers,
                    progress_bar_enabled = general_settings.get('progress_bar', True)
                )

                loaded_module = class_(module_controller)
                self.loaded_modules[module] = loaded_module

                # Check if module has settings
                settings = self.settings.get('modules', {}).get(module, {})
                temporary_session = read_temporary_setting(self.session_storage_location, module)
                if self.module_settings[module].login_behaviour is ManualEnum.orpheus:
                    # Login if simple mode (email or username + password) when requested by update_setting_storage
                    if temporary_session and temporary_session['clear_session'] and not advanced_settings.get('advanced_login_system', False):
                        hashes = {k: hash_string(str(v)) for k, v in settings.items()}
                        if not temporary_session.get('hashes') or \
                            any(k not in hashes or hashes[k] != v for k,v in temporary_session['hashes'].items() if k in self.module_settings[module].session_settings):
                            username_or_email = (settings.get('email') or settings.get('username') or '').strip()
                            password = (settings.get('password') or '').strip()
                            if username_or_email and password:
                                print('Logging into ' + self.module_settings[module].service_name)
                                try:
                                    loaded_module.login(settings['email'] if 'email' in settings else settings['username'], settings['password'])
                                except:
                                    set_temporary_setting(self.session_storage_location, module, 'hashes', None, {})
                                    raise
                                set_temporary_setting(self.session_storage_location, module, 'hashes', None, hashes)
                    if ModuleFlags.enable_jwt_system in self.module_settings[module].flags and temporary_session and \
                            temporary_session['refresh'] and not temporary_session['bearer']:
                        loaded_module.refresh_login()

                data_folder = os.path.join(self.data_folder_base, 'modules', module)
                if ModuleFlags.uses_data in self.module_settings[module].flags and not os.path.exists(data_folder): os.makedirs(data_folder)

                logging.debug(f'Orpheus: {module} module has been loaded')
                return loaded_module
            else:
                raise Exception(f'Error loading module: "{module}"') # TODO: replace with InvalidModuleError
        else:
            return self.loaded_modules[module]

    def update_module_storage(self): # Should be refactored eventually
        ## Settings
        old_settings, new_settings, global_settings, extension_settings, module_settings, new_setting_detected = {}, {}, {}, {}, {}, False

        for i in ['global', 'extensions', 'modules']:
            old_settings[i] = self.settings[i] if i in self.settings else {}

        for setting_type in self.default_global_settings:
            if setting_type in old_settings['global']:
                global_settings[setting_type] = {}
                for setting in self.default_global_settings[setting_type]:
                    # Also check if the type is identical
                    if (setting in old_settings['global'][setting_type] and
                            isinstance(self.default_global_settings[setting_type][setting],
                                       type(old_settings['global'][setting_type][setting]))):
                        global_settings[setting_type][setting] = old_settings['global'][setting_type][setting]
                    else:
                        global_settings[setting_type][setting] = self.default_global_settings[setting_type][setting]
                        new_setting_detected = True
            else:
                global_settings[setting_type] = self.default_global_settings[setting_type]
                new_setting_detected = True

        for i in self.extension_list:
            extension_information: ExtensionInformation = getattr(importlib.import_module(f'extensions.{i}.interface'), 'extension_settings', None)
            extension_type = extension_information.extension_type
            extension_settings[extension_type] = {} if 'extension_type' not in extension_information else extension_information[extension_type]
            old_settings['extensions'][extension_type] = {} if extension_type not in old_settings['extensions'] else old_settings['extensions'][extension_type]
            extension_settings[extension_type][i] = {} # This code regenerates the settings
            for j in extension_information.settings:
                if i in old_settings['extensions'][extension_type] and j in old_settings['extensions'][extension_type][i]:
                    extension_settings[extension_type][i][j] = old_settings['extensions'][extension_type][i][j]
                else:
                    extension_settings[extension_type][i][j] = extension_information.settings[j]
                    new_setting_detected = True

        advanced_login_mode = global_settings['advanced']['advanced_login_system']
        for i in self.module_list:
            module_settings[i] = {} # This code regenerates the settings
            if advanced_login_mode:
                settings_to_parse = self.module_settings[i].global_settings
            else:
                settings_to_parse = {**self.module_settings[i].global_settings, **self.module_settings[i].session_settings}
            if settings_to_parse:
                for j in settings_to_parse:
                    if i in old_settings['modules'] and j in old_settings['modules'][i]:
                        module_settings[i][j] = old_settings['modules'][i][j]
                    else:
                        module_settings[i][j] = settings_to_parse[j]
                        new_setting_detected = True
                # Preserve user-defined module keys that are not part of module schemas
                # (e.g. GUI-only toggles like modules.tidal.throttle).
                if i in old_settings['modules'] and isinstance(old_settings['modules'][i], dict):
                    for legacy_key, legacy_value in old_settings['modules'][i].items():
                        if legacy_key not in module_settings[i]:
                            module_settings[i][legacy_key] = legacy_value
            else:
                module_settings.pop(i)

        new_settings['global'] = global_settings
        new_settings['extensions'] = extension_settings
        new_settings['modules'] = module_settings

        ## Sessions
        with session_transaction(self.session_storage_location) as stored_sessions:
            sessions = stored_sessions
            if not ('advancedmode' in sessions and 'modules' in sessions and sessions['advancedmode'] == advanced_login_mode):
                sessions = {'advancedmode': advanced_login_mode, 'modules':{}}

            # in format {advancedmode, modules: {modulename: {default, type, custom_data, sessions: [sessionname: {##}]}}}
            # where ## is 'custom_session' plus if jwt 'access, refresh' (+ emailhash in simple)
            # in the special case of simple mode, session is always called default
            new_module_sessions = {}
            for i in self.module_list:
                # Clear storage if type changed
                new_module_sessions[i] = sessions['modules'][i] if i in sessions['modules'] else {'selected':'default', 'sessions':{'default':{}}}

                if self.module_settings[i].global_storage_variables: new_module_sessions[i]['custom_data'] = \
                    {j:new_module_sessions[i]['custom_data'][j] for j in self.module_settings[i].global_storage_variables \
                        if 'custom_data' in new_module_sessions[i] and j in new_module_sessions[i]['custom_data']}

                # Migration/Fix for list-based sessions (legacy or corrupted)
                if isinstance(new_module_sessions[i]['sessions'], list):
                     first_session = new_module_sessions[i]['sessions'][0] if new_module_sessions[i]['sessions'] else {}
                     new_module_sessions[i]['sessions'] = {'default': first_session}
                     new_module_sessions[i]['selected'] = 'default'

                for current_session in new_module_sessions[i]['sessions'].values():
                    # For simple login type only, as it does not apply to advanced login
                    if self.module_settings[i].login_behaviour is ManualEnum.orpheus and not advanced_login_mode:
                        hashes = {k:hash_string(str(v)) for k,v in module_settings.get(i, {}).items()}
                        if current_session.get('hashes'):
                            clear_session = any(k not in hashes or hashes[k] != v for k,v in current_session['hashes'].items() if k in self.module_settings[i].session_settings)
                        else:
                            clear_session = True
                    else:
                        clear_session = False
                    current_session['clear_session'] = clear_session

                    if ModuleFlags.enable_jwt_system in self.module_settings[i].flags:
                        if 'bearer' in current_session and current_session['bearer'] and not clear_session:
                            # Clears bearer token if it's expired
                            try:
                                time_left_until_refresh = json.loads(base64.b64decode(current_session['bearer'].split('.')[0]))['exp'] - true_current_utc_timestamp()
                                current_session['bearer'] = current_session['bearer'] if time_left_until_refresh > 0 else ''
                            except:
                                pass
                        else:
                            current_session['bearer'] = ''
                            current_session['refresh'] = ''
                    else:
                        if 'bearer' in current_session: current_session.pop('bearer')
                        if 'refresh' in current_session: current_session.pop('refresh')

                    if self.module_settings[i].session_storage_variables: current_session['custom_data'] = \
                        {j:current_session['custom_data'][j] for j in self.module_settings[i].session_storage_variables \
                            if 'custom_data' in current_session and j in current_session['custom_data'] and not clear_session}
                    elif 'custom_data' in current_session: current_session.pop('custom_data')

            stored_sessions.clear()
            stored_sessions.update({'advancedmode': advanced_login_mode, 'modules': new_module_sessions})
        _save_settings_safe(self.settings_location, new_settings)

        if new_setting_detected:
            if self.settings.get('global', {}).get('advanced', {}).get('debug_mode', False):
                print('New settings detected, or the configuration has been reset. Please update settings.json')
            # Don't exit in GUI mode - just print the message and continue
            # The GUI will handle showing appropriate messages to the user

    def get_merged_global_settings(self):
        """Returns global settings merged with defaults to ensure all keys exist."""
        merged = {}
        current_global = self.settings.get('global', {})
        for section_name, section_defaults in self.default_global_settings.items():
            if isinstance(section_defaults, dict):
                merged[section_name] = {**section_defaults, **current_global.get(section_name, {})}
            else:
                merged[section_name] = current_global.get(section_name, section_defaults)
        return merged

def _show_cli_spotify_warning(use_ansi_colors=True):
    """
    Shows a suspension warning before downloading with Spotify through the CLI.
    Includes a 10-second countdown that can be bypassed by pressing Enter, or cancelled via Ctrl+C.
    """
    import time
    import threading
    import sys

    red_start = "\033[91m\033[1m" if use_ansi_colors else ""
    yellow_start = "\033[93m\033[1m" if use_ansi_colors else ""
    color_reset = "\033[0m" if use_ansi_colors else ""
    print(f"\n{red_start}WARNING: Downloading from Spotify may suspend your account.{color_reset}")
    print(f"{yellow_start}RECOMMENDED: Only download tracks unavailable elsewhere.{color_reset}\n")
    print("If your account is suspended, contact support via the email you receive.")
    print("Within 5 days, you should get a password reset email to regain access.")
    print("(A 3rd suspension is permanent)\n")
    print("Press Enter to proceed immediately, or Ctrl+C to cancel.\n")

    stop_event = threading.Event()

    def wait_for_enter():
        try:
            sys.stdin.readline()
        except Exception:
            pass
        stop_event.set()

    input_thread = threading.Thread(target=wait_for_enter, daemon=True)
    input_thread.start()

    for count in range(10, 0, -1):
        if stop_event.is_set():
            break
        print(f"\rContinuing in {count}... ", end="", flush=True)
        time.sleep(1)

    # Clean up the countdown line in terminal
    print("\r" + " " * 30 + "\r", end="", flush=True)


def orpheus_core_download(orpheus_session: Orpheus, media_to_download, third_party_modules, separate_download_module, output_path, use_ansi_colors=True, on_album_done=None):
    run_start = time.perf_counter()
    # Get global settings merged with defaults to ensure all required keys exist
    global_settings = orpheus_session.get_merged_global_settings()
    downloader = Downloader(global_settings, orpheus_session.module_controls, oprinter, output_path, third_party_modules, use_ansi_colors)
    if on_album_done:
        # Called after every album (also each album of an artist download), e.g. to
        # deliver a staged album to the library while the next one downloads.
        _download_album = downloader.download_album

        def _album_then_hook(*a, **k):
            try:
                return _download_album(*a, **k)
            finally:
                on_album_done()
        downloader.download_album = _album_then_hook
    downloader.full_settings = orpheus_session.settings  # Add access to full settings including modules
    # Per-process temp dir so multiple OrpheusDL windows running at once don't share
    # or delete each other's temp files (was a fixed 'temp' -> WinError 32 on cleanup).
    _run_temp = os.path.join('temp', str(os.getpid()))
    try:   # folders left by runs that were stopped/killed before they could clean up
        from utils.temp_cleanup import sweep_stale_temp
        sweep_stale_temp('temp')
    except Exception:
        pass
    os.makedirs(_run_temp, exist_ok=True)
    downloader.temp_dir = os.path.abspath(_run_temp)
    import atexit
    atexit.register(shutil.rmtree, _run_temp, ignore_errors=True)   # also when the run ends early

    spotify_warning_shown = False

    for mainmodule, items in media_to_download.items():
        total_items_in_batch = len(items)

        # Show suspension warning once per CLI run for Spotify download backend
        if (mainmodule.lower() == 'spotify' or separate_download_module == 'spotify') and not spotify_warning_shown:
            _show_cli_spotify_warning(use_ansi_colors)
            spotify_warning_shown = True
        
        for index, media in enumerate(items, start=1):
            if ModuleModes.download not in orpheus_session.module_settings[mainmodule].module_supported_modes:
                raise Exception(f'{mainmodule} does not support track downloading') # TODO: replace with ModuleDoesNotSupportAbility

            # Load and prepare module
            music = orpheus_session.load_module(mainmodule)
            downloader.service = music
            downloader.service_name = mainmodule

            for i in third_party_modules:
                moduleselected = third_party_modules[i]
                if moduleselected:
                    moduleselected_lower = moduleselected.lower()
                    if moduleselected_lower not in orpheus_session.module_list:
                        raise Exception(f'{moduleselected} does not exist in modules.') # TODO: replace with InvalidModuleError
                    elif i not in orpheus_session.module_settings[moduleselected_lower].module_supported_modes:
                        raise Exception(f'Module {moduleselected} does not support {i}') # TODO: replace with ModuleDoesNotSupportAbility
                    else:
                        # If all checks pass, load up the selected module
                        orpheus_session.load_module(moduleselected_lower)

            downloader.third_party_modules = third_party_modules

            mediatype = media.media_type
            media_id = media.media_id

            downloader.download_mode = mediatype

            # Mode to download playlist using other service
            if separate_download_module != 'default' and separate_download_module != mainmodule:
                if mediatype is not DownloadTypeEnum.playlist:
                    raise Exception('The separate download module option is only for playlists.') # TODO: replace with ModuleDoesNotSupportAbility
                downloader.download_playlist(media_id, custom_module=separate_download_module, extra_kwargs=media.extra_kwargs)
            else:  # Standard download modes
                if mediatype is DownloadTypeEnum.album:
                    downloader.download_album(media_id, extra_kwargs=media.extra_kwargs)
                elif mediatype is DownloadTypeEnum.track:
                    downloader.set_indent_number(1)  # Set proper indentation for track downloads
                    
                    # For single track downloads, show Pass 1 only for Spotify (which has retry passes)
                    pass_indicator = f" (Pass 1)" if (total_items_in_batch > 1 and mainmodule.lower() == 'spotify') else ""
                    if total_items_in_batch > 1:
                        # Track headers should have 8 spaces indentation (don't drop the indent level)
                        downloader.print(f'Track {index}/{total_items_in_batch}{pass_indicator}')
                    
                    download_result = downloader.download_track(
                        media_id, 
                        number_of_tracks=total_items_in_batch,
                        extra_kwargs=media.extra_kwargs,
                        indent_level=1
                    )
                    
                    # Add rate limiting for individual track downloads (like from urls.txt)
                    # Only pause if track was actually downloaded (not skipped) and not the last track
                    downloader._handle_spotify_rate_limit_pause(download_result, index, total_items_in_batch, service_name_override=mainmodule.lower())
                    
                    # Collect rate-limited tracks for retry (only for Spotify and multiple tracks)
                    if (download_result == "RATE_LIMITED" and mainmodule.lower() == 'spotify' and 
                        total_items_in_batch > 1):
                        # Store rate-limited track info for later retry
                        if not hasattr(downloader, 'rate_limited_tracks'):
                            downloader.rate_limited_tracks = []
                        downloader.rate_limited_tracks.append({
                            'media': media,
                            'original_index': index
                        })
                elif mediatype is DownloadTypeEnum.playlist:
                    downloader.download_playlist(media_id, extra_kwargs=media.extra_kwargs)
                elif mediatype is DownloadTypeEnum.artist:
                    downloader.download_artist(media_id, extra_kwargs=media.extra_kwargs)
                elif mediatype is DownloadTypeEnum.label:
                    downloader.download_label(media_id, extra_kwargs=media.extra_kwargs)
                else:
                    raise Exception(f'\tUnknown media type "{mediatype}"')

        # Handle retry for rate-limited individual tracks (only for Spotify and multiple tracks)
        if mainmodule.lower() == 'spotify' and total_items_in_batch > 1:
            # Add blank line after all tracks are processed
            print()
            
            if hasattr(downloader, 'rate_limited_tracks') and downloader.rate_limited_tracks:
                num_deferred = len(downloader.rate_limited_tracks)
                downloader.print(f'{num_deferred} tracks deferred due to rate limiting. Retrying...', drop_level=0)
                
                for i, retry_info in enumerate(downloader.rate_limited_tracks):
                    media = retry_info['media']
                    original_index = retry_info['original_index']
                    
                    downloader.print(f'Track {original_index}/{total_items_in_batch} (Retry Pass)', drop_level=1)
                    
                    download_result = downloader.download_track(
                        media.media_id,
                        number_of_tracks=total_items_in_batch,
                        extra_kwargs=media.extra_kwargs,
                        indent_level=1
                    )
                    
                    # Add 30-second pause between retry tracks (except for the last one)
                    if i < len(downloader.rate_limited_tracks) - 1:
                        print()  # Add blank line before pause message
                        downloader.print('Pausing 30 seconds to prevent rate limiting...', drop_level=1)
                        time.sleep(30)
                
                # Clear the rate-limited tracks list after retry
                downloader.rate_limited_tracks = []
            else:
                # Show "no tracks deferred" message only for multiple track downloads
                downloader.print('No tracks were deferred due to rate limiting.', drop_level=0)
                print()  # Add blank line after message

    # Some single-track paths do not pass through the concurrent batch timer.
    # Keep the summary meaningful without replacing a more detailed batch timer.
    if downloader.total_download_time <= 0:
        downloader.total_download_time = time.perf_counter() - run_start

    # PR #2: end-of-run download summary (counts + errors)
    downloader.print_download_summary()

    shutil.rmtree(_run_temp, ignore_errors=True)  # only this run's temp; tolerate locked files
