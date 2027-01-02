"""Lossless reviewed-note extraction. Supply a local plan with source and per-entry digests."""
from pathlib import Path
import hashlib
import json
import os
import re
import uuid


def digest(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


def put(path, data):
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    with temp.open('x',encoding='utf8',newline='\n') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp,path)


def split(home, plan, apply=False):
    src=home/'memories/MEMORY.md'
    old=src.read_text(encoding='utf8')
    if digest(old)!=plan['sha256']:
        raise ValueError('Memory changed since review')
    entries=old.split('\n§\n')
    keep=[]
    notes={}
    for text in entries:
        name=plan['notes'].get(digest(text))
        if name is None:
            keep.append(text)
        else:
            if not re.fullmatch('[a-z0-9-]+',name) or name in notes:
                raise ValueError('Invalid note name')
            notes[name]=text
    if len(notes)!=len(plan['notes']):
        raise ValueError('Not all selected notes matched')
    output='\n§\n'.join(keep+[plan['index']])
    if len(output)>plan['max_chars']:
        raise ValueError('Review additional entries before changing memory')
    dest=home/'state/collection-ops/references'
    if apply:
        for name,text in notes.items():
            file=dest/(name+'.private.md')
            if file.exists() and file.read_text(encoding='utf8')!=text:
                raise ValueError('Conflicting reference')
            put(file,text)
            if file.read_text(encoding='utf8')!=text:
                raise ValueError('Reference copy mismatch')
        if src.read_text(encoding='utf8')!=old:
            raise ValueError('Concurrent memory modification')
        put(src,output)
    return {'before':len(old),'after':len(output),'entries':len(entries),'externalized':len(notes),
            'new_sha256':digest(output)}
