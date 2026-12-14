# CLAUDE.md

Guidance for Claude Code when working in this repository.

## Project

T-SQL demo scripts for a video on SQL Server index fragmentation:
https://www.youtube.com/watch?v=GRFTr1_AmFE

There is no application code, build or test suite. The repo contains:

- `frogman_lamentation_setup.sql`: drops and recreates the `FragmentationDemo` database
  (six tables, one filegroup/file each) from `StackOverflow2013.dbo.Comments`, and creates
  `dbo.scan_test`, `dbo.scan_report` and `dbo.memory_report`.
- `frogman_lamentation.sql`: the demo, in six commented parts, meant to be run section by
  section on camera.
- `docs/`: a 13-lesson course for junior DBAs (index in `docs/README.md`). Lessons 01–10
  explain the demo with ASCII drawings; 11–13 cover logging to Ola Hallengren's
  `master.dbo.CommandLog`. Every lesson has the same sections: Goal, Drawing(s),
  explanation, Try it, What you should see, Check yourself (with answers).
- `sql/index_analysis.sql`: `dbo.IndexAnalysis`, installed in `master`. It logs index
  facts (density, wasted MB, buffer pool MB, usage, page splits, optional next-page
  distance) to `dbo.CommandLog` with `CommandType = 'INDEX_ANALYSIS'`, in `ExtendedInfo`
  XML. Ola's own procedures must never be modified.
- `sql/commandlog_reports.sql`: reports that join `INDEX_ANALYSIS` rows to Ola's
  `ALTER_INDEX` rows.

When a lesson quotes demo numbers or SQL, it must match `frogman_lamentation.sql`. When
`ExtendedInfo` elements change in `dbo.IndexAnalysis`, update lesson 12 and the reports.

## Safety

- Both scripts are for test servers only. The setup drops `FragmentationDemo`; the demo
  runs `CHECKPOINT` / `DBCC DROPCLEANBUFFERS`, which affect the whole instance.
- Don't run either script through the SQL Server MCP tools without the user asking for it
  explicitly, and confirm the target environment first.

## Style

Keep the existing conventions when editing the SQL:

- Block comments (`/* ... */`) in short, plain sentences, wrapped at about 55 characters.
- Each demo part has a header comment with a rough duration, and an "In testing:" comment
  with the measured results afterward. Update those numbers if a change affects them.
- Lowercase snake_case for objects and columns (exception: `dbo.IndexAnalysis` and its
  `@Parameters` use PascalCase to match Ola Hallengren's procedures); uppercase keywords; one clause per line,
  with arguments indented beneath; named parameters on procedure calls; `GO` between
  batches.
- Keep the table descriptions in the header comments of both scripts and in `README.md`
  in sync.
