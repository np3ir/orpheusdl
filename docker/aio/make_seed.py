"""Build-time: write /app/settings.seed.json = OrpheusDL's own default settings
(every module's defaults included) + the owner's tested folder layout and quality
choices (settings.house.json: no paths, no accounts), pointed at /music."""
import json, os, sys
os.chdir('/app'); sys.path.insert(0, '/app')
from orpheus.core import Orpheus
Orpheus()  # writes config/settings.json from the core + module templates
with open('config/settings.json', encoding='utf-8') as f:
    s = json.load(f)
with open('/tmp/settings.house.json', encoding='utf-8') as f:
    for section, values in json.load(f)['global'].items():
        s['global'].setdefault(section, {}).update(values)
s['global']['general']['download_path'] = '/music/'
s['global']['artist_best_quality']['library_root'] = '/music'
with open('settings.seed.json', 'w', encoding='utf-8') as f:
    json.dump(s, f, indent=4)
