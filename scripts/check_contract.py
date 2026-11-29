from pathlib import Path
root=Path(__file__).resolve().parents[1]
policy=(root/'contracts/memory-policy.md').read_text()
readme=(root/'README.md').read_text()
core=(root/'memory-core/jarvis_memory.py').read_text()
assert all(term in policy for term in ('Jarvis/AGENTS.md','jarvis-memory:v1','Knowledge Log.md','Project Memory.md','scope'))
assert all(term in readme for term in ('Obsidian','SessionEnd','Claude','rollback','four operational skills'))
assert 'SEARCH_CONTEXT' in core and 'AUTO_PERSIST_CONTEXT' in core
print('instruction consistency passed')
