# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import collect_all

datas = [('web', 'web'), ('docs', 'docs'), ('lua_corpus.db', '.'), ('strings.conf', '.'), ('field_codes.json', '.')]
datas.append(('ypk520/520-strings.conf', 'ypk520'))
binaries = []
# textnorm / rules21 / textsim / official 都是在函数里 import 的，显式列出来免得漏打
hiddenimports = [
    'luaforge', 'lua_sandbox', 'fields', 'fieldmap', 'backend.server', 'ygoengine',
    'textnorm', 'rules21', 'textsim', 'official', 'cardfmt', 'markdown_it', 'timing_rules',
]
hiddenimports += collect_submodules('uvicorn')
hiddenimports += collect_submodules('ygoengine')
tmp_ret = collect_all('llama_cpp')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('lupa')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['run_backend.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # luaforge.make_gen() 里有函数内的 `from transformers import`，PyInstaller 会顺着摸到
    # torch/scipy/sklearn 全家（实测 _internal 从 122MB 涨到 5GB）。
    # 桌面版只做规则生成，不需要 transformers，一律排除。
    excludes=[
        'torch', 'transformers', 'tokenizers', 'accelerate', 'datasets', 'safetensors',
        'sklearn', 'scipy', 'pandas', 'pyarrow', 'bitsandbytes', 'matplotlib',
        'IPython', 'notebook', 'jupyter', 'tensorflow', 'onnxruntime',
        'PIL', 'cv2', 'numba', 'llvmlite', 'xgboost', 'lightgbm',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ygo-backend',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='ygo-backend',
)
