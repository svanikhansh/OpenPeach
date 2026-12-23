# 2. Environment: the Python 3.13 interpreter for kickmix, and the GPUs (reported, not needed)
def find_py313():
    if sys.version_info[:2] == (3, 13):
        return sys.executable
    for name in ('python3.13', '/usr/bin/python3.13', '/usr/local/bin/python3.13', '/opt/conda/bin/python3.13'):
        p = shutil.which(name) or (name if Path(name).is_file() else None)
        if p:
            return p
    # Last resort (needs Internet on): a uv-managed CPython 3.13 with numpy and scipy.
    print('Kernel is Python', platform.python_version(), '- installing CPython 3.13 with uv ...')
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'uv'], check=True)
    venv = WORK / 'py313'
    subprocess.run([sys.executable, '-m', 'uv', 'venv', '--python', '3.13', str(venv)], check=True)
    py = str(venv / 'bin' / 'python')
    subprocess.run([sys.executable, '-m', 'uv', 'pip', 'install', '--python', py, 'numpy', 'scipy'], check=True)
    return py

PY = find_py313()
ver = subprocess.run([PY, '-c', 'import sys, numpy, scipy; print(sys.version.split()[0], numpy.__version__, scipy.__version__)'],
                     capture_output=True, text=True, check=True).stdout.strip()
print('kickmix interpreter:', PY, '| python, numpy, scipy =', ver)
if platform.system() != 'Linux' or platform.machine() != 'x86_64':
    raise RuntimeError('The competition kickmix.so needs x86-64 Linux.')

try:
    gpus = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total,driver_version', '--format=csv,noheader'],
                          capture_output=True, text=True, timeout=20).stdout.strip().splitlines()
except Exception:
    gpus = []
print('GPUs:', gpus or 'none', '(kickmix and the verifiers are CPU-only; the GPUs are not used for scoring)')
try:
    import torch
    print('torch', torch.__version__, '| CUDA', torch.version.cuda, '| available', torch.cuda.is_available(),
          '| devices', [torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())],
          '| VQCC_NO_GPU' if os.environ.get('VQCC_NO_GPU') == '1' else '')
except Exception as exc:
    print('torch not available in the kernel Python:', exc, '(the optional GPU stages will be skipped)')