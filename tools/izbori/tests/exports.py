"""Builds a ЦИК export.zip from the trimmed real files of tests/fixtures/<election>/, with the folder name in cp866
and no UTF-8 flag, as ЦИК writes it."""
import io
import zipfile
from pathlib import Path

FIX = Path(__file__).resolve().parent / 'fixtures'
FOLDER = 'Актуализирана база данни'


def export(election, change=None, folder=FOLDER, encoding='cp866'):
    """`change` is {file kind: function(bytes) -> bytes}."""
    name = folder.encode(encoding)
    # zipfile would mark a Cyrillic name as UTF-8: write an ASCII placeholder of the same length, then put the bytes in
    holder = 'F' * len(name)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as z:
        for path in sorted((FIX / election).iterdir()):
            data = path.read_bytes()
            kind = path.name.rsplit('_', 1)[0]
            if change and kind in change:
                data = change[kind](data)
            if data is not None:
                z.writestr(f'{holder}/{path.name}', data)
        z.writestr('suemg/01/010100001.bin', b'\x00')
    return buffer.getvalue().replace(holder.encode(), name)
