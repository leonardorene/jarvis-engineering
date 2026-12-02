#!/usr/bin/env python3
"""Compatibility entry point for the packaged trusted-code discovery gate."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'orchestration'))
from discovery_gate import main, parse_payload
if __name__ == '__main__':
    sys.exit(main())
