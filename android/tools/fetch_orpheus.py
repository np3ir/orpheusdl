"""Build app/src/main/assets/orpheus.zip from the pinned OrpheusDL commits."""
import io
import tarfile
import urllib.request
import zipfile
from pathlib import Path

SOURCES = [
    # (repository, commit, folder inside the zip, what to keep; empty = everything)
    ('np3ir/orpheusdl', '98f25dc4314eac5ce0ae760fc1401f552fc3ad01', '',
     ('orpheus/', 'utils/', 'modules/__init__.py', 'artist_best_quality.py')),
    ('np3ir/orpheusdl-qobuz', '64f1c03a20b44f90ba3e6b6aef521a7de0abe23c', 'modules/qobuz/', ()),
    ('np3ir/orpheusdl-tidal', '8c14da28af75fedae935c857b972aae79ae9c4fc', 'modules/tidal/', ()),
    ('np3ir/OrpheusDL-deezer', 'f41402912a32bf3d24c60448431ab2a10c292a70', 'modules/deezer/', ()),
    ('np3ir/orpheusdl-applemusic', '313d4302242ce75af9a810b32f334d0f8915dc19', 'modules/applemusic/', ()),
    # Only the reader of its public page: nothing that downloads or uses a Spotify account.
    ('np3ir/orpheusdl-spotify', 'ec2f70673bf78fb7804154ba75a6436552f16192', 'utils/', ('spotify_embed_api.py',)),
]
TARGET = Path(__file__).resolve().parents[1] / 'app/src/main/assets/orpheus.zip'


def main():
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(TARGET, 'w', zipfile.ZIP_DEFLATED) as out:
        for repo, commit, prefix, keep in SOURCES:
            url = f'https://codeload.github.com/{repo}/tar.gz/{commit}'
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read()
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                for member in tar:
                    name = member.name.split('/', 1)[-1]
                    if member.isfile() and (not keep or name.startswith(keep)):
                        out.writestr(prefix + name, tar.extractfile(member).read())
            print(repo, commit)
        out.writestr('VERSION', '\n'.join(f'{repo} {commit} {" ".join(keep)}' for repo, commit, _, keep in SOURCES))
    print(TARGET, TARGET.stat().st_size, 'bytes')


if __name__ == '__main__':
    main()
