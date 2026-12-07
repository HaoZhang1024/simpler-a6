# Copyright (c) PyPTO Contributors.
# This program is free software, you can redistribute it and/or modify it under the terms and conditions of
# CANN Open Software License Agreement Version 2.0 (the "License").
# Please refer to the License for details. You may not use this file except in compliance with the License.
# THIS SOFTWARE IS PROVIDED ON AN "AS IS" BASIS, WITHOUT WARRANTIES OF ANY KIND, EITHER EXPRESS OR IMPLIED,
# INCLUDING BUT NOT LIMITED TO NON-INFRINGEMENT, MERCHANTABILITY, OR FITNESS FOR A PARTICULAR PURPOSE.
# See LICENSE in the root of the software repository for the full text of the License.
# -----------------------------------------------------------------------------------------------------------
"""Offline checks for the upstream Calendar candidate log contract."""

import json
import sys
from pathlib import Path

import pytest

support = Path(__file__).resolve().parents[2] / "support/a6_calendar"
sys.path.insert(0, str(support))
try:
    import host_ideal
finally:
    sys.path.pop(0)

KEY = "00000000000000ee"


def iteration(number, cold, alt, key=KEY):
    prefix = f"pid=42 key={key} iteration={number}"
    variants = {"cold": cold, "backfill": alt}
    zero = min(variants, key=lambda name: variants[name][0])
    one = min(variants, key=lambda name: variants[name][1])
    return [
        f"[INFO] A5 calendar: MISS plan=0000000000000001 rows=434 pid=42 kind=outer key={key}",
        *(
            f"[DEBUG] A5 calendar: IDEAL_TRIAL {prefix} variant={name} plan={i:016x} "
            f"zero_cycles={score[0]} one_us_cycles={score[1]}"
            for i, (name, score) in enumerate(variants.items(), 1)
        ),
        f"[DEBUG] A5 calendar: IDEAL_BEST {prefix} candidates=2 zero_variant={zero} zero_cycles={variants[zero][0]} "
        f"one_us_variant={one} one_us_cycles={variants[one][1]}",
    ]


def test_independent_winners_with_frequency_from_this_device():
    lines = iteration(10, (30, 82), (33, 71)) + iteration(11, (32, 90), (31, 69))
    model = host_ideal.reduce_candidates(lines, clock_hz=50_000_000)
    assert model["zero_us"] == pytest.approx(0.6)
    assert model["one_us"] == pytest.approx(1.38)
    assert model["by_key"][KEY]["zero_gap"]["iteration"] == 10
    assert model["by_key"][KEY]["one_us_gap"]["variant"] == "backfill"
    assert model["by_key"][KEY]["one_us_gap"]["iteration"] == 11
    assert len(model["iterations"][0]["trials"]) == 2


@pytest.mark.parametrize("fault", ["missing", "duplicate", "wrong_winner", "wrong_count", "missing_key", "no_miss"])
def test_rejects_partial_or_misattributed_logs(fault):
    lines = iteration(7, (30, 82), (33, 71))
    if fault == "missing":
        lines.pop(2)
    elif fault == "duplicate":
        lines.insert(2, lines[1])
    elif fault == "wrong_winner":
        lines[-1] = lines[-1].replace("zero_variant=cold", "zero_variant=backfill")
    elif fault == "wrong_count":
        lines[-1] = lines[-1].replace("candidates=2", "candidates=3")
    elif fault == "missing_key":
        lines.append(lines[0].replace(KEY, "00000000000000ff"))
    else:
        lines.pop(0)
    with pytest.raises(ValueError):
        host_ideal.reduce_candidates(lines, clock_hz=100_000_000)


def test_multiple_phase_keys_report_local_scores(tmp_path):
    rank = tmp_path / "rank0"
    (rank / "host").mkdir(parents=True)
    lines = iteration(1, (10, 20), (12, 19)) + iteration(2, (20, 25), (18, 28), "00000000000000ff")
    (rank / "host/host.42.log").write_text("\n".join(lines))
    verdict = dict(
        passed=True,
        numerical_validation=True,
        ideal_replay=True,
        device=3,
        rank=0,
        ranks=1,
        runtime="host_build_graph",
        warmup=0,
        rounds=2,
    )
    (rank / "result.json").write_text(json.dumps(verdict))
    model = host_ideal.analyze_host_model(tmp_path, clock_hz=100_000_000)
    assert model["device"] == 3 and len(model["by_key"]) == 2
    assert "zero_us" not in model and "one_us" not in model
    verdict["ideal_replay"] = False
    (rank / "result.json").write_text(json.dumps(verdict))
    with pytest.raises(ValueError):
        host_ideal.analyze_host_model(tmp_path, clock_hz=100_000_000)
