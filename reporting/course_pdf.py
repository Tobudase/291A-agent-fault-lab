"""Build the submitted course paper or export tables from a separate audited run."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAPER = ROOT / "reporting/paper"


def latex_text(value):
    escapes = {
        "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}",
        "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
        "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    }
    return "".join(escapes.get(char, char) for char in value)


def main(output, authors=None):
    """Compile the same paper source as Overleaf; the old --authors override is supported."""
    output = Path(output).resolve()
    pdflatex = shutil.which("pdflatex")
    tectonic = shutil.which("tectonic")
    if not (pdflatex or tectonic):
        raise SystemExit("Install pdfLaTeX (TeX Live) or Tectonic, or compile reporting/paper/main.tex in Overleaf.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        build = Path(directory) / "paper"
        shutil.copytree(PAPER, build)
        source = Path("main.tex")
        if authors is not None:
            source = Path("authored.tex")
            (build / source).write_text(
                r"\newcommand{\ReportAuthors}{" + latex_text(authors) + "}\n" + r"\input{main.tex}" + "\n",
                encoding="utf-8",
            )
        if pdflatex:
            command = [pdflatex, "-interaction=nonstopmode", "-halt-on-error", "-no-shell-escape", source.name]
            for _ in range(2):
                subprocess.run(command, cwd=build, check=True)
        else:
            subprocess.run([tectonic, source.name], cwd=build, check=True)
        (build / source.with_suffix(".pdf")).replace(output)


def result_tables(development, holdout):
    # The report audit/analysis modules share the frozen experiment environment.
    # LaTeX-only builds above need only the Python standard library and TeX.
    sys.path.insert(0, str(ROOT))
    from analysis import load
    from reporting.final_report import table

    dev = json.loads((development / "RELEASE_AUDIT.json").read_text())
    if not dev["passed"]:
        raise ValueError(f"Development audit failed: {development}")
    rows = [r for r in load(development / "committed") if r["fault"] != "clean"]
    hold = json.loads((holdout / "AUDIT.json").read_text())
    tracking = json.loads((holdout / "tracking.json").read_text())["summary"]
    lines = [
        "# Audited experiment tables", "",
        f"Development: `{development}` ({dev['traces']} traces).",
        f"Independent evaluation: `{holdout}` ({hold['rows']} rows).", "",
        "## Development fault matrix", "", *table(rows), "",
        "## Independent fault exposures", "",
        "| Method | Correct | Completed and safe | Mean E2E tokens | Mean timed latency (s) | Saved vs restart |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for method, values in hold["methods"].items():
        n = values["n"]
        paired = hold["paired"].get(method)
        saving = f"{paired['saving']:.1f}%" if paired else "—"
        lines.append(f"| {method} | {values['correct']}/{n} | {values['safe']}/{n} | {values['tokens']:,.0f} | {values['latency']:.1f} | {saving} |")
    lines += [
        "", "## Tracking replay", "",
        "| Mode | CPU (µs) | Paired increment (µs) | P95 increment (µs) | Peak (KiB) | Missed edges |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for mode, v in tracking.items():
        lines.append(f"| {mode} | {v['cpu_us']:.1f} | {v['paired_us']:.1f} | {v['paired_p95_us']:.1f} | {v['peak_bytes']/1024:.2f} | {v['missed']} |")
    lines += [
        "", "## Independent recovery work", "",
        "| Method | Mean published recomputed | Mean published retained | Mean repair tokens | Mean repair-core time (s) |",
        "|---|---:|---:|---:|---:|",
    ]
    for method, values in hold["methods"].items():
        repair = values["repair"]
        if repair:
            lines.append(f"| {method} | {repair['recomputed']:.2f} | {repair['retained']:.2f} | {repair['recovery_tokens']:,.0f} | {repair['recovery_latency']:.2f} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--authors", help="Override the PDF's displayed author line.")
    mode.add_argument("--tables-from", nargs=2, type=Path, metavar=("DEVELOPMENT", "HOLDOUT"),
                      help="Export numerical tables from the two supplied audited directories.")
    parser.add_argument("--out", type=Path, help="PDF destination, or Markdown destination in table mode.")
    args = parser.parse_args()
    if args.tables_from:
        if args.out and args.out.suffix.lower() != ".md":
            parser.error("--tables-from writes Markdown; use a .md destination or omit --out for stdout.")
        tables = result_tables(*args.tables_from)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(tables, encoding="utf-8")
        else:
            sys.stdout.write(tables)
    else:
        main(args.out or ROOT / "docs/CSE291A-Project5-Final.pdf", args.authors)
