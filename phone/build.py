"""python phone/build.py [core|app|all]   -> phone/out/CF-Voice-Phone.apk

core: the connection code, tested against the real cf_phone.py on this PC. app: the APK.
Uses Android Studio's own Java, Kotlin and SDK; no Gradle, no libraries, nothing is downloaded.
The signing key is outside this repo (CFV_PHONE_KEY, or ../phone-tools/key) and must be kept: Android only
installs an update over the old app when both carry the same key."""
import hashlib, os, re, secrets, shutil, subprocess, sys, time, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent; ROOT = HERE.parent; OUT = HERE / 'out'
KEY = Path(os.environ.get('CFV_PHONE_KEY') or ROOT.parent / 'phone-tools/key')
STUDIO = Path(os.environ.get('ANDROID_STUDIO') or 'C:/Program Files/Android/Android Studio')
JAVA = STUDIO / 'jbr'; KLIB = STUDIO / 'plugins/Kotlin/kotlinc/lib'
SDK = Path(os.environ.get('ANDROID_HOME') or Path(os.environ['LOCALAPPDATA']) / 'Android/Sdk')
newest = lambda d: max((p for p in d.iterdir() if p.is_dir()), key=lambda p: [int(n) for n in re.findall(r'\d+', p.name)])
TOOLS = newest(SDK / 'build-tools'); ANDROID = newest(SDK / 'platforms') / 'android.jar'; STD = KLIB / 'kotlin-stdlib.jar'
MIN, TARGET = '26', '35'


def run(*a, **k):
    r = subprocess.run([str(x) for x in a], capture_output=True, text=True, encoding='utf-8', errors='replace', env={**os.environ, 'JAVA_HOME': str(JAVA)}, **k)
    if r.returncode:
        sys.exit(f'{Path(str(a[0])).name} failed:\n{r.stdout[-6000:]}\n{r.stderr[-6000:]}')
    return r.stdout + r.stderr


def kotlin(out, cp, *src):
    """Skips the compile when nothing it depends on changed."""
    files = sorted(f for s in src for f in Path(s).rglob('*.kt'))
    mark = hashlib.sha256(b''.join(f.read_bytes() for f in files) + b''.join(Path(c).read_bytes() for c in cp if Path(c).stat().st_size < 9e6)).hexdigest()
    stamp = Path(str(out) + '.sum')
    if out.exists() and stamp.exists() and stamp.read_text() == mark:
        return
    out.parent.mkdir(parents=True, exist_ok=True); stamp.unlink(missing_ok=True)
    said = run(JAVA / 'bin/java', '-Xmx1g', '-cp', KLIB / 'kotlin-compiler.jar', 'org.jetbrains.kotlin.cli.jvm.K2JVMCompiler', '-no-stdlib', '-no-reflect',
               '-jvm-target', '17', '-cp', os.pathsep.join(map(str, cp)), '-d', out, *files)
    warn = [l for l in said.splitlines() if 'warning:' in l and 'sun.misc' not in l and 'deprecat' not in l]
    if warn:
        print('\n'.join(warn[:20]))
    stamp.write_text(mark)


def version():
    return re.search(r'^VERSION = "([^"]+)"', (ROOT / 'cf_backbuttons_core.py').read_text('utf-8'), re.M).group(1)


def core():
    kotlin(OUT / 'core.jar', [STD], HERE / 'core'); kotlin(OUT / 'test.jar', [STD, OUT / 'core.jar'], HERE / 'test')
    r = subprocess.run([sys.executable, HERE / 'test/interop.py', str(JAVA / 'bin/java'), os.pathsep.join(map(str, [STD, OUT / 'core.jar', OUT / 'test.jar']))])
    if r.returncode:
        sys.exit('the connection test failed')


def sign(src, dst):
    ks, pw = KEY / 'cf-voice-phone.keystore', KEY / 'password.txt'
    if not ks.exists():
        KEY.mkdir(parents=True, exist_ok=True); pw.write_text(secrets.token_hex(16))
        run(JAVA / 'bin/keytool', '-genkeypair', '-keystore', ks, '-storetype', 'PKCS12', '-storepass:file', pw, '-alias', 'cfvoice',
            '-keyalg', 'RSA', '-keysize', '3072', '-validity', '20000', '-dname', 'CN=Controller Forever')
    run(TOOLS / 'apksigner.bat', 'sign', '--ks', ks, '--ks-pass', f'file:{pw}', '--ks-key-alias', 'cfvoice', '--out', dst, src)
    return run(TOOLS / 'apksigner.bat', 'verify', '--verbose', '--min-sdk-version', MIN, dst)


def app():
    w = OUT / 'work'; shutil.rmtree(w, ignore_errors=True); w.mkdir(parents=True)
    ver = version(); parts = ([int(n) for n in ver.split('.')] + [0, 0])[:3]
    run(TOOLS / 'aapt2', 'compile', '--dir', HERE / 'app/res', '-o', w / 'res.zip')
    run(TOOLS / 'aapt2', 'link', '-o', w / 'raw.apk', '-I', ANDROID, '--manifest', HERE / 'app/AndroidManifest.xml', '--min-sdk-version', MIN,
        '--target-sdk-version', TARGET, '--version-code', parts[0] * 10000 + parts[1] * 100 + parts[2], '--version-name', ver, '--java', w / 'r', w / 'res.zip')
    (w / 'rc').mkdir()
    run(JAVA / 'bin/javac', '--release', '17', '-d', w / 'rc', next((w / 'r').rglob('R.java')))
    r_jar = w / 'r.jar'
    with zipfile.ZipFile(r_jar, 'w') as z:
        for f in sorted((w / 'rc').rglob('*.class')):
            z.write(f, f.relative_to(w / 'rc').as_posix())
    kotlin(OUT / 'app.jar', [STD, OUT / 'core.jar', r_jar, ANDROID], HERE / 'app/java')
    (w / 'keep.txt').write_text('-keep class cfvoice.app.Main { *; }\n-dontobfuscate\n-dontwarn **\n')
    run(JAVA / 'bin/java', '-cp', TOOLS / 'lib/d8.jar', 'com.android.tools.r8.R8', '--release', '--min-api', MIN, '--lib', ANDROID, '--pg-conf', w / 'keep.txt',
        '--output', w, OUT / 'app.jar', OUT / 'core.jar', r_jar, STD)
    with zipfile.ZipFile(w / 'raw.apk', 'a', zipfile.ZIP_DEFLATED) as z:
        z.write(w / 'classes.dex', 'classes.dex')
    apk = OUT / 'CF-Voice-Phone.apk'
    run(TOOLS / 'zipalign', '-f', '4', w / 'raw.apk', w / 'even.apk'); said = sign(w / 'even.apk', apk)
    print(f'{apk}  {apk.stat().st_size / 1e6:.2f} MB, version {ver};', 'signature OK' if 'v2 scheme' in said and 'true' in said else said)


if __name__ == '__main__':
    t = time.time(); what = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if what in ('core', 'all'): core()
    if what in ('app', 'all'):
        if what == 'app': kotlin(OUT / 'core.jar', [STD], HERE / 'core')
        app()
    print(f'done in {time.time() - t:.0f} s')
