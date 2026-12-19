"""Publish the preparation skill's offline trace implementation into independent packages."""
from pathlib import Path
import argparse

skills=Path(__file__).resolve().parents[1]/"skills"
source=skills/"restaurant-pos-cleaning"
targets=("menu-profit-diagnosis-sop","menu-sku-slimming","menu-quarterly-refresh","yishuai-jiujiang-design")
paths=("scripts/trace_graph.py","assets/trace.css","assets/trace.js")
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--check",action="store_true")
    for name in targets:
        for rel in paths:
            expected=(source/rel).read_bytes()
            copy=skills/name/rel
            if parser.parse_args().check:
                if not copy.exists() or expected!=copy.read_bytes():
                    raise SystemExit(f"Stale copy: {name}/{rel}")
            else:
                copy.write_bytes(expected)
