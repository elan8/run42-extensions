"""Run the same real firmware and GPIO requests through both protocol hosts."""
import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CATEGORY = HERE.parent
ROOT = CATEGORY.parent
GPIOD_ODR = 0x40020C14


def run_host(backend: str, image: Path, binary: Path | None = None) -> None:
    labwired = backend == "labwired"
    name = "run42-elf-host" if labwired else "run42-renode-host"
    suffix = ".exe" if os.name == "nt" else ""
    host = binary or CATEGORY / backend / "target" / "release" / (name + suffix)
    system = ROOT / ".cache/labwired/configs/systems/nucleo-f407.yaml" if labwired else HERE / "f407.repl"
    open_request = {"cmd": "open", "image": str(image), "system": str(system)}
    if labwired:
        open_request["tick_interval"] = 16
    levels = [False, True, True, False, True, False]
    steps = [
        {"cmd": "step", "ns": 1_000_000, "gpio": [["PA0", level]], "pads": [],
         "read": [GPIOD_ODR], "read_gpio": ["PD12"]}
        for level in levels
    ]
    unsupported_pin = {**steps[0], "gpio": [["PZ0", False]]}
    commands = [open_request, {"cmd": "symbol", "name": "Reset"}, *steps, unsupported_pin, {"cmd": "close"}]
    replies = exchange(host, commands)
    opened, symbol, *results, invalid, closed = replies
    assert opened["ok"] and opened["protocol"] == 2 and opened["version"], opened
    expected = {"digital-gpio", "read-word", "elf-symbols"}
    if labwired:
        expected.update({"analog-pad-input", "output-change-time"})
    assert set(opened["capabilities"]) == expected, opened
    assert symbol["ok"] and 0x08000000 <= symbol["address"] < 0x08100000, symbol
    for tick, (result, level) in enumerate(zip(results, levels, strict=True), start=1):
        assert result["ok"] and result["time_ns"] == tick * 1_000_000, result
        assert result["levels"] == [level] and result["values"] == [int(level) << 12], result
    assert not invalid["ok"] and "PZ0" in invalid["error"], invalid
    assert closed["ok"], closed
    print(f"{backend}: shared ELF, six GPIO and clock checkpoints, invalid pin rejection")


def exchange(host: Path, commands: list[dict]) -> list[dict]:
    payload = "".join(json.dumps(command) + "\n" for command in commands)
    completed = subprocess.run(
        [host], input=payload, stdout=subprocess.PIPE, check=True, text=True, timeout=60
    )
    replies = [json.loads(line) for line in completed.stdout.splitlines()]
    assert len(replies) == len(commands), replies
    return replies


def check_analog(host: Path, image: Path) -> None:
    system = ROOT / ".cache/labwired/configs/systems/nucleo-f407.yaml"
    pin = json.loads((CATEGORY / "labwired/upstream.json").read_text())
    open_request = {"cmd": "open", "image": str(image), "system": str(system), "tick_interval": 16}
    symbol_request = {"cmd": "symbol", "name": "ADC_CODE"}
    close_request = {"cmd": "close"}
    opened, symbol, closed = exchange(host, [open_request, symbol_request, close_request])
    assert opened["ok"] and opened["version"] == pin["revision"], opened
    assert symbol["ok"] and closed["ok"], (symbol, closed)
    inputs = (0, 330, 1650, 2970, 3300)
    steps = [
        {"cmd": "step", "ns": 1_000_000, "pads": [["PA1", mv]], "read": [symbol["address"]]}
        for mv in inputs
    ]
    opened, *results, closed = exchange(host, [open_request, *steps, close_request])
    assert opened["ok"] and closed["ok"], (opened, closed)
    for index, (result, mv) in enumerate(zip(results, inputs, strict=True), start=1):
        assert result["ok"] and result["time_ns"] == index * 1_000_000, result
        assert abs(result["values"][0] - round(mv * 4095 / 3300)) <= 1, result
    print("labwired: five analog ADC checkpoints and pinned upstream revision")


def check_change_time(host: Path, image: Path) -> None:
    """The probe mirrors PA0 to PD12 in a tight loop: a flipped input shows as an output change early in the step."""
    system = ROOT / ".cache/labwired/configs/systems/nucleo-f407.yaml"
    open_request = {"cmd": "open", "image": str(image), "system": str(system), "tick_interval": 16}
    levels = [True, True, False]
    steps = [
        {"cmd": "step", "ns": 100_000, "gpio": [["PA0", level]], "pads": [], "read": [GPIOD_ODR],
         "read_gpio": ["PD12"], "watch": [GPIOD_ODR], "watch_gpio": ["PD12"], "watch_resolution_ns": 100}
        for level in levels
    ]
    plain = {"cmd": "step", "ns": 100_000, "gpio": [["PA0", True]], "pads": [], "read": [GPIOD_ODR]}
    opened, *results, unwatched, closed = exchange(host, [open_request, *steps, plain, {"cmd": "close"}])
    assert opened["ok"] and closed["ok"], (opened, closed)
    for tick, (result, level) in enumerate(zip(results, levels, strict=True)):
        start = tick * 100_000
        assert result["ok"] and result["levels"] == [level], result
        changed = levels[tick - 1] != level if tick else level
        for field in ("changed_ns", "changed_gpio_ns"):
            [time] = result[field]
            if changed:
                # The loop takes well under 10 us to see the input and write the output.
                assert time is not None and start < time <= start + 10_000 and time % 100 == 0, result
            else:
                assert time is None, result
    assert unwatched["ok"] and unwatched["changed_ns"] == [] and unwatched["changed_gpio_ns"] == [], unwatched
    print("labwired: output change times for a flipped input, none without a change")


def compile_probe(elf: Path, *flags: str) -> None:
    subprocess.run(
        ["rustc", "--target", "thumbv7em-none-eabihf", "--edition", "2021",
         "-C", "opt-level=2", "-C", "panic=abort", "-C", f"link-arg=-T{HERE / 'probe.ld'}",
         *flags, "-o", str(elf), str(HERE / "probe.rs")],
        check=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("labwired", "renode"))
    parser.add_argument("--host", type=lambda path: Path(path).resolve())
    args = parser.parse_args()
    if args.host and not args.backend:
        parser.error("--host requires --backend")
    with tempfile.TemporaryDirectory() as directory:
        elf = Path(directory) / "probe.elf"
        compile_probe(elf)
        for backend in (args.backend,) if args.backend else ("labwired", "renode"):
            run_host(backend, elf, args.host)
            if backend == "labwired":
                analog_elf = Path(directory) / "analog.elf"
                compile_probe(analog_elf, "--cfg", "labwired_adc")
                suffix = ".exe" if os.name == "nt" else ""
                host = args.host or CATEGORY / "labwired/target/release" / f"run42-elf-host{suffix}"
                check_analog(host, analog_elf)
                check_change_time(host, elf)
