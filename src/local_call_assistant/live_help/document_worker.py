"""Read one in-memory document. Never print diagnostics or deserialize Python objects."""

import json
import os
import sys

from local_call_assistant.live_help.documents import MAX_BYTES, MEMORY, Reason, Refused


def _offline(event: str, args: tuple) -> None:
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.system", "os.fork")):
        raise PermissionError


def _limits() -> None:
    if sys.platform != "win32":
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
        os.nice(5)
        return

    # In a venv the parent may only see the redirecting launcher. Apply
    # the single-process limit here, to the actual Python interpreter.
    import ctypes
    from ctypes import wintypes as win

    from local_call_assistant.capture import windows_job

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = win.HANDLE
    kernel.GetCurrentProcess.restype = win.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise Refused()
    try:
        limits = windows_job._Limits()
        # JOB_OBJECT_LIMIT_PROCESS_MEMORY | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        limits.basic.flags = 0x100 | 0x8
        limits.basic.processes = 1
        limits.memory_limits_and_peaks[0] = MEMORY
        if not kernel.SetInformationJobObject(win.HANDLE(job), windows_job.EXTENDED_LIMIT_INFORMATION,
                                              ctypes.byref(limits), ctypes.sizeof(limits)):
            raise Refused()
        if not kernel.AssignProcessToJobObject(win.HANDLE(job), win.HANDLE(kernel.GetCurrentProcess())):
            raise Refused()
    finally:
        # Without KILL_ON_JOB_CLOSE, membership keeps these limits alive.
        windows_job.close(job)


def main() -> None:
    try:
        _limits()
        sys.addaudithook(_offline)
        data = sys.stdin.buffer.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise Refused(Reason.LARGE)
        suffix = sys.argv[1]
        if suffix == ".pdf":
            from local_call_assistant.live_help.pdf import read_pdf
            text = read_pdf(data)
        else:
            from local_call_assistant.live_help.office import read_office
            text = read_office(data, suffix)
        reply = (text.visible, "\n\n".join(text.private), "\n\n".join(text.joined),
                 text.missing, text.missing_results)
    except Refused as failure:
        reply = failure.reason.name
    except Exception:
        reply = Reason.DAMAGED.name
    sys.stdout.buffer.write(json.dumps(reply, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()
