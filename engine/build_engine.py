"""Bundle the Python engine into one folder program with PyInstaller (Mac and Windows):
build/dist/montage-engine/montage-engine(.exe)"""
import os, subprocess, sys

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(root)
sep = os.pathsep                                       # ':' on Mac, ';' on Windows
cmd = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--name', 'montage-engine',
       '--distpath', 'build/dist', '--workpath', 'build/pyi', '--specpath', 'build',
       '--paths', 'engine', '--collect-data', 'librosa', '--collect-submodules', 'librosa', '--collect-data', 'cv2',
       '--add-data', os.path.join(root, 'engine', 'default_template.json') + sep + '.']
for m in ('prepare_media', 'analyze_song', 'auto_plan', 'montage', 'tools', 'scenes', 'templates', 'grouping',
          'scipy.cluster.hierarchy', 'scipy.spatial.distance'):
    cmd += ['--hidden-import', m]
cmd.append(os.path.join('engine', 'cli.py'))
subprocess.run(cmd, check=True)
exe = 'montage-engine.exe' if os.name == 'nt' else 'montage-engine'
print('Built: ' + os.path.join('build', 'dist', 'montage-engine', exe))
