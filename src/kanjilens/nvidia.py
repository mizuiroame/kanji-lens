"""NVIDIA cards without PyTorch: their free video memory (NVML, which comes with the driver) and the CUDA
libraries CTranslate2 needs (cuBLAS, from NVIDIA's pip packages, installed by the Windows script)."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path

log = logging.getLogger(__name__)

MB = 2**20
_dll_dirs: list = []  # kept: a directory is only searched while its handle lives


class _Memory(ctypes.Structure):
    _fields_ = (("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong))


def memory(device: int = 0) -> tuple[int, int] | None:
    """(free, total) video memory in MB; None without an NVIDIA card and driver."""
    try:
        nvml = ctypes.CDLL("nvml.dll" if sys.platform == "win32" else "libnvidia-ml.so.1")
        if nvml.nvmlInit_v2() != 0:
            return None
        try:
            handle, info = ctypes.c_void_p(), _Memory()
            if nvml.nvmlDeviceGetHandleByIndex_v2(device, ctypes.byref(handle)) != 0:
                return None
            if nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(info)) != 0:
                return None
            return info.free // MB, info.total // MB
        finally:
            nvml.nvmlShutdown()
    except (OSError, AttributeError) as exc:
        log.info("no NVIDIA card: %s", exc)
        return None


def add_cuda_libraries() -> None:
    """Let CTranslate2 find cuBLAS and the CUDA runtime from NVIDIA's pip packages, if they are installed."""
    if sys.platform != "win32" or _dll_dirs:
        return
    import importlib.util

    spec = importlib.util.find_spec("nvidia")
    for root in (spec.submodule_search_locations or []) if spec else []:
        for folder in sorted(Path(root).glob("*/bin")):
            _dll_dirs.append(os.add_dll_directory(str(folder)))
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")
    if _dll_dirs:
        log.info("CUDA libraries from %d NVIDIA packages", len(_dll_dirs))
