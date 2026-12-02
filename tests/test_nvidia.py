"""NVIDIA cards without PyTorch: free video memory from the driver, CUDA libraries from NVIDIA's packages."""

import ctypes
import sys
import types

import pytest

from kanjilens import nvidia


class FakeNvml:
    def __init__(self, init=0, found=0):
        self.init, self.found, self.shut = init, found, False

    def nvmlInit_v2(self):
        return self.init

    def nvmlDeviceGetHandleByIndex_v2(self, index, handle):
        return self.found

    def nvmlDeviceGetMemoryInfo(self, handle, info):
        memory = ctypes.cast(info, ctypes.POINTER(nvidia._Memory)).contents
        memory.total, memory.free = 12 * 2**30, 9 * 2**30
        return 0

    def nvmlShutdown(self):
        self.shut = True


def test_free_and_total_video_memory(monkeypatch):
    nvml = FakeNvml()
    monkeypatch.setattr(nvidia.ctypes, "CDLL", lambda name: nvml)
    assert nvidia.memory() == (9 * 1024, 12 * 1024) and nvml.shut


@pytest.mark.parametrize("nvml", [FakeNvml(init=1), FakeNvml(found=1)])
def test_a_driver_that_does_not_answer(monkeypatch, nvml):
    monkeypatch.setattr(nvidia.ctypes, "CDLL", lambda name: nvml)
    assert nvidia.memory() is None


def test_no_nvidia_driver(monkeypatch):
    def missing(name):
        raise OSError("nvml.dll not found")

    monkeypatch.setattr(nvidia.ctypes, "CDLL", missing)
    assert nvidia.memory() is None


@pytest.mark.skipif(sys.platform != "win32", reason="DLL folders are a Windows thing")
def test_cuda_libraries_of_nvidias_packages_are_found(monkeypatch, tmp_path):
    for package in ("cublas", "cuda_runtime"):
        (tmp_path / "nvidia" / package / "bin").mkdir(parents=True)
    spec = types.SimpleNamespace(submodule_search_locations=[str(tmp_path / "nvidia")])
    monkeypatch.setattr("importlib.util.find_spec", lambda name: spec)
    added = []
    monkeypatch.setattr(nvidia.os, "add_dll_directory", lambda path: added.append(path) or path)
    monkeypatch.setattr(nvidia, "_dll_dirs", [])
    monkeypatch.setenv("PATH", "")
    nvidia.add_cuda_libraries()
    assert sorted(added) == sorted(str(tmp_path / "nvidia" / p / "bin") for p in ("cublas", "cuda_runtime"))
    nvidia.add_cuda_libraries()  # once is enough
    assert len(added) == 2
