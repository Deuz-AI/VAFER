# A good task and a weak one

## The plan

The spec lives beside the plan. Its acceptance section reads:

- AC1: Format monthly totals with two decimal places, including negative values and the empty list.
- AC2: Replace files atomically and leave a missing directory untouched.
- AC3: The CLI writes those rows with CRLF endings and reports a missing directory with exit code 2.

```markdown
# Plan: CSV export
Goal: Add `report export --csv <path>`, which writes the monthly totals as CSV.
Suite: python -m unittest discover -s tests
Spec: ./spec.md

## T1: Format totals as CSV rows
Files: src/report/csv_rows.py, tests/test_csv_rows.py
Needs: none
Covers: AC1
Produces: to_csv_rows(totals: list[Total]) -> list[list[str]] in src/report/csv_rows.py
Run: python -m unittest tests.test_csv_rows
Do: Write tests/test_csv_rows.py first:
- to_csv_rows([Total("2026-01", Decimal("1234.5"))]) == [["month", "total"], ["2026-01", "1234.50"]]
- to_csv_rows([]) == [["month", "total"]]
- a total of Decimal("-3") gives "-3.00"
Then the function. Total is the existing dataclass in src/report/model.py; leave that file alone.

## T2: Write a file in one step
Files: src/report/atomic.py, tests/test_atomic.py
Needs: none
Covers: AC2
Produces: write_atomic(path: Path, text: str) -> None in src/report/atomic.py
Run: python -m unittest tests.test_atomic
Do: Write tests/test_atomic.py first:
- writing "a\n" to a new file leaves exactly "a\n"
- writing over an existing file replaces it
- a path whose folder is missing raises FileNotFoundError and creates nothing
Write to a temporary file in the same folder, then os.replace it onto path.

## T3: The export command
Files: src/report/cli.py, tests/test_cli_export.py
Needs: T1, T2
Covers: AC3
Consumes: to_csv_rows(totals: list[Total]) -> list[list[str]] in src/report/csv_rows.py, write_atomic(path: Path, text: str) -> None in src/report/atomic.py
Run: python -m unittest tests.test_cli_export
Effort: high
Do: Write tests/test_cli_export.py first, with load_totals patched to return two months:
- main(["export", "--csv", str(out)]) returns 0, and out reads "month,total\r\n" followed by one line per month
- with out in a missing folder it returns 2, prints "cannot write <out>" to stderr and creates no file
Then add the export subcommand to the argparse parser in main(argv: list[str]) -> int. Write the rows with csv.writer into a string, then call write_atomic.
```

The three are built in this order. T1 and T2 share no file and no Need, so T2 is still built when T1 fails; T3 needs both. T3's Consumes repeats the Produces lines word for word, so its implementer calls the helpers by their exact names. Each failure case in `spec.md` became an assertion in the task that owns the code.

## The same T3, written weakly

```markdown
## T3: Export command
Files: src/report/cli.py
Needs: T1, T2
Run: python -m unittest discover -s tests
Do: Add a --csv option that exports the report. Handle errors and add tests.
```

- **Files** has no test file, so the implementer cannot write one inside its own files.
- **Run** is the whole suite, which already passes, so any edit to `cli.py` gets through the gate.
- **Do** decides nothing: not the header, the decimals, the exit codes or which errors.
- **No Consumes**, so the implementer guesses the helper names and may write its own copies.
