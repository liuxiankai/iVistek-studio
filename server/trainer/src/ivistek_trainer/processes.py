"""Reap owned data-loader descendants as well as the native training process."""

import psutil


def stop_process_tree(pid: int, *, include_parent: bool = True) -> None:
    try:
        parent = psutil.Process(pid)
        if include_parent:
            parent.suspend()
        children = parent.children(recursive=True)
    except psutil.NoSuchProcess:
        return
    for child in reversed(children):
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    if include_parent:
        try:
            parent.kill()
        except psutil.NoSuchProcess:
            pass
    psutil.wait_procs(children, timeout=3)
