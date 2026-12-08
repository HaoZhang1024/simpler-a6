# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Offline checks for the A6 native model fixtures and analytical diamond."""

import runpy
import struct
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[2] / "support/a6_calendar/model_cases/prepare.py"
PREPARE = runpy.run_path(str(MODULE))
LOCK = PREPARE["swa"].read_json(MODULE.with_name("sources.json"))


class ModelCasePrepareTest(unittest.TestCase):
    def test_frozen_inputs_and_a6_partitions(self):
        for case, expected in PREPARE["EXPECTED_COUNTS"].items():
            if case == PREPARE["DIAMOND"]:
                continue
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temporary:
                bundle = Path(temporary) / "case"
                _, tasks, converted, _, references = PREPARE["expected_case"](case, LOCK, bundle)
                self.assertEqual((len(tasks), PREPARE["member_count"](converted), len(references)), expected)
                self.assertTrue(all(kernels[2] < 0 for _, kernels in converted.values()))
                if case in PREPARE["TOPK_TASKS"]:
                    task = PREPARE["TOPK_TASKS"][case]
                    self.assertEqual(tasks[task][0], 32)
                    self.assertEqual(converted[task][0], 54)

    def test_diamond_oracle_and_padding(self):
        with tempfile.TemporaryDirectory() as temporary:
            bundle = Path(temporary) / "diamond"
            signature, _, _, _, files = PREPARE["expected_case"]("mpmd_diamond", LOCK, bundle)
            self.assertEqual(files, [f"reference/{i}.bin" for i in range(1, 5)])
            expected_pairs = ((12, 0), (15, 15), (25, 25), (65, 22))
            sentinel = (1 << 64) - 1
            for index, (path, pair) in enumerate(zip(files, expected_pairs), start=1):
                self.assertEqual(struct.unpack("<16Q", (bundle / path).read_bytes()), (*pair, *([sentinel] * 14)))
                self.assertEqual((bundle / f"input{index}.bin").read_bytes(), b"\xff" * 128)
            (bundle / "reference/0.bin").write_bytes(b"\x00")
            with self.assertRaisesRegex(ValueError, "set of writable device buffers"):
                PREPARE["verify_reference_coverage"](bundle, signature, 4)

    def test_tool_checks_all_source_digests_without_cann(self):
        for logical in LOCK["files"]:
            self.assertTrue(PREPARE["checked_asset"](LOCK, logical).is_file())


if __name__ == "__main__":
    unittest.main()
