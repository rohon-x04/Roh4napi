import os
import re
import shutil

ROOT = os.getcwd()

def replace_name(value):
    value = re.sub(r'roh4napi', 'roh4napi', value, flags=re.I)
    value = re.sub(r'roh4n', 'roh4n', value, flags=re.I)
    value = re.sub(r'roh4nbots', 'roh4nbots', value, flags=re.I)
    return value

# Delete roh4n-related README.md files
for root, dirs, files in os.walk(ROOT, topdown=True):
    dirs[:] = [d for d in dirs if d != '.git']

    for filename in files:
        if filename.lower() == 'readme.md':
            path = os.path.join(root, filename)

            try:
                content = open(path, encoding='utf-8').read()
                if re.search(r'roh4n', path + content, re.I):
                    os.remove(path)
                    print('Deleted:', path)
            except (UnicodeError, OSError):
                pass

# Replace branding in text files
for root, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d != '.git']

    for filename in files:
        path = os.path.join(root, filename)

        if filename.upper() in ('LICENSE', 'COPYING'):
            continue

        try:
            with open(path, 'rb') as f:
                data = f.read()

            if b'\0' in data:
                continue

            text = data.decode('utf-8')
            updated = replace_name(text)

            if updated != text:
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(updated)
                print('Updated:', path)

        except (UnicodeError, OSError):
            pass

# Rename files and directories, deepest paths first
paths = []

for root, dirs, files in os.walk(ROOT):
    dirs[:] = [d for d in dirs if d != '.git']
    paths.extend(
        os.path.join(root, name)
        for name in dirs + files
    )

for old in sorted(paths, key=lambda p: p.count(os.sep), reverse=True):
    if not os.path.exists(old):
        continue

    parent, name = os.path.split(old)
    new_name = replace_name(name)
    new = os.path.join(parent, new_name)

    if new != old and not os.path.exists(new):
        os.rename(old, new)
        print('Renamed:', old, '->', new)

print('\nRoh4nAPI rebranding complete!')
