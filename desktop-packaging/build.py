"""Build the native sidecar for the current Rust host (not cross compilation)."""
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
target = subprocess.check_output(['rustc', '--print', 'host-tuple'], text=True).strip()
if not target or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in target):
    raise SystemExit('invalid Rust host tuple')
work = root / 'desktop-packaging' / 'build'
output = root / 'desktop-packaging' / 'out'
name = 'budian-backend'
subprocess.run([
    sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile',
    '--name', name, '--distpath', str(output), '--workpath', str(work),
    '--specpath', str(work), '--paths', str(root / 'backend'),
    '--collect-submodules', 'budian_harness', '--collect-submodules', 'uvicorn',
    '--add-data', f'{root / "dist"}{__import__("os").pathsep}dist',
    str(root / 'desktop-packaging' / 'sidecar.py'),
], check=True, cwd=root)
ext = '.exe' if sys.platform == 'win32' else ''
dest = root / 'src-tauri' / 'binaries' / f'{name}-{target}{ext}'
dest.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(output / f'{name}{ext}', dest)
print(f'Created {dest}')
