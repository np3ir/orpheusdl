"""gamdl's Python files + the Android library -> a wheel. Only the unused extras are left out."""
import base64
import hashlib
import os
import zipfile

SRC, TAG = 'gamdl/src/gamdl', 'cp312-cp312-android_29_arm64_v8a'
os.makedirs('wheels', exist_ok=True)
info = open('gamdl/PKG-INFO', encoding='utf-8').read()
files = {'gamdl/_native.abi3.so': open('target/_native.abi3.so', 'rb').read()}
for folder, _, names in os.walk(SRC):
    for name in names:
        if '__pycache__' not in folder:
            path = os.path.join(folder, name)
            files['gamdl/' + os.path.relpath(path, SRC).replace(os.sep, '/')] = open(path, 'rb').read()
dist = 'gamdl-5.0.dist-info/'
files[dist + 'METADATA'] = info.encode()
files[dist + 'WHEEL'] = f'Wheel-Version: 1.0\nGenerator: empaquetar\nRoot-Is-Purelib: false\nTag: {TAG}\n'.encode()
record = ''.join(f"{n},sha256={base64.urlsafe_b64encode(hashlib.sha256(d).digest()).rstrip(b'=').decode()},{len(d)}\n" for n, d in files.items())
files[dist + 'RECORD'] = (record + dist + 'RECORD,,\n').encode()
with zipfile.ZipFile(f'wheels/gamdl-5.0-{TAG}.whl', 'w', zipfile.ZIP_DEFLATED) as z:
    for name, data in files.items():
        z.writestr(name, data)
print('wheel', len(files), 'files')
