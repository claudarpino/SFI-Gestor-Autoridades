"""Construye y comprueba una entrega Windows en un directorio nuevo."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from shutil import make_archive


def main():
    root = Path(__file__).resolve().parent
    subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-v'], cwd=root, check=True)
    dist = root / 'dist'
    dist.mkdir(exist_ok=True)
    build = Path(tempfile.mkdtemp(prefix='SFI-0.6.0-RC1-', dir=dist))
    # Qt uses the Windows ICU runtime. Unrelated applications on PATH can supply
    # an identically named DLL with a different ABI.
    windows = Path(os.environ['SystemRoot'])
    build_env = {**os.environ, 'PATH': os.pathsep.join(map(str, (
        windows / 'System32', windows, Path(sys.executable).parent, Path(sys.base_prefix))))}
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run([sys.executable, '-m', 'PyInstaller', '--windowed', '--onedir',
                        '--distpath', str(build), '--workpath', tmp, '--specpath', tmp,
                        '--hidden-import', 'xml.sax.expatreader',
                        '--name', 'SFI-Autoridades', str(root / 'app.py')], cwd=root, env=build_env, check=True)
    exe = build / 'SFI-Autoridades' / 'SFI-Autoridades.exe'
    subprocess.run([str(exe), '--verificar-paquete'], check=True, timeout=120,
                   env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
    archive = make_archive(str(build / 'SFI-Autoridades-0.6.0-RC1-Windows'), 'zip',
                           root_dir=build, base_dir='SFI-Autoridades')
    print(archive)


if __name__ == '__main__':
    main()
