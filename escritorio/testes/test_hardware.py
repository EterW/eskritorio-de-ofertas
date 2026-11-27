from __future__ import annotations

from escritorio.ia.hardware import HardwareDetector, choose_model


def test_choose_model_prefers_gpu_for_8gb():
    recommended, selected = choose_model(16, 8, ["qwen3:8b", "qwen3:4b"])
    assert recommended == "qwen3:8b"
    assert selected == "qwen3:8b"


def test_choose_model_uses_small_cpu_model():
    recommended, selected = choose_model(4, 0, [])
    assert recommended == "qwen2.5:1.5b"
    assert selected == ""


def test_detector_returns_a_profile_without_network():
    profile = HardwareDetector().detect()
    assert profile.ram_gb >= 0
    assert profile.recommended_model
    assert profile.selected_model == ""
