# Fragmentation: What The DMV Says vs. What It Costs

SQL Server demo scripts that compare what `sys.dm_db_index_physical_stats` reports as
fragmentation with what it actually costs in disk reads, CPU time and memory.

**Video:** [Watch the demo on YouTube](https://www.youtube.com/watch?v=GRFTr1_AmFE)

**Course:** [Fragmentation, Step by Step on dbaronald.nl](https://dbaronald.nl/fragmentation-step-by-step/)

## What's in here

The two demo scripts, `frogman_lamentation_setup.sql` and `frogman_lamentation.sql`, are by
[Erik Darling](https://erikdarling.com/) (Erik Darling Data), from his video above.

| File | Purpose |
| --- | --- |
| [frogman_lamentation_setup.sql](frogman_lamentation_setup.sql) | Builds the `FragmentationDemo` database, its tables and the helper procedures. Run once before the demo. |
| [frogman_lamentation.sql](frogman_lamentation.sql) | The demo itself, in six parts (about 10–15 minutes). Run it section by section. |

The setup copies the same 3 million rows from `StackOverflow2013.dbo.Comments` into six
tables. Only the page layout differs:

| Table | Pages full? | Pages in order? |
| --- | --- | --- |
| `clean` | yes | yes |
| `empty_space` | about 67% | yes |
| `out_of_order` | yes | no, backwards |
| `random_order` | about 67% | no, all over |
| `clean_page` | yes | yes (PAGE compressed) |
| `random_order_page` | about 68% | no (PAGE compressed) |

Each table sits in its own filegroup with a single file, so `sys.dm_io_virtual_file_stats`
can measure each table's reads in isolation.

Helper procedures created by the setup:

- `dbo.scan_test` scans one table and records elapsed time, CPU, reads and read sizes.
- `dbo.scan_report` shows the recorded measurements side by side.
- `dbo.memory_report` shows how much buffer pool each table uses.

## Course for junior DBAs

[docs/](docs/README.md) walks through the demo step by step, with drawings, in 13 lessons:
from pages and B-trees, through every part of the demo, to logging better index
information to Ola Hallengren's `dbo.CommandLog`. You can also read it as a series of posts on
[dbaronald.nl](https://dbaronald.nl/fragmentation-step-by-step/).

| File | Purpose |
| --- | --- |
| [docs/README.md](docs/README.md) | Course index and glossary |
| [sql/index_analysis.sql](sql/index_analysis.sql) | `dbo.IndexAnalysis`: logs page density, wasted MB, memory use, usage and (optionally) next-page distance per index to `master.dbo.CommandLog` |
| [sql/commandlog_reports.sql](sql/commandlog_reports.sql) | Reports that combine those rows with IndexOptimize's `ALTER_INDEX` rows: blind spots, before/after, rebuilds that didn't help |

## Requirements

- SQL Server 2016 SP1 or later (the scripts use `CREATE OR ALTER`).
- The `StackOverflow2013` sample database on the same instance.
- About 12 GB of free disk space in the instance's default data path.
- A **test server**. The demo runs `CHECKPOINT` and `DBCC DROPCLEANBUFFERS`, which empty
  the buffer pool for the whole instance, and the setup drops and recreates
  `FragmentationDemo`.

## Running it

1. Run `frogman_lamentation_setup.sql` in full. It takes a few minutes, mostly for the
   random inserts and the shrink.
2. Open `frogman_lamentation.sql` and run it one part at a time:
   1. What the DMV says
   2. What it costs from disk (cold scans)
   3. Why: distance to the next page
   4. Allocation order scans (`TABLOCK`)
   5. What it costs in memory (warm scans)
   6. Does page compression help?

The comments in the demo script include the numbers from the original test runs. Your
numbers will differ with your hardware; read counts and sizes are more stable than
elapsed time.

## Takeaways

- The logical fragmentation percentage didn't predict cost. Backwards pages cost nothing;
  scattered pages cost time, mostly when read from disk in index order.
- Empty space on pages (low page density) costs memory and disk all the time, and the
  number most maintenance jobs check doesn't see it.
- Compression shrinks both problems but fixes neither.

## Credits

- The demo scripts (`frogman_lamentation_setup.sql` and `frogman_lamentation.sql`) and the
  video are by [Erik Darling Data](https://erikdarling.com/). The course
  and the logging procedure build on that work.
- [Paul Randal](https://www.sqlskills.com/blogs/paul/) wrote the 5% and 30% fragmentation
  thresholds that most maintenance jobs, including Ola Hallengren's defaults, still use.
  He has said himself that they were meant as a starting point, not a rule.
- Jeff Moden questioned whether that kind of routine index maintenance helps at all, and
  showed that it can make things worse.

## License

[MIT](LICENSE)
