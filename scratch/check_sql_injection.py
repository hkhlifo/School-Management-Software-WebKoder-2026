import os
import re

def check_sql_injection():
    pattern = re.compile(r'text\(\s*f["\']')
    found = []
    for root, dirs, files in os.walk('.'):
        if 'node_modules' in root or '.git' in root or '.next' in root:
            continue
        for f in files:
            if f.endswith('.py'):
                path = os.path.join(root, f)
                with open(path, 'r', encoding='utf-8', errors='ignore') as fp:
                    for i, line in enumerate(fp, 1):
                        if pattern.search(line):
                            found.append((path, i, line.strip()))
    print(f"Total potential raw f-string SQL queries found: {len(found)}")
    for p, i, l in found:
        print(f"{p}:{i} -> {l}")

if __name__ == "__main__":
    check_sql_injection()
