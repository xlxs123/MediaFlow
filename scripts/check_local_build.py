"""Check the local folder build without any release-signing/update dependency."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from utils.branding import APP_VERSION

TOOL_HASHES = {
    'yt-dlp.exe': '66674953fe251b89f4d08c5f0e35e0728679bd67ab3d7d05c0562af101dd3e7a',
    'ffmpeg.exe': '1cbff81436de6364012b356726b46edfde4200f9d38d4622ff4f4978af0218f8',
    'ffprobe.exe': '3298debc7334bc482b771541ada41e5f6208f6e4014fc644ed7ebd0ac5cd9709',
}
FORBIDDEN_MODULES = ('core.update_', 'ui.update_dialog', 'cryptography', 'cffi', 'pycparser')


def sha256(path):
    with Path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def check(directory, identity):
    directory = Path(directory).resolve()
    required = ('MediaFlow.exe', '_internal/base_library.zip', '_internal/python314.dll',
                '_internal/PySide6/Qt6Core.dll', 'tools/MediaFlow.Recycle.exe',
                'tools/webview2/MediaFlow.WebView2Host.exe',
                'tools/webview2/WebView2Loader.dll',
                'tools/webview2/Microsoft.Web.WebView2.Core.dll', 'licenses', 'LOCAL_ROLLBACK.md')
    for name in required:
        path = directory / name
        if not path.exists() or path.is_symlink() or path.is_junction():
            raise ValueError('本地发布目录缺少实际文件或包含重解析路径：' + name)
    for name, expected in TOOL_HASHES.items():
        if sha256(directory / 'tools' / name) != expected:
            raise ValueError('固定工具 SHA-256 不匹配：' + name)
    from PyInstaller.archive.readers import CArchiveReader
    archive = CArchiveReader(str(directory / 'MediaFlow.exe'))
    pyz = archive.open_embedded_archive('PYZ.pyz')
    prohibited = [name for name in pyz.toc if name.startswith(FORBIDDEN_MODULES)]
    if prohibited or (directory / '_internal/assets/update-channel.json').exists():
        raise ValueError('本地版仍包含软件更新或签名模块：' + ', '.join(prohibited))
    if (identity.get('app_version') != APP_VERSION or not identity.get('packaged')
            or not identity.get('local_only') or identity.get('application_signing_enabled') is not False
            or identity.get('update_module_loaded') is not False):
        raise ValueError('实际 EXE 标识未证明本地无签名构建。')
    for feature in ('dash', 'track', 'organization', 'storage', 'migration'):
        if identity.get(feature + '_module_loaded') is not True:
            raise ValueError('实际 EXE 缺少原有功能：' + feature)
    files = []
    for path in sorted(directory.rglob('*')):
        if path.is_symlink() or path.is_junction():
            raise ValueError('发布树含重解析路径：' + str(path))
        if path.is_file():
            files.append({'path': path.relative_to(directory).as_posix(),
                          'size': path.stat().st_size, 'sha256': sha256(path)})
    return {'passed': True, 'app_version': APP_VERSION, 'directory': str(directory),
            'packaging': 'onedir', 'pyz_module_count': len(pyz.toc),
            'forbidden_modules_found': prohibited, 'runtime_identity': identity, 'files': files}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--release-dir', required=True)
    parser.add_argument('--runtime-identity', required=True)
    parser.add_argument('--report', required=True)
    args = parser.parse_args()
    identity = json.loads(Path(args.runtime_identity).read_text(encoding='utf-8'))
    result = check(args.release_dir, identity)
    Path(args.report).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'passed': True, 'files': len(result['files']),
                      'pyz_modules': result['pyz_module_count'], 'packaging': 'onedir'}))


if __name__ == '__main__':
    main()
