"""Plan bounded task passes. Durations are seconds, value is expected task benefit."""
import argparse
import json
import math
import time


def seconds(text):
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("expected finite nonnegative seconds")
    return value


def plan(start, minimum, maximum, reserve, options, now):
    if not 0 <= minimum <= maximum or reserve > maximum or now < start:
        raise ValueError("invalid task window or clock reset")
    elapsed = now - start
    remaining = max(0, maximum - elapsed)
    usable = remaining - reserve
    eligible = []
    for name, duration, benefit in options:
        if not name or duration <= 0 or benefit <= 0:
            raise ValueError("each pass needs a name, positive duration and positive value")
        if duration <= usable:
            eligible.append((benefit / duration, benefit, name))
    action = "work" if eligible else "replan" if usable > 0 else "verify"
    if remaining == 0:
        action = "stop"
    return dict(action=action, next=max(eligible)[2] if eligible else None,
                seconds_left=remaining, work_seconds=max(0, usable),
                minimum_left=max(0, minimum - elapsed), can_finish=elapsed >= minimum)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("minimum", type=seconds)
    parser.add_argument("maximum", type=seconds)
    parser.add_argument("--start", type=seconds, help="monotonic start returned by first call on this machine")
    parser.add_argument("--reserve", type=seconds, default=0, help="seconds for verification and reporting")
    parser.add_argument("--pass", dest="passes", nargs=3, action="append", default=[],
                        metavar=("NAME", "SECONDS", "VALUE"))
    args = parser.parse_args()
    now = time.monotonic()
    start = now if args.start is None else args.start
    try:
        choices = [(name, seconds(cost), seconds(value)) for name, cost, value in args.passes]
        print(json.dumps(dict(start=start, **plan(start, args.minimum, args.maximum,
                                                  args.reserve, choices, now))))
    except (ValueError, argparse.ArgumentTypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
