"""Read CPU and resident-memory observations from the current diagnostic worker only."""

import ctypes
import sys

from pacd_sim.metrics.worker_resources import PeakMethod


def _windows_peak_working_set() -> int:
    """Read the current process lifetime peak working set using the native byte count."""
    from ctypes import wintypes

    class ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    query = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD]
    query.restype = wintypes.BOOL
    counters = ProcessMemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    # The process pseudo-handle refers only to the caller and requires no close.
    if not query(wintypes.HANDLE(-1), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(counters.PeakWorkingSetSize)


def process_peak(dedicated: bool) -> tuple[PeakMethod, int | None]:
    """Report a kernel high-water mark only for a fresh dedicated worker."""
    if not dedicated:
        return "unavailable_shared_process", None
    try:
        method: PeakMethod
        if sys.platform == "win32":
            method, peak = "windows_peak_working_set", _windows_peak_working_set()
        elif sys.platform in ("linux", "darwin"):
            import resource

            high_water = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            method, peak = (
                ("linux_ru_maxrss_kib", high_water * 1024)
                if sys.platform == "linux"
                else ("darwin_ru_maxrss_bytes", high_water)
            )
        else:
            return "unavailable_platform", None
        if 0 < peak < 2**63:
            return method, peak
    except (ImportError, OSError, AttributeError):
        pass
    return "unavailable_read_error", None
