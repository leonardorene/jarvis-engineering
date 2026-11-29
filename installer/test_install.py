import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT=Path(__file__).with_name('install.py')
class InstallerTests(unittest.TestCase):
    def run_cli(self,home,action,*extra):
        return subprocess.run([sys.executable,str(SCRIPT),action,'--home',str(home),*extra],check=True,capture_output=True,text=True).stdout.strip()
    def test_clean_reinstall_upgrade_rollback(self):
        with tempfile.TemporaryDirectory() as temp:
            home=Path(temp)/'home'; home.mkdir()
            original={'theme':'dark','hooks':{'Stop':[{'hooks':[{'type':'command','command':'echo existing'}]}]}}
            settings=home/'.claude/settings.json'; settings.parent.mkdir(); settings.write_text(json.dumps(original))
            self.run_cli(home,'preflight'); self.run_cli(home,'dry-run')
            first=json.loads(self.run_cli(home,'install')); self.run_cli(home,'verify')
            data=json.loads(settings.read_text()); self.assertEqual(data['theme'],'dark'); self.assertEqual(data['hooks']['Stop'][0],original['hooks']['Stop'][0])
            second=json.loads(self.run_cli(home,'install')); self.run_cli(home,'verify')
            self.assertEqual(len(json.loads(settings.read_text())['hooks']['Stop']),2)
            core=home/'.agents/jarvis-memory/jarvis_memory.py'; core.write_text('old version')
            third=json.loads(self.run_cli(home,'install')); self.run_cli(home,'verify')
            self.run_cli(home,'rollback','--backup',third['backup']); self.assertEqual(core.read_text(),'old version')
            self.run_cli(home,'rollback','--backup',second['backup']); self.run_cli(home,'verify')
            self.run_cli(home,'rollback','--backup',first['backup']); self.assertEqual(json.loads(settings.read_text()),original)
            self.assertFalse(core.exists()); self.assertFalse((home/'.codex/hooks.json').exists())

    def test_upgrade_preserves_hook_metadata_and_identical_files(self):
        with tempfile.TemporaryDirectory() as temp:
            home=Path(temp)/'home'; home.mkdir()
            config=home/'.codex/hooks.json'; config.parent.mkdir()
            original={'hooks':{'Stop':[{'matcher':'specific','statusMessage':'Working',
                'additionalContextLimit':2048,'custom':{'keep':True},'hooks':[
                    {'type':'command','command':'python3 old/jarvis_memory.py auto-hook --provider codex --phase stop','timeout':7,'customHook':'keep'},
                    {'type':'command','command':'echo unrelated'}]}]}}
            config.write_text(json.dumps(original))
            self.run_cli(home,'dry-run')
            self.assertEqual(json.loads(config.read_text()),original)
            self.run_cli(home,'install')
            updated=json.loads(config.read_text())['hooks']['Stop'][0]
            for key in ('matcher','statusMessage','additionalContextLimit','custom'):
                self.assertEqual(updated[key],original['hooks']['Stop'][0][key])
            self.assertEqual(updated['hooks'][0]['timeout'],7)
            self.assertEqual(updated['hooks'][0]['customHook'],'keep')
            self.assertEqual(updated['hooks'][1],original['hooks']['Stop'][0]['hooks'][1])
            before={str(path):path.stat().st_ino for path in (config,home/'.claude/settings.json',home/'.agents/jarvis-memory/jarvis_memory.py')}
            self.run_cli(home,'install')
            self.assertEqual(before,{name:Path(name).stat().st_ino for name in before})
if __name__=='__main__': unittest.main()
