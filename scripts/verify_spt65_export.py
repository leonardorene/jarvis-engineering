#!/usr/bin/env python3
"""Read-only verification of an approved, pre-Git sanitized source export.

Checks exact path inventory and Git blob SHA-1/size, not secret absence,
runtime containment or completeness of dependency resolution. No extraction.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat

MAX_FILES=2000
MAX_BYTES=64*1024*1024
TARGET="test/modules/live-class/class-review-routes.test.js"
MANIFEST=Path(__file__).resolve().parents[1]/"docs/v2-development/pilots/spt65/export-manifest.json"


def verify(root, manifest):
    p=Path(root)
    info=p.lstat()
    if (not p.is_absolute() or p.resolve()!=p or not stat.S_ISDIR(info.st_mode)
            or info.st_uid!=os.geteuid() or info.st_mode&0o077):
        raise ValueError("private canonical root required")
    rows=manifest["files"]
    if not isinstance(rows,list) or not 0<len(rows)<=MAX_FILES:
        raise ValueError("manifest size invalid")
    expected={}
    for row in rows:
        name=row["path"]
        path=PurePosixPath(name)
        if (path.is_absolute() or path.as_posix()!=name or not path.parts
                or any(s in (".","..") or s.startswith(".") for s in path.parts)
                or "\\" in name or name==TARGET or name in expected
                or row["mode"]!="100644" or not re.fullmatch(r"[a-f0-9]{40}",row["git_blob"])
                or type(row["size"]) is not int or not 0<=row["size"]<=MAX_BYTES):
            raise ValueError("manifest entry invalid")
        expected[name]=row
    if sum(r["size"] for r in rows)>MAX_BYTES:
        raise ValueError("manifest bytes exceed limit")
    actual=set()
    permitted_dirs={str(parent) for name in expected for parent in PurePosixPath(name).parents}
    def scan(directory):
        for child in directory.iterdir():
            rel=child.relative_to(p).as_posix()
            st=child.lstat()
            if stat.S_ISDIR(st.st_mode):
                if rel not in permitted_dirs:
                    raise ValueError("unexpected directory")
                scan(child)
                continue
            if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_mode&0o111
                    or rel not in expected or rel in actual):
                raise ValueError("unexpected path or mode")
            row=expected[rel]
            fd=os.open(child,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:
                before=os.fstat(f.fileno())
                if (not stat.S_ISREG(before.st_mode) or before.st_nlink!=1
                        or before.st_mode&0o111 or before.st_size!=row["size"]
                        or (before.st_dev,before.st_ino)!=(st.st_dev,st.st_ino)):
                    raise ValueError("blob identity changed")
                data=f.read(row["size"]+1)
                after=os.fstat(f.fileno())
            if ((before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=
                    (after.st_size,after.st_mtime_ns,after.st_ctime_ns)
                    or len(data)!=row["size"]
                    or hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()!=row["git_blob"]):
                raise ValueError("blob mismatch")
            actual.add(rel)
    scan(p)
    if actual!=set(expected):
        raise ValueError("missing paths")
    return {"status":"PASS_EXPORT_BYTES","file_count":len(actual),
            "source_commit":manifest["source_commit"],"source_tree":manifest["source_tree"],
            "secret_absence_verified":False,"containment_verified":False,
            "authorizes_execution":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    args=parser.parse_args()
    try:
        result=verify(args.root,json.loads(MANIFEST.read_text()))
        print(json.dumps(result))
        return 0
    except (ValueError,TypeError,KeyError,OSError,AttributeError):
        print(json.dumps({"status":"BLOCKED","reason":"export_inventory_or_blob_mismatch",
                          "authorizes_execution":False}))
        return 1


if __name__=="__main__":
    raise SystemExit(main())
