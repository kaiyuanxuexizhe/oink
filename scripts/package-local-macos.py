#!/usr/bin/env python3
"""Build a complete, ad-hoc signed local Mac edition; never installs or uploads."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]

def run(*args, **kw):
    print('+', ' '.join(map(str, args)), flush=True)
    return subprocess.run(list(map(str, args)), check=True, **kw)

def output(*args):
    return subprocess.check_output(list(map(str, args)), text=True, cwd=ROOT).strip()

def plist(path, info):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(info))

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sequence', type=int, default=1, help='Local build sequence (upstream range 1..999)')
    p.add_argument('--output-root', type=Path, default=ROOT.parent / 'artifacts')
    p.add_argument('--reuse-binaries', type=Path, help='Resume this script\'s existing build directory after packaging failure')
    a = p.parse_args()
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        p.error('This local packaging entry currently supports Apple Silicon Macs only')
    if sys.version_info < (3, 11):
        p.error('Python 3.11+ required by upstream provenance helpers')
    if output('git', 'status', '--porcelain', '--untracked-files=normal'):
        p.error('Commit your source changes first; this builds exactly HEAD')
    commit = output('git', 'rev-parse', 'HEAD')
    packaging_commit = commit
    outroot = a.output_root.resolve()
    if outroot.is_relative_to(ROOT):
        p.error('Outputs and caches must be outside the Git repository')
    outroot.mkdir(parents=True, exist_ok=True)
    if a.reuse_binaries:
        work = a.reuse_binaries.resolve()
        previous = json.loads((work / 'local-build.json').read_text())
        commit = previous['commit']
    else:
        work = outroot / (time.strftime('%Y%m%d-%H%M%S') + '-' + commit[:8])
        work.mkdir()
        archive = work / 'source.tar'
        run('git', '-C', ROOT, 'archive', '--format=tar', '-o', archive, 'HEAD')
        (work / 'source').mkdir()
        run('tar', '-xf', archive, '-C', work / 'source')
        archive.unlink()
    source = work / 'source'
    sys.path[:0] = [str(source / 'build-support'), str(source / 'packaging/macos')]
    from provenance import source_inventory, source_tree_sha256
    inventory = source_inventory(source)
    tree = source_tree_sha256(source, inventory)
    if a.reuse_binaries and source_tree_sha256(ROOT, source_inventory(ROOT)) != tree:
        p.error('Resume requires identical product sources; rebuild after product changes')
    snapshot = work / 'source-inventory.json'
    snapshot.write_text(json.dumps({'schema': 1, 'files': inventory}))
    identity = json.loads((source / 'packaging/identity.json').read_text())
    if json.loads((source / 'packaging/update-trust.json').read_text())['mac']['enabled']:
        p.error('Local edition must disable official Mac updates before building')
    env = os.environ.copy()
    tools = ROOT.parent / 'toolchains'
    if (tools / 'cargo/bin/cargo').exists():
        env['CARGO_HOME'] = str(tools / 'cargo')
        env['RUSTUP_HOME'] = str(tools / 'rustup')
        env['PATH'] = str(tools / 'cargo/bin') + os.pathsep + env['PATH']
    env['CARGO_TARGET_DIR'] = str(outroot.parent / 'cache/target')
    env['npm_config_cache'] = str(outroot.parent / 'cache/npm')
    # Upstream shell helpers call python3: keep them on this interpreter, not macOS Python 3.9.
    toolbin = work / 'tool-bin'
    toolbin.mkdir(exist_ok=True)
    if not (toolbin / 'python3').exists():
        (toolbin / 'python3').symlink_to(sys.executable)
    env['PATH'] = str(toolbin) + os.pathsep + env['PATH']
    about = subprocess.run(['cargo', 'about', '--version'], env=env, capture_output=True, text=True)
    if about.returncode or not about.stdout.strip().endswith('0.9.2'):
        run('cargo', 'install', 'cargo-about', '--version', '0.9.2', '--locked', '--features', 'cli', env=env)
    versions = {}
    for name, command in {'cargo_about':['cargo','about','--version'], 'rust':['rustc','--version'], 'node':['node','--version'], 'npm':['npm','--version'], 'cmake':['cmake','--version'], 'xcode':['xcodebuild','-version'], 'swift':['xcrun','swiftc','--version']}.items():
        versions[name] = subprocess.check_output(command, env=env, text=True).strip()
    if not versions['rust'].startswith('rustc 1.99.0 ') or versions['node'] != 'v24.14.1' or versions['npm'] != '11.11.0':
        p.error('Use upstream-pinned Rust 1.99.0, Node 24.14.1, npm 11.11.0')
    from versioning import package_build
    build = package_build(a.sequence, True)
    record = {'edition':'本机构建版', 'commit':commit, 'packaging_commit':packaging_commit, 'upstream_commit': output('git','rev-parse','upstream/main'), 'branch':output('git','branch','--show-current'), 'source_tree_sha256':tree, 'dependencies': versions, 'signing':'ad-hoc', 'notarized':False, 'automatic_updates':False}
    (work / 'local-build.json').write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n')
    binary = Path(env['CARGO_TARGET_DIR']) / 'aarch64-apple-darwin/release'
    if not a.reuse_binaries:
        run(sys.executable, source / 'build-support/build.py', '--target','aarch64-apple-darwin', '--source-tree-sha256',tree, '--source-inventory',snapshot, '--build',build, '--source-commit',commit, '--symbols-output',work / 'symbols', cwd=source, env=env)
        run('npm','run','-w','apps/oink','test',cwd=source,env=env)
    provenance = json.loads((binary / 'release-build.json').read_text())
    if provenance['source_tree_sha256'] != tree or provenance['source_commit'] != commit:
        p.error('Cached binaries do not match source provenance')
    for name, sha in provenance['files'].items():
        if hashlib.sha256((binary/name).read_bytes()).hexdigest() != sha:
            p.error('Cached binary hash mismatch: '+name)
    spec = importlib.util.spec_from_file_location('mac_builder',source / 'packaging/macos/build.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from localizations import DECLARATIONS, STRINGS, write_localizations
    from payload import copy_notices
    from versioning import macos_version_fields
    app = work / 'Oink 本机构建版.app'
    if app.exists():
        shutil.rmtree(app)
    resources = app / 'Contents/Resources'
    mac = app / 'Contents/MacOS'
    resources.mkdir(parents=True)
    mac.mkdir()
    b = identity['binaries']
    localid = 'com.hachiwii.oink.local'
    version = provenance['version']
    common_info = dict(CFBundlePackageType='APPL', **macos_version_fields(version,build), LSMinimumSystemVersion='14.2', LSUIElement=True, NSHighResolutionCapable=True, **DECLARATIONS)
    def bundle(path, executable, identifier, name='Oink', **extras):
        (path/'Contents/MacOS').mkdir(parents=True,exist_ok=True)
        plist(path/'Contents/Info.plist',dict(common_info,CFBundleExecutable=executable,CFBundleIdentifier=identifier,CFBundleName=name,CFBundleDisplayName=name,**extras))
        write_localizations(path)
    for role in ['backend','agent','crash_collector']:
        shutil.copy2(binary/b[role],mac/b[role])
    bundle(app,b['backend'],localid,'Oink 本机构建版', NSBonjourServices=[identity['bonjour_service']],CFBundleIconFile='icon.icns')
    info=plistlib.loads((app/'Contents/Info.plist').read_bytes())
    info.update(STRINGS['en'])
    info['CFBundleName']=info['CFBundleDisplayName']='Oink 本机构建版'
    info['OinkAppGroup']='local.com.hachiwii.oink.files'
    plist(app/'Contents/Info.plist',info)
    write_localizations(app,permissions=True)
    shutil.copy2(source/'apps/oink/src-tauri/icons/icon.icns',resources/'icon.icns')
    helper=app/'Contents/Helpers/Oink.app'
    bundle(helper,b['ui'],localid+'.ui',CFBundleIconFile='icon.icns')
    (helper/'Contents/Resources').mkdir(exist_ok=True)
    shutil.copy2(resources/'icon.icns',helper/'Contents/Resources/icon.icns')
    shutil.copy2(binary/b['ui'],helper/'Contents/MacOS'/b['ui'])
    ext=app/'Contents/PlugIns/OinkFileProvider.appex'
    finder=app/'Contents/PlugIns/OinkFinderSync.appex'
    paste=app/'Contents/Helpers/OinkPaste.app'
    group='local.com.hachiwii.oink.files'
    bundle(ext,b['file_provider_extension'],localid+'.fileprovider','Oink File Provider',OinkAppGroup=group,NSExtension=dict(NSExtensionPointIdentifier='com.apple.fileprovider-nonui',NSExtensionPrincipalClass='OinkFileProvider',NSExtensionFileProviderDocumentGroup=group,NSExtensionFileProviderSupportsEnumeration=True))
    bundle(finder,'OinkFinderSync',localid+'.findersync','Oink Finder',OinkAppGroup=group,NSExtension=dict(NSExtensionPointIdentifier='com.apple.FinderSync',NSExtensionPrincipalClass='OinkFinderSync'))
    for extension in [ext,finder]:
        info=plistlib.loads((extension/'Contents/Info.plist').read_bytes());info['CFBundlePackageType']='XPC!';plist(extension/'Contents/Info.plist',info)
    bundle(paste,'OinkPaste',localid+'.paste','Oink Paste',OinkAppGroup=group)
    native=work/'native';native.mkdir(exist_ok=True)
    generated=native/'ReleaseIdentity.swift'
    generated.write_text('enum ReleaseIdentity {\n'+ '\n'.join('static let '+k+' = '+json.dumps(v,ensure_ascii=False) for k,v in dict(appGroupKey='OinkAppGroup',domain='oink-local-files',displayName='Oink 本机构建版',subsystem=localid+'.fileprovider').items())+'\n}\n')
    swift=['xcrun','swiftc','-swift-version','5','-O','-target','arm64-apple-macos14.2','-parse-as-library','-D','OINK_RELEASE']
    run('xcrun','clang','-O2','-std=c11','-target','arm64-apple-macos14.2','-c',source/'apps/file-provider/CrashCapture.c','-o',native/'crash.o')
    module.compile_finder_extension(swift,finder/'Contents/MacOS/OinkFinderSync')
    module.compile_paste_helper(swift,paste/'Contents/MacOS/OinkPaste')
    module.compile_provider_extension(swift,generated,native/'crash.o',ext/'Contents/MacOS'/b['file_provider_extension'])
    manager=dict(CFBundleIdentifier=localid,CFBundleName='Oink 本机构建版',OinkAppGroup=group,**macos_version_fields(version,build))
    plist(native/'manager.plist',manager)
    run(*swift,'-Xlinker','-sectcreate','-Xlinker','__TEXT','-Xlinker','__info_plist','-Xlinker',native/'manager.plist',generated,*[source/'apps/file-provider'/f for f in ['Shared.swift','Upgrade.swift','ContainerCleanup.swift','Uninstall.swift','NativeReceived.swift','Manager.swift']],'-o',mac/b['file_provider_manager'])
    (finder/'Contents/Resources').mkdir(exist_ok=True)
    for f in (source/'apps/finder-sync/Resources').glob('*.png'):
        shutil.copy2(f,finder/'Contents/Resources'/f.name)
    run('bash',source/'apps/audio-plugin/build.sh',native/'audio',tree,'arm64',env=env)
    audio=resources/'AudioPlugin';audio.mkdir()
    plugin=audio/'OinkMicrophone.driver'
    shutil.copytree(native/'audio/OinkMicrophone.driver',plugin)
    shutil.copy2(source/'apps/audio-plugin/install.sh',audio/'install.sh')
    copy_notices(resources)
    from report_manifest import write_manifest
    write_manifest(resources/'report-manifest.json', tree, version, build, [('agent',mac/b['backend']),('agent',mac/b['agent']),('ui_rust',helper/'Contents/MacOS'/b['ui']),('file_provider',ext/'Contents/MacOS'/b['file_provider_extension'])])
    shutil.copy2(resources/'report-manifest.json',helper/'Contents/Resources/report-manifest.json')
    record.update(source_commit=commit,version=version,build=build,limitations=['File Provider and Finder shared App Groups lack an Apple team entitlement; not supported in this local edition.','Virtual microphone installation requires official Team 893V37X2CW and is not supported.','In-app authenticated DMG updates require the official team; upgrade manually.'])
    (resources/'oink-build.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    (resources/'本机构建版.txt').write_text('本机构建版：临时签名、未公证。自动更新已关闭；通过源码重新打包升级。Finder/File Provider 与虚拟麦克风安装不支持。\n')
    from macos_imports import verify_imports
    verify_imports([app],'14.2')
    # No borrowed Apple team or restricted App Group entitlements on a local signature.
    plist(native/'host-entitlements.plist',{'com.apple.security.device.audio-input':True})
    for target,identifier in [(plugin,'com.hachiwii.oink.microphone.driver'),(finder,localid+'.findersync'),(paste,localid+'.paste'),(ext,localid+'.fileprovider'),(mac/b['file_provider_manager'],localid+'.file-provider-manager'),(helper,localid+'.ui'),(mac/b['agent'],localid+'.agent'),(mac/b['crash_collector'],localid+'.crash-collector'),(app,localid)]:
        args=['codesign','--force','--sign','-','--timestamp=none','--identifier',identifier]
        if target == app: args += ['--entitlements',native/'host-entitlements.plist']
        run(*args,target)
    run('codesign','--verify','--deep','--strict',app)
    run('node',source/'build-support/check-package-licenses.mjs',app,'macos-arm64',cwd=source,env=env)
    from macos_launch_smoke import launch_smoke
    launch_smoke(mac/b['backend'],seconds=10,environment=env)
    record['backend_smoke']='passed'
    dmg=work/('Oink-'+version+'-local-arm64.dmg')
    volume=work/'dmg-root';volume.mkdir(exist_ok=True)
    run('ditto',app,volume/app.name)
    if not (volume/'Applications').is_symlink(): (volume/'Applications').symlink_to('/Applications')
    run('hdiutil','create','-ov','-format','UDZO','-volname','Oink 本机构建版','-srcfolder',volume,dmg)
    record['dmg']=str(dmg);record['sha256']=hashlib.sha256(dmg.read_bytes()).hexdigest()
    (work/'local-build.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
    (work/'SHA256SUMS').write_text(record['sha256']+'  '+dmg.name+'\n')
    print(json.dumps(record,ensure_ascii=False,indent=2))
    print('APP:',app)

if __name__ == '__main__':
    main()
