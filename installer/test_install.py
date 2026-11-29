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
if __name__=='__main__': unittest.main()
