"""Stand-in for prepare_rootfs.py: accepts an 'APK' whose bytes contain b'1109'."""
import argparse, os, sys
p = argparse.ArgumentParser()
p.add_argument('--apk'); p.add_argument('--worker'); p.add_argument('--output'); p.add_argument('--arch')
a = p.parse_args()
data = open(a.apk, 'rb').read()
if b'1109' not in data:
    print('unsupported Apple library: libstoreservicescore.so'); sys.exit(1)
if os.path.exists(a.output):
    print('output must not exist'); sys.exit(1)
os.makedirs(os.path.join(a.output, 'data/data/com.apple.android.music/files'))
open(os.path.join(a.output, 'worker-profile.json'), 'w').write('{}')
print('Staged verified x86_64 rootfs; no account data included.')
