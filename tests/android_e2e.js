// Drives the Android app on an emulated phone against the simulated laptop: node android_e2e.js OLD.apk NEW.apk SHOTS
// GitHub runs it (android job in .github/workflows/release.yml), after tests/android_setup.sh has made the laptop.
// OLD and NEW are debug builds of 1.0.0 and 1.1.0 for the emulator that look for updates at 10.0.2.2:8097, this computer.
const { _android } = require('playwright-core'), { execFileSync } = require('child_process'), fs = require('fs'), http = require('http'), crypto = require('crypto');
const [old, fresh, shots] = process.argv.slice(2), PKG = 'app.serverpanel', LOGIN = { host: '10.0.2.2', port: '2222', user: 'player', password: 'testpass' };
fs.mkdirSync(shots, { recursive: true });
const sleep = ms => new Promise(r => setTimeout(r, ms)), adb = (...a) => execFileSync('adb', a, { encoding: 'utf8', timeout: 90000, maxBuffer: 1 << 26 }), sh = c => adb('shell', c);
const laptop = c => execFileSync('sudo', ['su', 'player', '-c', c], { encoding: 'utf8' });
let bad = 0, page, device, published = false;
const ok = (c, t, x = '') => { bad += !c; console.log(c ? 'PASS' : 'FAIL', t, c ? '' : x); };
const until = async (t, f, s = 30) => { let x; for (const end = Date.now() + s * 1000; Date.now() < end; await sleep(400)) { try { if (x = await f()) { ok(true, t); return x; } } catch (e) { x = e; } } ok(false, t, x); };
const shot = async n => { await sleep(700); fs.writeFileSync(`${shots}/${n}.png`, execFileSync('adb', ['exec-out', 'screencap', '-p'], { maxBuffer: 1 << 26 })); };

// stand-ins: GitHub on 8097, Google's push service on 8096
const NEW = fs.readFileSync(fresh), pushed = [], serve = (port, f) => http.createServer((q, r) => { const b = []; q.on('data', d => b.push(d)).on('end', () => { const a = f(q, Buffer.concat(b)); r.writeHead(a ? 200 : 404); r.end(a); }); }).listen(port, '127.0.0.1');
const G = 'http://10.0.2.2:8097', file = '/o/r/releases/download/v1.1.0/ServerPanel.apk';
const hub = serve(8097, q => !published ? '' : q.url === file ? NEW : q.url === '/repos/o/r/releases/latest' && JSON.stringify({ tag_name: 'v1.1.0', body: '- One\n- Two', assets: [{ name: 'ServerPanel.exe', browser_download_url: G + file, size: 1, digest: 'sha256:' + '0'.repeat(64) }, { name: 'ServerPanel.apk', browser_download_url: G + file, size: NEW.length, digest: 'sha256:' + crypto.createHash('sha256').update(NEW).digest('hex') }] }));
const google = serve(8096, (q, b) => { if (q.url !== '/token') pushed.push(JSON.parse(b).message); return '{"access_token":"t","expires_in":3600}'; });

/** What is on the phone's screen outside the app, by its text. */
const find = (...text) => { sh('uiautomator dump /sdcard/ui.xml >/dev/null 2>&1; true'); const x = sh('cat /sdcard/ui.xml'); for (const t of text) { const m = x.match(new RegExp(`<node[^>]*text="${t}"[^>]*bounds="\\[(\\d+),(\\d+)\\]\\[(\\d+),(\\d+)\\]"`, 'i')); if (m) return m.slice(1).map(Number); } };
const tap = async (...text) => { const b = await until('on the screen: ' + text.join(' or '), () => find(...text)); if (!b) console.log('the screen shows', [...sh('uiautomator dump /sdcard/u.xml >/dev/null; cat /sdcard/u.xml').matchAll(/(?:text|content-desc)="([^"]+)"/g)].map(m => m[1])); if (b) sh(`input tap ${(b[0] + b[2]) >> 1} ${(b[1] + b[3]) >> 1}`); };
const attach = async () => { for (let i = 0; ; i++) { try {
  await device?.close().catch(() => { }); [device] = await _android.devices(); // anew every time: it holds on to pages that are gone
  page = await (await device.webView({ pkg: PKG }, { timeout: 15000 })).page(); await page.emulateMedia({ colorScheme: null }); /* the phone's theme, not the browser driver's */ await page.waitForFunction(() => window.S !== undefined || typeof S !== 'undefined', null, { timeout: 15000 }); page.setDefaultTimeout(20000); return; } catch (e) { if (i > 3) throw e; await sleep(1500); } } };
const launch = async () => { sh(`am start -W -n ${PKG}/.MainActivity`); await attach(); };
const servers = () => page.waitForFunction(() => S.status?.servers.length > 3, null, { timeout: 40000 }).then(() => true);
const hash = () => page.evaluate(() => location.hash), ev = (f, a) => page.evaluate(f, a);
const front = () => /(topResumedActivity|mResumedActivity|ResumedActivity).*app\.serverpanel/.test(sh('dumpsys activity activities'));
const shown = () => sh('dumpsys notification --noredact').split('NotificationRecord(').filter(x => x.includes('pkg=' + PKG)).join('\n');
/** Hands the phone what the laptop sent to Google, the way Google's app does it. */
const deliver = m => sh(`am broadcast -a com.google.android.c2dm.intent.RECEIVE -n ${PKG}/com.google.firebase.iid.FirebaseInstanceIdReceiver --es google.message_id "id${Date.now()}" --es from 123 --es google.delivered_priority high --es m "${m.data.m}"`);

/** One part of the test. A failure is reported and the next part goes on. */
const part = async (name, f) => { console.log('-- ' + name); try { await f(); } catch (e) { ok(false, name + ' ran to its end', e); await shot('failed-' + name.replace(/\W+/g, '-')).catch(() => { }); } };

(async () => {
  try { adb('root'); } catch (e) { /* the connection closes while it restarts as root */ } await sleep(4000); adb('wait-for-device'); if (!sh('id').includes('uid=0')) throw new Error('not root');
  sh('settings put global hidden_api_policy 1; cmd uimode night yes');
  await until('the phone has a network', () => /1 received/.test(sh('ping -c 1 -W 2 10.0.2.2')), 90);
  adb('install', '-r', old); await launch();

  await part('sign in', async () => {
  await page.waitForSelector('.gate form'); await sleep(1500);
  ok(await ev(() => document.documentElement.classList.contains('phone') && parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--top')) > 10), 'phone layout, room for the status bar'); ok(await ev(() => matchMedia('(prefers-color-scheme:dark)').matches), 'dark like the phone');
  ok(await ev(() => App.tailscale()) === 'none', 'notices that Tailscale is missing'); await shot('01-sign-in');
  for (const [k, v] of Object.entries(LOGIN)) await page.fill(`[name=${k}]`, v);
  await ev(() => document.querySelector('.gate label.c input').checked = true); await page.click('.gate button.go'); await page.click('text=Trust and connect').catch(async e => { throw new Error('no question about the key, the app says: ' + await ev(() => document.querySelector('.gate form')?.innerText), { cause: e }); });
  ok(await servers(), 'signed in, servers listed'); await shot('02-servers');
  });
  await part('back button, coming back', async () => {
  await ev(() => call('start', { name: 'arena26.3' })); await until('a server starts', () => ev(() => server('arena26.3').state === 'running'), 60);
  await ev(() => cmd('arena26.3', 'fakejoin Fr1')); await until('a player is seen', () => ev(() => server('arena26.3').online === 1)); await shot('03-running');
  await ev(() => go('s/arena26.3')); await shot('04-server'); await ev(() => go('s/arena26.3/players')); await shot('05-players');
  sh('input keyevent 4'); await until('back leads to the server', async () => await hash() === '#/s/arena26.3'); sh('input keyevent 4'); await until('then to the list', async () => await hash() === '#/servers');
  sh('input keyevent 4'); await until('then out of the app', () => !front()); await launch(); ok(await servers(), 'coming back keeps the connection');
  await ev(() => go('terminal')); await sleep(1500); await page.click('#term'); for (const c of 'echo%on-the-phone') { sh('input text ' + (c === '%' ? '%s' : c)); await sleep(150); /* like a person: xterm.js doubles letters that come all at once */ } sh('input keyevent 66'); 
  const lines = () => ev(() => { const b = T.term.buffer.active; return [...Array(b.length)].map((_, i) => b.getLine(i).translateToString(true)).filter(Boolean); });
  if (!await until('typing in the terminal', async () => (await lines()).filter(x => x === 'on-the-phone').length === 1, 15)) console.log('the terminal shows', await lines(), await ev(() => document.activeElement?.className), sh('dumpsys input_method | grep -m3 mInputShown; true'));
  await shot('06-terminal-keyboard'); sh('input keyevent 111');
  });
  await part('signs in by itself after the app was closed', async () => {
  sh('am force-stop ' + PKG); await launch(); ok(await servers(), 'signs in by itself with the saved password');
  const kept = sh(`run-as ${PKG} find . -name login.json -exec cat {} +`); ok(kept.includes(LOGIN.user) && !kept.includes(LOGIN.password), 'the saved password is encrypted', kept);
  });
  await part('notifications, set up with made-up files', async () => {
  sh(`pm grant ${PKG} android.permission.POST_NOTIFICATIONS`);
  const key = crypto.generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey.export({ type: 'pkcs8', format: 'pem' });
  await ev(async key => {
    const f = (n, x) => upload(new File([JSON.stringify(x)], n)), paths = [await f('a.json', { type: 'service_account', project_id: 'demo', client_email: 'x@demo.example', private_key: key }), await f('google-services.json', { project_info: { project_id: 'demo', project_number: '123' }, client: [{ client_info: { mobilesdk_app_id: '1:123:android:abc', android_client_info: { package_name: 'app.serverpanel' } }, api_key: [{ current_key: 'AIzaSyA-1234567890123456789012345678901' }] }] })];
    await call('push_setup', { paths }); const c = await call('push_get'); App.push(JSON.stringify(c.app), c.key, false); await call('push_device', { token: 'emulated', name: 'Phone' });
  }, key);
  await ev(() => go('notifications'));
  const why = await until('says why Google refuses the made-up files', async () => { const t = await ev(() => document.querySelector('.note.row p')?.innerText); return t && !t.includes('FCM Registration failed') && t; }, 90); console.log('it says:', why); await shot('07-notifications'); await ev(() => call('push_test'));
  await until('the laptop sends a test', () => pushed.length === 1); await sleep(1000);
  sh('input keyevent 3'); await sleep(1500); await until('the app is not running', () => { sh('am kill ' + PKG); return !sh(`pidof ${PKG}; true`).trim(); });
  deliver(pushed[0]); await until('a notification arrives with the app closed', () => shown().includes('Notifications work'));
  laptop('echo 0 > ~/power/AC/online; echo Discharging > ~/power/BAT0/status; echo 15 > ~/power/BAT0/capacity');
  const low = await until('the laptop reports its battery', () => pushed.find((m, i) => i && m), 40); if (low) deliver(low);
  await until('shown on the phone', () => shown().includes('Laptop battery is at 15%')); await sleep(8000); sh('cmd statusbar expand-notifications'); await sleep(2500); await shot('08-notification');
  for (let i = 0; i < 2 && !find('Stop server'); i++) { // Android 17 folds several notifications of one app
    const x = sh('cat /sdcard/ui.xml').match(/<node[^>]*content-desc="Expand"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"/); if (!x) break;
    const b = x.slice(1).map(Number); sh(`input tap ${(b[0] + b[2]) >> 1} ${(b[1] + b[3]) >> 1}`); await sleep(1500);
  }
  await shot('08-unfolded'); await tap('Stop server'); await sleep(2500); await attach(); await until('its button opens the Stop menu', () => ev(() => document.querySelector('dialog[open] h2')?.textContent === 'Stop arena26.3?'), 40); await shot('09-stop');
  await ev(() => Phone.back()); deliver({ data: { m: low.data.m.slice(0, 40) + 'AAAA' + low.data.m.slice(44) } }); await sleep(1500); ok(!/tag=charger/.test(shown()), 'a changed message is ignored');
  const n = pushed.length; laptop('echo 1 > ~/power/AC/online; echo Charging > ~/power/BAT0/status');
  const back = await until('the laptop reports the charger', () => pushed.slice(n)[0], 60); if (back) deliver(back);
  await until('it replaces the battery warning', () => shown().includes('The charger is plugged in') && !shown().includes('Laptop battery is at'));
  });
  await part('light theme, turned sideways', async () => {
  sh('cmd statusbar collapse'); await launch(); sh('cmd uimode night no'); await sleep(2500); await attach(); ok(await servers() && await ev(() => !matchMedia('(prefers-color-scheme:dark)').matches), 'the theme changes while the app is open'); await ev(() => go('servers')); await shot('10-light');
  sh('settings put system accelerometer_rotation 0; settings put system user_rotation 1'); await sleep(2000); await shot('11-sideways'); ok(await ev(() => document.documentElement.scrollWidth <= innerWidth), 'fits sideways'); sh('settings put system user_rotation 0'); sh('cmd uimode night yes'); await sleep(2500); await attach(); await servers();
  });
  await part('update', async () => {
  sh('settings put system user_rotation 0'); await launch(); await servers(); const version = () => sh('dumpsys package ' + PKG).match(/versionName=(\S+)/)[1]; ok(version() === '1.0.0', 'version 1.0.0 is installed');
  sh(`appops set ${PKG} REQUEST_INSTALL_PACKAGES allow`); published = true; await ev(() => { U.looked = 1; }); sh('input keyevent 3'); await sleep(1500); await launch(); await until('coming back to the app offers the update', () => ev(() => U.release?.version === '1.1.0'), 40);
  await ev(() => { if (!document.querySelector('dialog[open]')) offerUpdate(); }); await shot('12-update'); await page.click('dialog[open] button.go'); await sleep(3000); await shot('13-confirm'); await tap('Update', 'Install');
  await until('Android installed it', () => version() === '1.1.0', 60); await sleep(1500); await launch(); ok(await servers(), 'signed in again after the update, without typing'); await ev(() => go('laptop')); await sleep(1000); await shot('14-laptop');
  ok(await ev(() => U.version === '1.1.0'), 'the new version runs');
  });
})().catch(async e => { ok(false, 'the test ran to its end', e); await shot('99-failed').catch(() => { }); }).finally(() => { fs.writeFileSync(shots + '/log.txt', adb('logcat', '-d', '-t', '3000')); if (bad) console.log(adb('logcat', '-d', '-t', '300', 'ServerPanel:V', 'AndroidRuntime:E', 'chromium:I', 'GoLog:V', '*:S')); hub.close(); google.close(); console.log(bad ? bad + ' FAILED' : 'All Android checks passed'); process.exit(bad ? 1 : 0); });
