"""Check AnTT theorems and the live Python policy's outputs against the formal model.

The checker and std library can be supplied explicitly when run outside this Mac.
"""
import argparse
from itertools import product
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from cancellation import calculate_fee, may_cancel

ROOT = Path(__file__).resolve().parent
LEARNING_TOOLS = ROOT.parent.parent / "rattle-learning" / ".tools"


def antt_bool(value):
    if type(value) is not bool:
        raise TypeError("The cancellation decision must be Boolean.")
    return str(value).lower()


def comparisons(role):
    yield "from std.Bool use false, true"
    yield "from std.Path use refl, ◌≡◌"
    yield "from Contract.Policy use cancellation_fee, may_cancel"
    for index, flags in enumerate(product((False, True), repeat=3), 1):
        inputs = " ".join(map(antt_bool, flags))
        yield f"decision_{index} : may_cancel {inputs} ≡ {antt_bool(may_cancel(*flags))}"
        yield f"decision_{index} = refl"
    rate, limit = (role["rules"][key] for key in ("same_day_fee", "max_people"))
    for guests, same_day in product(range(1, limit + 1), (False, True)):
        name = f"fee_{guests}_{antt_bool(same_day)}"
        yield f"{name} : cancellation_fee {guests} {rate} {antt_bool(same_day)} ≡ {calculate_fee(guests, rate, same_day)}"
        yield f"{name} = refl"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--antt", type=Path, default=LEARNING_TOOLS / "bin" / "antt")
    parser.add_argument("--std", type=Path, default=LEARNING_TOOLS / "upstream" / "antt" / "lib")
    args = parser.parse_args()
    if not args.antt.is_file() or not (args.std / "antt-project.json").is_file():
        parser.error("Supply the AnTT executable and its standard-library directory using --antt and --std.")
    from server import get_agent
    role = get_agent("restaurant")
    with TemporaryDirectory(prefix="mystery-caller-proofs-") as tmp:
        directory = Path(tmp)
        src = directory / "src"
        src.mkdir()
        config = {"name": "Contract", "mounts": {"std": str(args.std.resolve())}, "native-extensions": ["nat"]}
        (directory / "antt-project.json").write_text(json.dumps(config), encoding="utf-8")
        (src / "Lib.antt").write_text("pub mod Policy\npub mod Runtime\n", encoding="utf-8")
        shutil.copy(ROOT / "contracts" / "Policy.antt", src / "Policy.antt")
        (src / "Runtime.antt").write_text("\n".join(comparisons(role)) + "\n", encoding="utf-8")
        subprocess.run([str(args.antt.resolve()), "check", "--no-cache", "src"], cwd=directory, check=True)


if __name__ == "__main__":
    main()
