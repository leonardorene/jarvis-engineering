#!/usr/bin/env python3
"""Exclusive export of the reviewed SPT-65 manifest from local Git objects.

Only run after owner approval and review of all secret-scan findings.
No checkout, git init, network, provider, Docker or cleanup. The operator must
supply a trusted complete local repository, trusted binary and private parent.
A partial export is quarantined; no adoption or retry at the same destination.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess

from verify_spt65_export import MANIFEST, MAX_FILES, MAX_BYTES, TARGET, verify

SHA=re.compile(r"[a-f0-9]{40}")


def export(binary, repository, destination, manifest):
    git=Path(binary)
    repo=Path(repository)
    dest=Path(destination)
    parent=dest.parent
    if (not git.is_absolute() or not git.is_file() or not os.access(git,os.X_OK)
            or not repo.is_absolute() or repo.resolve()!=repo or not repo.is_dir()
            or not dest.is_absolute() or parent.resolve()!=parent or ".." in dest.parts
            or dest.resolve()!=dest or dest==repo or repo in dest.parents
            or dest.exists() or dest.is_symlink()):
        raise ValueError("invalid or existing destination")
    st=parent.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode&0o077:
        raise ValueError("private owned parent required")
    revision, tree=manifest["source_commit"],manifest["source_tree"]
    if not SHA.fullmatch(revision) or not SHA.fullmatch(tree):
        raise ValueError("invalid source identity")
    rows=manifest["files"]
    if not isinstance(rows,list) or not 0<len(rows)<=MAX_FILES:
        raise ValueError("invalid manifest count")
    seen=set()
    for row in rows:
        name=row["path"]
        path=PurePosixPath(name)
        if (path.is_absolute() or path.as_posix()!=name or not path.parts
                or any(s in (".","..") or s.startswith(".") for s in path.parts)
                or "\\" in name or "\x00" in name or name==TARGET or name in seen
                or row["mode"]!="100644" or not SHA.fullmatch(row["git_blob"])
                or type(row["size"]) is not int or not 0<=row["size"]<=MAX_BYTES):
            raise ValueError("invalid manifest entry")
        seen.add(name)
    if sum(r["size"] for r in rows)>MAX_BYTES:
        raise ValueError("manifest byte limit")
    env={"PATH":os.defpath,"LANG":"C","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
         "GIT_CONFIG_GLOBAL":os.devnull,"GIT_NO_REPLACE_OBJECTS":"1",
         "GIT_OPTIONAL_LOCKS":"0","GIT_TERMINAL_PROMPT":"0","GIT_NO_LAZY_FETCH":"1",
         "GIT_ALLOW_PROTOCOL":""}
    def read(*args):
        result=subprocess.run([str(git),"--no-replace-objects","-C",str(repo),*args],
                              env=env,stdin=subprocess.DEVNULL,capture_output=True,
                              timeout=20,check=True,shell=False)
        if len(result.stdout)>MAX_BYTES:
            raise ValueError("git output limit")
        return result.stdout
    if (read("cat-file","-t",revision).strip()!=b"commit"
            or read("rev-parse",revision+"^{tree}").strip()!=tree.encode()):
        raise ValueError("source commit/tree mismatch")
    inventory={}
    for item in read("ls-tree","-r","-z","--full-tree",revision).split(b"\0"):
        if not item: continue
        meta,name=item.split(b"\t",1)
        inventory[name.decode("utf-8")]=meta.decode("ascii").split(" ")
    for row in rows:
        if inventory.get(row["path"])!=["100644","blob",row["git_blob"]]:
            raise ValueError("manifest not bound to original tree")
    # Prevalidate every selected blob before creating any destination.
    blobs={}
    for row in rows:
        raw=read("cat-file","blob",row["git_blob"])
        if (len(raw)!=row["size"]
                or hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()!=row["git_blob"]):
            raise ValueError("source blob mismatch")
        blobs[row["path"]]=raw
    dest.mkdir(mode=0o700)
    for name,raw in blobs.items():
        p=dest/name
        p.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        if p.parent.resolve()!=p.parent:
            raise ValueError("directory changed during export")
        fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
    return {**verify(str(dest),manifest),"status":"EXPORTED_VERIFIED_BYTES",
            "git_initialized":False,"secret_absence_verified":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("git_binary")
    parser.add_argument("repository")
    parser.add_argument("destination")
    args=parser.parse_args()
    try:
        print(json.dumps(export(args.git_binary,args.repository,args.destination,
                                json.loads(MANIFEST.read_text()))))
        return 0
    except (ValueError,TypeError,KeyError,OSError,AttributeError,subprocess.SubprocessError):
        print(json.dumps({"status":"BLOCKED","reason":"export_failed_preserve_any_partial_destination",
                          "authorizes_execution":False}))
        return 1


if __name__=="__main__":
    raise SystemExit(main())
