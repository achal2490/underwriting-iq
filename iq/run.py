"""Run an investigation and write a readable JSON trace."""
import argparse
from datetime import date
from pathlib import Path

from .agent import investigate
from .investigate import OBJECTIVE, baseline
from .tools import Period, Tools


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("mode", choices=("baseline", "mock", "openai"))
    parser.add_argument("--start", type=date.fromisoformat)
    parser.add_argument("--end", type=date.fromisoformat)
    parser.add_argument("--objective", default=OBJECTIVE)
    parser.add_argument("--model", default="gpt-4.1-mini")
    parser.add_argument("--input-usd-per-million", type=float)
    parser.add_argument("--output-usd-per-million", type=float)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if len(args.objective) > 4000:
        parser.error("Objective must fit 4,000 characters")
    for price in (args.input_usd_per_million, args.output_usd_per_million):
        if price is not None and not 0 <= price < 100000:
            parser.error("Price must be a finite, nonnegative amount per million tokens")
    period = Period(start=args.start, end=args.end)
    with Tools(args.database) as tools:
        if args.mode == "baseline":
            report = baseline(tools, period, args.objective)
        else:
            report = investigate(tools, period, args.objective, mock=args.mode == "mock",
                                 model_name=args.model, input_price=args.input_usd_per_million,
                                 output_price=args.output_usd_per_million)
    payload = report.model_dump_json(indent=2)
    if args.out:
        args.out.write_text(payload+"\n", encoding="utf-8")
    else:
        print(payload)
    if report.status in ("unavailable", "failed", "limited"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
