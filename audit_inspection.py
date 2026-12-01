import os
import re
from pathlib import Path

def inspect_templates(base_dir):
    issues = []
    template_files = list(Path(base_dir).rglob("*.html"))
    print(f"Inspecting {len(template_files)} templates...")

    for path in template_files:
        content = path.read_text(encoding='utf-8', errors='ignore')
        # check for href="#"
        for i, line in enumerate(content.splitlines(), 1):
            if re.search(r'href\s*=\s*["\']#["\']', line):
                issues.append((str(path), i, "Found placeholder href='#'", line.strip()))
            if re.search(r'action\s*=\s*["\']#["\']', line):
                issues.append((str(path), i, "Found placeholder action='#'", line.strip()))
            if 'javascript:void' in line:
                issues.append((str(path), i, "Found javascript:void", line.strip()))
    return issues

if __name__ == '__main__':
    results = inspect_templates('.')
    print(f"Total issues found: {len(results)}")
    for r in results:
        print(r)
