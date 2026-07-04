import json

from data.generate_logs import (
    DEFAULT_KB_PATH,
    generate_events,
    load_known_codes,
    render,
)


def test_load_known_codes_returns_codes_from_kb():
    codes = load_known_codes(DEFAULT_KB_PATH)
    assert "P0301" in codes
    assert len(codes) > 50


def test_generate_events_is_reproducible_with_seed():
    known_codes = load_known_codes(DEFAULT_KB_PATH)
    events_a = generate_events(count=10, seed=42, known_codes=known_codes)
    events_b = generate_events(count=10, seed=42, known_codes=known_codes)
    assert [e.to_dict() for e in events_a] == [e.to_dict() for e in events_b]


def test_generate_events_freeze_frame_ranges():
    known_codes = load_known_codes(DEFAULT_KB_PATH)
    events = generate_events(count=50, seed=7, known_codes=known_codes)
    for event in events:
        ff = event.freeze_frame
        assert 600 <= ff.engine_rpm <= 6000
        assert 0 <= ff.vehicle_speed_kmh <= 200
        assert -40 <= ff.coolant_temp_c <= 130
        assert 0 <= ff.engine_load_pct <= 100
        assert -25 <= ff.fuel_trim_pct <= 25
        assert event.status in ("active", "pending", "permanent")


def test_render_jsonl_produces_valid_json_lines():
    known_codes = load_known_codes(DEFAULT_KB_PATH)
    events = generate_events(count=5, seed=1, known_codes=known_codes)
    output = render(events, "jsonl")
    lines = output.splitlines()
    assert len(lines) == 5
    for line in lines:
        parsed = json.loads(line)
        assert {"timestamp", "code", "status", "freeze_frame"} <= parsed.keys()


def test_render_text_produces_one_line_per_event():
    known_codes = load_known_codes(DEFAULT_KB_PATH)
    events = generate_events(count=4, seed=1, known_codes=known_codes)
    output = render(events, "text")
    lines = output.splitlines()
    assert len(lines) == 4
    assert all("DTC" in line for line in lines)
