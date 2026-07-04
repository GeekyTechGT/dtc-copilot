"""Synthetic DTC log generator.

Produces plausible-but-fake OBD-II log fragments for the `explain_log` tool (RF3).
No real vehicle data is used or referenced -- see docs/data-spec.md.

Usage:
    python data/generate_logs.py --count 5 --seed 1 --format jsonl
    python data/generate_logs.py --count 5 --seed 1 --format text --output sample.log
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

DEFAULT_KB_PATH = Path(__file__).parent / "dtc_codes.csv"

# Plausible-looking codes that are deliberately absent from the knowledge base (manufacturer
# specific / reserved ranges). Injected at low probability so `explain_log` has something to
# flag as a potential hallucination downstream (see docs/observability.md §1.1).
UNKNOWN_CODE_POOL = ["P1350", "P1450", "P1520", "P1128", "B1318", "C1214"]

STATUSES = ("active", "pending", "permanent")

UNKNOWN_CODE_PROBABILITY = 0.08


@dataclass(frozen=True)
class FreezeFrame:
    engine_rpm: int
    vehicle_speed_kmh: int
    coolant_temp_c: int
    engine_load_pct: int
    fuel_trim_pct: float

    def to_dict(self) -> dict[str, float | int]:
        return {
            "engine_rpm": self.engine_rpm,
            "vehicle_speed_kmh": self.vehicle_speed_kmh,
            "coolant_temp_c": self.coolant_temp_c,
            "engine_load_pct": self.engine_load_pct,
            "fuel_trim_pct": self.fuel_trim_pct,
        }


@dataclass(frozen=True)
class LogEvent:
    timestamp: str
    code: str
    status: str
    freeze_frame: FreezeFrame

    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "code": self.code,
            "status": self.status,
            "freeze_frame": self.freeze_frame.to_dict(),
        }

    def to_text(self) -> str:
        ff = self.freeze_frame
        ts = self.timestamp.replace("T", " ").replace("Z", "")
        return (
            f"[{ts}] DTC {self.code} {self.status.upper():<9} "
            f"rpm={ff.engine_rpm} speed={ff.vehicle_speed_kmh} "
            f"clt={ff.coolant_temp_c} load={ff.engine_load_pct} ft={ff.fuel_trim_pct}"
        )


def load_known_codes(kb_path: Path) -> list[str]:
    with kb_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        codes = [row["code"] for row in reader if row.get("code")]
    if not codes:
        raise ValueError(f"No DTC codes found in {kb_path}")
    return codes


def _random_freeze_frame(rng: random.Random) -> FreezeFrame:
    return FreezeFrame(
        engine_rpm=rng.randint(600, 6000),
        vehicle_speed_kmh=rng.randint(0, 200),
        coolant_temp_c=rng.randint(-40, 130),
        engine_load_pct=rng.randint(0, 100),
        fuel_trim_pct=round(rng.uniform(-25, 25), 1),
    )


def _pick_code(rng: random.Random, known_codes: list[str]) -> str:
    if rng.random() < UNKNOWN_CODE_PROBABILITY:
        return rng.choice(UNKNOWN_CODE_POOL)
    return rng.choice(known_codes)


def generate_events(count: int, seed: int, known_codes: list[str]) -> list[LogEvent]:
    rng = random.Random(seed)
    start = datetime(2026, 7, 4, 14, 32, 10, tzinfo=UTC)
    events = []
    for i in range(count):
        timestamp = (start + timedelta(seconds=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        events.append(
            LogEvent(
                timestamp=timestamp,
                code=_pick_code(rng, known_codes),
                status=rng.choice(STATUSES),
                freeze_frame=_random_freeze_frame(rng),
            )
        )
    return events


def render(events: list[LogEvent], fmt: str) -> str:
    if fmt == "jsonl":
        return "\n".join(json.dumps(e.to_dict()) for e in events)
    if fmt == "text":
        return "\n".join(e.to_text() for e in events)
    raise ValueError(f"Unsupported format: {fmt}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Generate synthetic DTC log fragments.")
    parser.add_argument("--count", type=int, default=5, help="Number of log events to generate.")
    parser.add_argument("--seed", type=int, default=1, help="Random seed for reproducibility.")
    parser.add_argument("--format", choices=["jsonl", "text"], default="jsonl", help="Output format.")
    parser.add_argument("--output", type=Path, default=None, help="Write to file instead of stdout.")
    parser.add_argument("--kb-path", type=Path, default=DEFAULT_KB_PATH, help="Path to dtc_codes.csv.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    known_codes = load_known_codes(args.kb_path)
    events = generate_events(args.count, args.seed, known_codes)
    output = render(events, args.format)

    if args.output:
        args.output.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
