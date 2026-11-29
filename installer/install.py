#!/usr/bin/env python3
"""Install Jarvis memory adapters without replacing provider configuration."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import shlex
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.2.1'
EVENTS = ('SessionStart', 'Stop', 'SessionEnd')

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def hook_command(provider, event, script):
    prefix = 'JARVIS_AUTO_PERSIST_ENABLED=1 ' if event == 'SessionStart' else ''
    suffix = f'{provider}-hook' if event == 'SessionStart' else f'auto-hook --provider {provider} --phase ' + ('stop' if event == 'Stop' else 'session-end')
    return f'{prefix}python3 {shlex.quote(str(script))} {suffix}'

def desired(provider, script):
    return {event: {'hooks': [{'type': 'command', 'command': hook_command(provider,event,script), **({} if event == 'SessionStart' else {'timeout': 2})}]} for event in EVENTS}

def owned(entry):
    commands = entry.get('hooks', [])
    if not isinstance(commands,list): raise ValueError('invalid hook commands')
    return any(isinstance(h,dict) and isinstance(h.get('command'),str) and 'jarvis_memory.py' in h['command'] for h in commands)

def update_config(path, provider, script):
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data,dict) or not isinstance(data.get('hooks',{}),dict): raise ValueError(f'invalid hooks configuration: {path}')
    hooks = data.setdefault('hooks',{})
    for event, entry in desired(provider,script).items():
        current = hooks.get(event,[])
        if not isinstance(current,list): raise ValueError(f'invalid {event}: {path}')
        if sum(isinstance(e,dict) and owned(e) for e in current)>1:
            raise ValueError(f'ambiguous Jarvis {event} hooks: {path}')
        replacement = entry
        updated = []
        found = False
        for existing in current:
            if not isinstance(existing,dict) or not owned(existing) or found:
                updated.append(existing)
                continue
            # Keep the provider's event metadata and any unrelated commands.
            replacement = dict(existing)
            commands = []
            if sum(isinstance(h,dict) and isinstance(h.get('command'),str) and 'jarvis_memory.py' in h['command'] for h in existing['hooks'])>1:
                raise ValueError(f'ambiguous Jarvis {event} commands: {path}')
            for command in existing['hooks']:
                if isinstance(command,dict) and isinstance(command.get('command'),str) and 'jarvis_memory.py' in command['command']:
                    changed = dict(command)
                    changed['command'] = entry['hooks'][0]['command']
                    if event != 'SessionStart': changed.setdefault('timeout',2)
                    commands.append(changed)
                else:
                    commands.append(command)
            replacement['hooks'] = commands
            updated.append(replacement)
            found = True
        if not found: updated.append(entry)
        hooks[event] = updated
    return data

def atomic_bytes(path, content, mode=0o600):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(content); f.flush(); os.fsync(f.fileno())
        os.chmod(name,mode); os.replace(name,path)
    finally:
        if os.path.exists(name): os.unlink(name)

def files(home):
    return [home/'.agents/jarvis-memory/jarvis_memory.py',home/'.codex/hooks.json',home/'.claude/settings.json']

def build_updates(source,targets,bases=None):
    updates=[source.read_bytes()]
    for path,provider in zip((bases or targets)[1:],('codex','claude')):
        updates.append((json.dumps(update_config(path,provider,targets[0]),indent=2,ensure_ascii=False)+'\n').encode())
    return updates

def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['preflight','dry-run','install','verify','rollback'])
    p.add_argument('--home',type=Path,required=True,help='Explicit target home; never inferred')
    p.add_argument('--backup',type=Path,help='Backup directory for rollback')
    a=p.parse_args(); home=a.home.resolve(); targets=files(home)
    if a.action=='rollback':
        if not a.backup: p.error('--backup required')
        manifest=json.loads((a.backup/'manifest.json').read_text())
        if manifest['home'] != str(home): raise ValueError('backup target mismatch')
        # Check all targets before changing any; preserve edits made after install.
        legacy=None
        for i,path in enumerate(targets):
            record=manifest['files'][i]
            previous=record['sha256'] if record['existed'] else None
            current=digest(path) if path.exists() else None
            installed=record.get('installed_sha256')
            if installed is None:
                # Pre-v0.2.1 backups did not record the installed hash. Rebuild it from the backed-up files only
                # (never current ones); if this installer would not have produced the current file, refuse.
                if legacy is None:
                    bases=[a.backup/str(j) if manifest['files'][j]['existed'] else a.backup/'absent' for j in range(len(targets))]
                    legacy=[hashlib.sha256(c).hexdigest() for c in build_updates(ROOT/'memory-core/jarvis_memory.py',targets,bases)]
                installed=legacy[i]
            if current not in (previous,installed):
                raise ValueError(f'rollback conflict: {path}')
            if record['existed'] and digest(a.backup/str(i))!=record['sha256']:
                raise ValueError('backup integrity failure')
        for i,path in enumerate(targets):
            record=manifest['files'][i]
            if record['existed']:
                source=a.backup/str(i)
                if not path.exists() or digest(path)!=record['sha256']:
                    atomic_bytes(path,source.read_bytes(),record['mode'])
            elif path.exists(): path.unlink()
        print('rollback verified'); return
    source=ROOT/'memory-core/jarvis_memory.py'
    if digest(source)!=hashlib.sha256(source.read_bytes()).hexdigest(): raise ValueError('source integrity failure')
    script=targets[0]
    updates=build_updates(source,targets)
    if a.action in ('preflight','dry-run'):
        print(json.dumps({'version':VERSION,'action':a.action,'targets':[str(x) for x in targets],'existing':[x.exists() for x in targets],'source_sha256':digest(source)})); return
    if a.action=='verify':
        if not all(x.exists() for x in targets) or digest(script)!=digest(source): raise ValueError('core integrity failure')
        for path,provider in zip(targets[1:],('codex','claude')):
            data=json.loads(path.read_text())
            for event in EVENTS:
                if not any(isinstance(e,dict) and any(h.get('command')==hook_command(provider,event,script) for h in e.get('hooks',[])) for e in data['hooks'][event]): raise ValueError(f'missing {provider} {event}')
        print('verification passed'); return
    if a.backup: p.error('--backup is generated by install')
    backup=home/'.agents/jarvis-memory/backups'/f'{VERSION}-{next(tempfile._get_candidate_names())}'
    backup.mkdir(parents=True,exist_ok=False)
    manifest={'version':VERSION,'home':str(home),'files':[]}
    for i,path in enumerate(targets):
        exists=path.exists(); record={'existed':exists,'sha256':digest(path) if exists else None,'mode':path.stat().st_mode & 0o777 if exists else 0o600}
        if exists: shutil.copy2(path,backup/str(i))
        manifest['files'].append(record)
    atomic_bytes(backup/'manifest.json',json.dumps(manifest).encode())
    try:
        for path,content,record in zip(targets,updates,manifest['files']):
            if not path.exists() or path.read_bytes()!=content:
                atomic_bytes(path,content,record['mode'])
            record['installed_sha256']=digest(path)
        if digest(script)!=digest(source): raise ValueError('installed core integrity failure')
        for path,provider in zip(targets[1:],('codex','claude')): json.loads(path.read_text())
        atomic_bytes(backup/'manifest.json',json.dumps(manifest).encode())
    except Exception:
        for i,path in enumerate(targets):
            if manifest['files'][i]['existed']: atomic_bytes(path,(backup/str(i)).read_bytes(),manifest['files'][i]['mode'])
            elif path.exists(): path.unlink()
        raise
    print(json.dumps({'version':VERSION,'backup':str(backup),'sha256':digest(script),'post_install':'passed'}))
if __name__=='__main__': main()
