#!/usr/bin/env python3
"""Prepare one exclusive private Compose env; no Docker, Git or network."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import stat

POSTGRES_IMAGE = re.compile(r"(?:docker\.io/library/)?postgres(?::16-alpine)?@sha256:[a-f0-9]{64}")
NODE_IMAGE = re.compile(r"(?:docker\.io/library/)?node:20(?:-[a-z0-9.-]+)?@sha256:[a-f0-9]{64}")
SAFE_PATH = re.compile(r"/[A-Za-z0-9_./-]+")
FORBIDDEN = (".env", ".agents", ".specify", "specs", "push-to-github.sh")


def render(source, postgres_image, node_image):
    p = Path(source)
    if (not isinstance(source,str) or not SAFE_PATH.fullmatch(source)
            or str(p)!=source or p.resolve()!=p or not p.is_dir()):
        raise ValueError("canonical source path required")
    # Operator must separately verify export provenance and nested secrets.
    if any((p/name).exists() or (p/name).is_symlink() for name in FORBIDDEN):
        raise ValueError("source contains excluded root artifacts")
    for value, pattern in ((postgres_image,POSTGRES_IMAGE),(node_image,NODE_IMAGE)):
        if not isinstance(value,str) or not pattern.fullmatch(value):
            raise ValueError("pinned image reference required")
    suffix=secrets.token_hex(8)
    project="spt65-pilot-"+suffix
    values={"PILOT_PROJECT":project,"PILOT_POSTGRES_IMAGE":postgres_image,
            "PILOT_NODE_IMAGE":node_image,"PILOT_SOURCE":str(p),
            "PILOT_DEPS_VOLUME":project+"-deps","PILOT_DB_NAME":"spt65_"+suffix,
            "PILOT_DB_USER":"spt65_"+suffix}
    for k in ("DB_PASSWORD","JWT_SECRET","JWT_ACCESS_SECRET","JWT_REFRESH_SECRET","PAYMENT_TOKEN","WEBHOOK_TOKEN"):
        values["PILOT_"+k]=secrets.token_hex(32)
    return values


def prepare(destination, source, postgres_image, node_image):
    dest=Path(destination)
    parent=dest.parent
    if not dest.is_absolute() or parent.resolve()!=parent or ".." in dest.parts:
        raise ValueError("canonical private output path required")
    st=parent.stat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.geteuid() or st.st_mode&0o077:
        raise ValueError("private owned parent required")
    if parent==Path(source) or Path(source) in parent.parents:
        raise ValueError("env must remain outside exported source")
    values=render(source,postgres_image,node_image)
    fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w",encoding="ascii") as f:
        f.write("".join(k+"="+v+"\n" for k,v in values.items()))
        f.flush()
        os.fsync(f.fileno())
    return {"status":"PREPARED","project":values["PILOT_PROJECT"],
            "deps_volume":values["PILOT_DEPS_VOLUME"],"authorizes_execution":False,
            "containers_created":0,"provider_turns":0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination")
    parser.add_argument("source")
    parser.add_argument("postgres_image")
    parser.add_argument("node_image")
    args=parser.parse_args()
    try:
        print(json.dumps(prepare(args.destination,args.source,args.postgres_image,args.node_image)))
        return 0
    except (OSError,ValueError,TypeError):
        print(json.dumps({"status":"BLOCKED","reason":"invalid_or_existing_preparation",
                          "authorizes_execution":False}))
        return 1


if __name__=="__main__":
    raise SystemExit(main())
