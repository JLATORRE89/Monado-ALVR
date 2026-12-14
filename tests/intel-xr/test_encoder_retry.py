#!/usr/bin/env python3
"""Regression test for companion step 19 (scripts/apply-alvr-render-encoder-guard.py).

Compiles the header-only retry policy with g++ and checks the backoff, the attempt cap and the
log rate limit, then checks that the patched Encoder.cpp guards every encoder use in present().
No GPU needed.  Run: python3 tests/intel-xr/test_encoder_retry.py
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(os.environ.get("INTEL_XR_ROOT", Path(__file__).resolve().parents[4]))
SRC = ROOT / "src" / "alvr_render" / "src"

DRIVER = r"""
#include "IntelXrEncoderRetry.hpp"
#include <cassert>
#include <cstdio>
using alvr::IntelXrEncoderRetry;
using namespace std::chrono;
int main()
{
    long expected[] = {1000, 2000, 4000, 8000, 16000, 32000, 60000, 60000};
    for (unsigned i = 1; i <= 8; ++i)
        assert(IntelXrEncoderRetry::delayAfter(i).count() == expected[i - 1]);

    IntelXrEncoderRetry r;
    auto t = IntelXrEncoderRetry::Clock::time_point {} + hours(1);
    assert(r.due(t));
    unsigned logged = 0, attempts = 0;
    while (r.due(t)) {
        ++attempts;
        bool more = r.onFailure(t);
        logged += r.shouldLogFailure();
        assert(more == (attempts < IntelXrEncoderRetry::kMaxAttempts));
        if (more) {
            assert(!r.due(t + r.delayAfter(r.failures) - milliseconds(1)));
            t += r.delayAfter(r.failures);
        } else {
            t += hours(1);
        }
    }
    assert(attempts == IntelXrEncoderRetry::kMaxAttempts);
    assert(r.exhausted() && !r.due(t + hours(24)));
    assert(logged == 4);  // first three + the final one

    IntelXrEncoderRetry s;
    s.onFailure(t);
    s.onSuccess();
    assert(s.failures == 0 && s.due(t));
    std::puts("RETRY_POLICY_OK");
    return 0;
}
"""


class EncoderRetryTest(unittest.TestCase):
    def test_policy(self):
        header = SRC / "IntelXrEncoderRetry.hpp"
        self.assertTrue(header.is_file(), f"run the companion helpers first: {header}")
        with tempfile.TemporaryDirectory() as tmp:
            cpp = Path(tmp) / "t.cpp"
            exe = Path(tmp) / "t"
            cpp.write_text(DRIVER)
            subprocess.run(["g++", "-std=c++20", "-Wall", "-Werror", "-I", str(SRC), str(cpp), "-o", str(exe)],
                           check=True)
            out = subprocess.run([str(exe)], check=True, capture_output=True, text=True).stdout
            self.assertIn("RETRY_POLICY_OK", out)

    def test_present_guards_encoder(self):
        text = (SRC / "Encoder.cpp").read_text()
        body = text[text.index("void Encoder::present("):]
        guard = body.index("INTEL_XR_ENCODER_PRESENT_GUARD")
        first_use = re.search(r"encoder->", body).start()
        self.assertLess(guard, first_use, "encoder used before the null guard in present()")
        self.assertNotIn("encoder = EncodePipeline::Create(vkCtx, devicePath",
                         text, "initEncoding must open through intelXrTryOpenEncoder()")


if __name__ == "__main__":
    sys.exit(unittest.main())
