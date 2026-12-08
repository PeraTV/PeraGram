import gzip
import io
import sys
import tarfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION = '2.4.0'
CONTROL = f'''Package: peragram
Version: {VERSION}
Section: net
Priority: optional
Architecture: all
Maintainer: PeraGram
Depends: python3 (>= 3.10), python3-gi, python3-gi-cairo, gir1.2-gtk-4.0, python3-pip
Description: Interface GTK para copiar mensagens autorizadas do Telegram
 Busca por grupos, seleção de tópicos e envio em lotes com pausa.
'''


def tar(entries):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w', format=tarfile.USTAR_FORMAT) as archive:
        dirs = set()
        for name, content, mode in entries:
            for parent in reversed(Path(name).parents):
                name_dir = parent.as_posix()
                if name_dir == '.' or name_dir in dirs:
                    continue
                dirs.add(name_dir)
                info = tarfile.TarInfo('./' + name_dir)
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                archive.addfile(info)
            info = tarfile.TarInfo('./' + name)
            info.mode, info.size = mode, len(content)
            archive.addfile(info, io.BytesIO(content))
    return gzip.compress(output.getvalue(), mtime=0)


def ar_member(name, content):
    header = f'{name + "/":<16}{0:<12}{0:<6}{0:<6}{0o100644:<8o}{len(content):<10}`\n'
    return header.encode('ascii') + content + (b'\n' if len(content) % 2 else b'')


def build(directory):
    directory.mkdir(parents=True, exist_ok=True)
    entries = [('usr/bin/peragram', b'#!/bin/sh\nexec python3 /usr/lib/peragram/peragram_gtk.py "$@"\n', 0o755),
               ('usr/share/applications/br.pera.peragram.desktop', (ROOT/'linux'/'peragram.desktop').read_bytes(), 0o644),
               ('usr/share/icons/hicolor/256x256/apps/br.pera.peragram.png', (ROOT/'linux'/'peragram.png').read_bytes(), 0o644)]
    files = [ROOT/'linux'/'peragram_gtk.py', ROOT/'native'/'peragram_service.py']
    files.extend(ROOT/'core'/name for name in ('telegram_core.py', 'text_filter.py', 'release_updates.py'))
    entries.extend((f'usr/lib/peragram/{path.name}', path.read_bytes(), 0o644) for path in files)
    entries.extend((f'usr/lib/peragram/vendor/{path.name}', path.read_bytes(), 0o644)
                   for path in sorted((ROOT/'core'/'vendor').glob('*')) if path.is_file())
    output = directory / f'peragram_{VERSION}_all.deb'
    with output.open('wb') as file:
        file.write(b'!<arch>\n')
        file.write(ar_member('debian-binary', b'2.0\n'))
        file.write(ar_member('control.tar.gz', tar([('control', CONTROL.encode(), 0o644)])))
        file.write(ar_member('data.tar.gz', tar(entries)))
    return output


if __name__ == '__main__':
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT/'dist'))
