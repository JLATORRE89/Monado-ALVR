#!/usr/bin/env python3
"""Never dereference a missing encoder; retry a failed open with a bounded backoff (step 19).

EncodePipeline::Create() catches the VAAPI exception and returns nullptr, but Encoder::present()
called encoder->SetParams()/PushFrame() unconditionally. On 2026-11-12 the Arc A750 was replaced by
an Arc Pro B60 (Battlemage, xe kernel driver); the system iHD 24.1.0 media driver cannot initialise
it (vaInitialize error 18), so every service start since then died with SIGSEGV addr=(nil) on the
first compositor frame (Encoder.cpp:420, journal + addr2line, 2026-12-13).
Now the open is retried from present() with a bounded backoff (1, 2, 4 ... 60 s; 8 attempts in
about two minutes). Meanwhile the compositor keeps rendering, so OpenXR apps keep running, but no
video is encoded. After the last attempt the encoder stays disabled until the service restarts
([INTEL-XR-SERVER] ENCODER_DISABLED). The device path and input frame are computed once and
reused, so retries allocate nothing new apart from the attempted pipeline itself.
Markers: ENCODER_UNAVAILABLE (first three failures and the last), ENCODER_RECOVERED, ENCODER_DISABLED.
The policy is header-only (IntelXrEncoderRetry.hpp) so it can be unit-tested without a GPU
(tests/intel-xr/test_encoder_retry.py). Non-destructive and idempotent.
"""
from __future__ import annotations

import os
from pathlib import Path


def project_root() -> Path:
    if os.getenv("INTEL_XR_ROOT"):
        return Path(os.environ["INTEL_XR_ROOT"]).resolve()
    here = Path(__file__).resolve()
    for candidate in (Path.cwd(), here.parent):
        for parent in (candidate, *candidate.parents):
            if parent.name == "intel-xr-prototype":
                return parent
    inferred = here.parents[3]
    if (inferred / "src" / "Monado-ALVR").is_dir():
        return inferred
    raise SystemExit("ERROR: cannot locate intel-xr-prototype; set INTEL_XR_ROOT")


def patch_once(path: Path, old: str, new: str, marker: str) -> bool:
    text = path.read_text()
    if marker in text:
        print(f"[already patched] {path}: {marker}")
        return False
    if old not in text:
        raise SystemExit(f"ERROR: insertion point missing in {path}: {marker}")
    path.write_text(text.replace(old, new, 1))
    print(f"[patched] {path}: {marker}")
    return True


def write_once(path: Path, content: str) -> bool:
    if path.is_file() and path.read_text() == content:
        print(f"[already patched] {path}")
        return False
    if path.exists():
        raise SystemExit(f"ERROR: {path} exists with different content; refusing to overwrite")
    path.write_text(content)
    print(f"[patched] {path}: created")
    return True


RETRY_HPP = """#pragma once

// INTEL_XR_ENCODER_RETRY: bounded retry policy for a failed encoder open (companion step 19,
// scripts/apply-alvr-render-encoder-guard.py in Monado-ALVR). Header-only so it can be tested
// without a GPU.

#include <algorithm>
#include <chrono>
#include <cstdint>

namespace alvr {

struct IntelXrEncoderRetry {
    using Clock = std::chrono::steady_clock;

    static constexpr uint32_t kMaxAttempts = 8;
    static constexpr std::chrono::milliseconds kFirstDelay { 1000 };
    static constexpr std::chrono::milliseconds kMaxDelay { 60000 };

    uint32_t failures = 0;
    Clock::time_point nextAttempt {};

    bool exhausted() const { return failures >= kMaxAttempts; }

    bool due(Clock::time_point now) const { return !exhausted() && now >= nextAttempt; }

    // Delay before the attempt that follows the given number of failures: 1, 2, 4 ... 60 s.
    static std::chrono::milliseconds delayAfter(uint32_t failureCount)
    {
        auto delay = kFirstDelay;
        for (uint32_t i = 1; i < failureCount && delay < kMaxDelay; ++i) {
            delay *= 2;
        }
        return std::min(delay, kMaxDelay);
    }

    // Records a failed attempt at `now`; returns true when another attempt will be made.
    bool onFailure(Clock::time_point now)
    {
        ++failures;
        if (exhausted()) {
            return false;
        }
        nextAttempt = now + delayAfter(failures);
        return true;
    }

    void onSuccess()
    {
        failures = 0;
        nextAttempt = {};
    }

    // Log the first three failures and the final one, not every attempt.
    bool shouldLogFailure() const { return failures <= 3 || exhausted(); }
};

}
"""

src = project_root() / "src" / "alvr_render" / "src"
encoder_hpp = src / "Encoder.hpp"
encoder_cpp = src / "Encoder.cpp"
for f in (encoder_hpp, encoder_cpp):
    if not f.is_file():
        raise SystemExit(f"ERROR: required source file missing: {f}")

write_once(src / "IntelXrEncoderRetry.hpp", RETRY_HPP)

# 1. Members: what a retry needs, kept from the first open.
patch_once(
    encoder_hpp,
    """#include "alvr_server/IDRScheduler.h"
""",
    """#include "alvr_server/IDRScheduler.h"

#include <string>

#include "IntelXrEncoderRetry.hpp"
""",
    '#include "IntelXrEncoderRetry.hpp"',
)
patch_once(
    encoder_hpp,
    """    bool requestIdrRegistered = false;
""",
    """    bool requestIdrRegistered = false;

    // INTEL_XR_ENCODER_GUARD (step 19): open inputs, kept for retries after a failed open.
    std::string intelXrDevicePath;
    VkFrame* intelXrInputFrame = nullptr;
    u32 intelXrWidth = 0;
    u32 intelXrHeight = 0;
    IntelXrEncoderRetry intelXrRetry;
    bool intelXrTryOpenEncoder();
""",
    "INTEL_XR_ENCODER_GUARD",
)

# 2. First open goes through the guarded path.
patch_once(
    encoder_cpp,
    """    encoder = EncodePipeline::Create(vkCtx, devicePath, *frame, out.imageCI.extent.width, out.imageCI.extent.height);

    idrScheduler.OnStreamStart();
""",
    """    // INTEL_XR_ENCODER_GUARD: Create() returns nullptr when the encoder cannot be opened (e.g. a
    // media driver without support for the GPU); keep the inputs and retry from present().
    intelXrDevicePath = devicePath;
    intelXrInputFrame = frame;
    intelXrWidth = out.imageCI.extent.width;
    intelXrHeight = out.imageCI.extent.height;
    intelXrTryOpenEncoder();
""",
    "intelXrInputFrame = frame;",
)

# 3. The guarded open and the check in present().
patch_once(
    encoder_cpp,
    """void Encoder::present(u32 idx, u64 timelineVal, ViewsInfo const& views)
{
    renderer.get().render(vkCtx, idx, timelineVal);
""",
    """bool Encoder::intelXrTryOpenEncoder()
{
    encoder = EncodePipeline::Create(vkCtx, intelXrDevicePath, *intelXrInputFrame, intelXrWidth, intelXrHeight);
    if (encoder) {
        if (intelXrRetry.failures > 0) {
            std::cerr << "[INTEL-XR-SERVER] ENCODER_RECOVERED after_failures=" << intelXrRetry.failures
                      << " device=" << intelXrDevicePath << std::endl;
        }
        intelXrRetry.onSuccess();
        idrScheduler.OnStreamStart();
        return true;
    }
    bool const willRetry = intelXrRetry.onFailure(IntelXrEncoderRetry::Clock::now());
    if (intelXrRetry.shouldLogFailure()) {
        std::cerr << "[INTEL-XR-SERVER] ENCODER_UNAVAILABLE attempt=" << intelXrRetry.failures << "/"
                  << IntelXrEncoderRetry::kMaxAttempts << " device=" << intelXrDevicePath;
        if (willRetry) {
            std::cerr << " retry_in_ms=" << IntelXrEncoderRetry::delayAfter(intelXrRetry.failures).count()
                      << std::endl;
        } else {
            std::cerr << std::endl
                      << "[INTEL-XR-SERVER] ENCODER_DISABLED no video is streamed until the service "
                         "restarts; check the VAAPI driver (vainfo) for "
                      << intelXrDevicePath << std::endl;
        }
    }
    return false;
}

void Encoder::present(u32 idx, u64 timelineVal, ViewsInfo const& views)
{
    renderer.get().render(vkCtx, idx, timelineVal);

    // INTEL_XR_ENCODER_PRESENT_GUARD: without an encoder keep compositing (apps stay alive) and
    // retry the open on the bounded backoff; never dereference a null encoder.
    if (!encoder) {
        if (!intelXrInputFrame || !intelXrRetry.due(IntelXrEncoderRetry::Clock::now())
            || !intelXrTryOpenEncoder()) {
            return;
        }
    }
""",
    "INTEL_XR_ENCODER_PRESENT_GUARD",
)
