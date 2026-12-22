"""Memory and time limits for local Ollama experiments on macOS."""
import json
from pathlib import Path
import re
import signal
import subprocess
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
STATE = ROOT / 'run.json'

def api(path, payload=None, timeout=10):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request('http://127.0.0.1:11434' + path, data=data,
                                 headers={'Content-Type': 'application/json'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as response:
        return json.load(response)

def memory():
    pressure = int(subprocess.check_output(['sysctl', '-n', 'kern.memorystatus_vm_pressure_level'], text=True).strip())
    swap = subprocess.check_output(['sysctl', 'vm.swapusage'], text=True)
    match = re.search(r'used = ([\d.]+)([MGT])', swap)
    mb = float(match[1]) * {'M': 1, 'G': 1024, 'T': 1024*1024}[match[2]]
    return {'pressure': pressure, 'swap_mb': mb}

def unload(model):
    try:
        subprocess.run(['ollama', 'stop', model], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except subprocess.TimeoutExpired:
        print('WARNING: model unload command timed out', flush=True)

def guarded(command, label, model, seconds, env=None):
    state = json.loads(STATE.read_text())
    baseline = state['baseline']
    swap_limit = state.get('max_swap_growth_mb', 256)
    warning_seconds = state.get('warning_seconds', 8)
    before = memory()
    if before['pressure'] != 1 or before['swap_mb'] - baseline['swap_mb'] >= swap_limit:
        raise SystemExit('Refusing to start: memory is already outside the experiment limits.')
    start = time.monotonic()
    samples = []
    reason = None
    warning_since = None
    log = ROOT / (label + '.log')
    with log.open('w') as output:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output,
                                 stderr=subprocess.STDOUT, env=env, start_new_session=True)
        try:
            while child.poll() is None:
                now = time.monotonic()
                sample = {'seconds': round(now-start, 2), **memory()}
                try:
                    sample['models'] = [{k: m.get(k) for k in ('name','size','size_vram','context_length')}
                                        for m in api('/api/ps', timeout=1).get('models', [])]
                except Exception:
                    pass
                samples.append(sample)
                with (ROOT / (label + '.telemetry.jsonl')).open('a') as telemetry:
                    telemetry.write(json.dumps(sample)+'\n')
                warning_since = (warning_since or now) if sample['pressure'] != 1 else None
                if sample['pressure'] >= 4:
                    reason = 'critical memory pressure'
                elif warning_since and now-warning_since >= warning_seconds:
                    reason = 'sustained elevated memory pressure'
                elif sample['swap_mb'] - baseline['swap_mb'] >= swap_limit:
                    reason = f'swap grew by at least {swap_limit} MB from experiment baseline'
                elif log.read_text().count('ERROR codex_core::tools::router') >= 3:
                    reason = 'repeated invalid tool arguments'
                elif now-start >= seconds:
                    reason = 'wall-clock timeout'
                if reason:
                    os.killpg(child.pid, signal.SIGTERM)
                    break
                time.sleep(2)
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
            unload(model)
    result = {'label': label, 'exit_code': child.returncode, 'stop_reason': reason, 'max_swap_growth_mb': swap_limit, 'warning_seconds': warning_seconds,
              'seconds': round(time.monotonic()-start, 2), 'samples': samples, 'after': memory()}
    (ROOT / (label + '.metrics.json')).write_text(json.dumps(result, indent=2))
    print(json.dumps({k:v for k,v in result.items() if k != 'samples'}), flush=True)
    print(log.read_text()[-12000:], flush=True)
    return result
