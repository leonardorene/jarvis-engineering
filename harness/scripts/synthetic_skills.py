"""Build temporary synthetic skills for an offline harness self-check."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
contracts = json.loads((Path(__file__).resolve().parents[1] / 'contracts.json').read_text())
for name, contract in contracts.items():
    folder = root / name
    (folder / 'agents').mkdir(parents=True)
    (folder / 'agents' / 'openai.yaml').write_text('interface: synthetic\n')
    refs = contract['required_references']
    for ref in refs:
        target = folder / ref
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('Synthetic fixture.\n')
    (folder / 'SKILL.md').write_text('---\nname: synthetic\n---\n' + '\n'.join(contract['required_phrases'] + refs) + '\n')
