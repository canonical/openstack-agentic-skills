"""Bind repository evaluation tools to the installed skill's owning runtime."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
ENGINE_ROOT = ROOT.parents[1] / 'reviewskill/engine'
sys.path.insert(0, str(ENGINE_ROOT / 'tools'))
import review_runner as runner


def packet_for(case_id):
    return runner.packet_for(case_id, ROOT / 'cases/pilot')
