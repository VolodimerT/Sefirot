from pathlib import Path
from hashlib import sha256
root=Path(__file__).resolve().parent.parent
p=root/'android/app/src/main/python'
count=0
for folder in ('src/sefirot','src/sefirot_core','research/genesis','research/prediction_edge_v3'):
    for source in (root/folder).rglob('*.py'):
        rel=source.relative_to(root)
        target=p/(Path(*rel.parts[1:]) if rel.parts[0]=='src' else rel)
        assert sha256(source.read_bytes()).digest()==sha256(target.read_bytes()).digest(), str(rel)
        count+=1
print(f'PASS {count} original Python modules unchanged')
