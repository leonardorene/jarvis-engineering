"""Read-only comparison of two pinned Git trees in a trusted operator repository.

No checkout, network operation, merge, dispatch, or worktree admission.
A tree comparison proves final tracked scope, not absence of transient writes.
"""
import os
from pathlib import Path, PurePosixPath
import re
import subprocess

REV=re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
MODES={"100644","100755","120000","160000"}
MAX_TREE=16*1024*1024


def _path(value):
    if not isinstance(value,str) or not value or "\\" in value or "\x00" in value:
        raise ValueError("invalid path")
    p=PurePosixPath(value)
    if p.is_absolute() or ".." in p.parts or p.as_posix()!=value or value==".":
        raise ValueError("noncanonical path")
    return value


def parse_tree(raw):
    if not isinstance(raw,bytes) or len(raw)>MAX_TREE or (raw and not raw.endswith(b"\0")):
        raise ValueError("invalid tree bytes")
    rows={}
    for item in raw.split(b"\0")[:-1]:
        meta,name=item.split(b"\t",1)
        mode,kind,oid=meta.decode("ascii").split(" ")
        name=_path(name.decode("utf-8"))
        if (name in rows or mode not in MODES or not REV.fullmatch(oid)
                or kind!=("commit" if mode=="160000" else "blob")):
            raise ValueError("invalid tree entry")
        rows[name]={"mode":mode,"oid":oid}
    return rows


def compare(base,candidate,expected_additions):
    """This initial pilot permits only new, non-executable regular files."""
    if (not isinstance(expected_additions,list) or not expected_additions
            or len(set(_path(p) for p in expected_additions))!=len(expected_additions)):
        raise ValueError("exact additions required")
    additions=set(candidate)-set(base)
    removals=set(base)-set(candidate)
    modifications={p for p in base.keys()&candidate.keys() if base[p]!=candidate[p]}
    expected=set(expected_additions)
    reasons=[]
    if additions!=expected: reasons.append("addition_scope_mismatch")
    if removals: reasons.append("tracked_removal")
    if modifications: reasons.append("tracked_modification")
    if any(candidate[p]["mode"]!="100644" for p in additions):
        reasons.append("unexpected_file_mode")
    return {"status":"PASS_TRACKED_SCOPE" if not reasons else "BLOCKED",
            "reasons":reasons,"added":sorted(additions),"removed":sorted(removals),
            "modified":sorted(modifications),"authorizes_execution":False,
            "acceptance_verified":False,"transient_effects_verified":False}


def inspect(binary,repository,base_revision,candidate_revision,expected_additions):
    try:
        binary=Path(binary)
        root=Path(repository)
        if (not binary.is_absolute() or not binary.is_file() or not os.access(binary,os.X_OK)
                or not root.is_absolute() or root.resolve()!=root or not root.is_dir()
                or not all(isinstance(v,str) and REV.fullmatch(v) for v in (base_revision,candidate_revision))):
            raise ValueError("trusted binary, repository and exact revisions required")
        env={"PATH":os.defpath,"LANG":"C","LC_ALL":"C","GIT_CONFIG_NOSYSTEM":"1",
             "GIT_CONFIG_GLOBAL":os.devnull,"GIT_NO_REPLACE_OBJECTS":"1",
             "GIT_OPTIONAL_LOCKS":"0","GIT_TERMINAL_PROMPT":"0","GIT_NO_LAZY_FETCH":"1"}
        def git(*args):
            result=subprocess.run([str(binary),"--no-replace-objects","-C",str(root),*args],
                                  env=env,stdin=subprocess.DEVNULL,capture_output=True,
                                  timeout=20,check=True,shell=False)
            if len(result.stdout)>MAX_TREE:
                raise ValueError("tree output limit")
            return result.stdout
        for rev in (base_revision,candidate_revision):
            if git("cat-file","-t",rev).strip()!=b"commit":
                raise ValueError("exact commit required")
        base=parse_tree(git("ls-tree","-r","-z","--full-tree",base_revision))
        candidate=parse_tree(git("ls-tree","-r","-z","--full-tree",candidate_revision))
        return {**compare(base,candidate,expected_additions),
                "base_revision":base_revision,"candidate_revision":candidate_revision}
    except (ValueError,TypeError,KeyError,OSError,subprocess.SubprocessError):
        return {"status":"BLOCKED","reasons":["invalid_or_unavailable_git_tree"],
                "authorizes_execution":False,"acceptance_verified":False,
                "transient_effects_verified":False}
