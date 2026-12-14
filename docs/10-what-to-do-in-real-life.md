# 10. What to do in real life

[Course index](README.md) · Previous: [09. Does page compression help?](09-page-compression.md) ·
Next: [11. What Ola's CommandLog already records](11-commandlog-basics.md)

## Goal

Turn the demo results into decisions for your own servers. After this lesson you can:

- decide which indexes are worth maintaining, and why;
- choose between doing nothing, reorganizing, and rebuilding;
- use fill factor and shrink the right way, which mostly means rarely and never;
- run a targeted rebuild with Ola Hallengren's `IndexOptimize`.

## What the demo showed

| | from disk | in memory | does the usual job see it? |
| --- | --- | --- | --- |
| pages **backwards** but close (`out_of_order`) | no cost | no cost | yes, and rebuilds it for nothing |
| pages **scattered** (`random_order`) | 14× the reads, 2× the time | some CPU | yes |
| pages **2/3 full** (`empty_space`) | +45% reads | +455 MB memory, always | **no** |
| **compression** | about half of everything | about half | n/a: fixes neither problem |

## Drawing: a better way to decide

```text
                         +----------------------------+
 an index -------------> | big enough to matter?      |-- no --> leave it
                         | (>= 1,000 pages, ~8 MB)    |
                         +----------------------------+
                                      | yes
                                      v
                         +----------------------------+
                         | page density low, and not  |-- yes --> REBUILD or REORGANIZE
                         | on purpose (fill factor)?  |           to get the space back
                         +----------------------------+
                                      | no
                                      v
                         +----------------------------+
                         | big scans in index order,  |
                         | often from disk?           |-- no --> leave it
                         | (user_scans, range_scans)  |          (seeks don't care about
                         +----------------------------+           page order)
                                      | yes
                                      v
                         +----------------------------+
                         | next pages far away?       |-- no --> leave it
                         | (distance, not percentage) |          (out_of_order case)
                         +----------------------------+
                                      | yes
                                      v
                                   REBUILD
```

Why **seeks don't care**: a seek for one row goes root → intermediate → leaf, one page
per level (lesson 01). It never follows the page chain, so it never notices where the next
page is. A short range scan follows the chain for a few pages, so it barely notices.
Scattering costs you in **big scans**.

## Rebuild or reorganize?

```text
 REBUILD: build a brand-new copy, then drop the old one

   old: [7## ][2## ][9## ][4## ][1## ] ...
   new:                                  [1###][2###][3###][4###] ...
        full (at the fill factor), in order, in one run of the file
        + statistics on the index are updated with a full scan
        - needs free space for the copy, and a lot of log
        - ONLINE = ON needs Enterprise (or Developer) Edition

 REORGANIZE: tidy up the pages the index already has, in place

   before: [3## ][1## ][2## ][4## ]
   after:  [1###][2###][3###][ free ]   rows compacted, pages swapped into order
        + always online, can be stopped at any time without losing work
        + little extra space
        - single-threaded, can be slow on big, messy indexes
        - can only use the pages it has: if those are scattered, it stays scattered-ish
        - doesn't update statistics
```

Both fix **density**. A rebuild fixes **scattering** better, because it writes into new
space in one go. Remember lesson 03: a parallel rebuild can scatter the new index into
interleaved pieces. For big indexes whose scan speed matters, consider `MAXDOP 1` and
`SORT_IN_TEMPDB = ON`, like the setup does. It's slower, but the result is one long run.

## Fill factor

- The default, 100 (or 0), is right for most indexes.
- Indexes on an **increasing key** (`IDENTITY`, `SEQUENCE`, a date the row was created)
  only grow at the end. A lower fill factor just wastes space there, forever.
- A lower fill factor *can* help an index with a **random key** that you rebuild often. It
  delays the page splits after each rebuild. But you're choosing to build an `empty_space`
  table: the space costs memory and reads from the first day. Lower it per index, with a
  reason, never for a whole server.

## Shrink

Don't shrink data files on a schedule, and don't turn on `AUTO_SHRINK`. Lesson 03 showed
what shrink does to page order. If you really need to give space back once (after
deleting half a database, for example), shrink once, then rebuild what matters, and accept
that the file grows a bit again.

## Statistics are often the real win

Many people notice "queries were faster after the index rebuild". Often the real reason is
that a rebuild also updates the **statistics** on that index, and the optimizer now makes
better plans. Updating statistics is far cheaper than rebuilding. Ola's `IndexOptimize`
can do that in the same run:

```sql
@UpdateStatistics = N'ALL',
@OnlyModifiedStatistics = N'Y'
```

## Try it: a targeted rebuild with IndexOptimize

`empty_space` is the table the usual job never fixes. Here we tell `IndexOptimize` to
rebuild **only that table**, whatever its fragmentation. We set all three fragmentation
groups to "rebuild" and pick the table with `@Indexes`. `@FillFactor = 100` makes the
rebuild fill the pages instead of keeping the table's FILLFACTOR of 64.

First with `@Execute = 'N'`, to see the command:

```sql
EXECUTE master.dbo.IndexOptimize
    @Databases = N'FragmentationDemo',
    @Indexes = N'FragmentationDemo.dbo.empty_space',
    @FragmentationLow = N'INDEX_REBUILD_ONLINE,INDEX_REBUILD_OFFLINE',
    @FragmentationMedium = N'INDEX_REBUILD_ONLINE,INDEX_REBUILD_OFFLINE',
    @FragmentationHigh = N'INDEX_REBUILD_ONLINE,INDEX_REBUILD_OFFLINE',
    @FillFactor = 100,
    @SortInTempdb = N'Y',
    @MaxDOP = 1,
    @LogToTable = N'Y',
    @Execute = N'N';
```

Then run it again with `@Execute = N'Y'`. This time it really rebuilds, and logs the
command to `master.dbo.CommandLog`. You'll look at that log row in lesson 11.

Afterwards, check the density again with the query from lesson 04.

> This changes the demo. To get the original `empty_space` back, run the setup script
> again.

## What you should see

The printed command is an `ALTER INDEX [empty_space_id] ON [FragmentationDemo].[dbo].[empty_space]
REBUILD WITH (SORT_IN_TEMPDB = ON, MAXDOP = 1, FILLFACTOR = 100, ...)`. The exact options
depend on your edition and Ola's version.

After the rebuild, `empty_space` should look like `clean`: about 130,600 pages, density
about 97%, and about 455 MB less disk space used in its file. The file itself doesn't get
smaller. Those pages are now free inside the file, and that's fine.

## Check yourself

1. An index is used only for single-row seeks. It's 90% fragmented with 95% density.
   What do you do?
2. An index on an `IDENTITY` column has FILLFACTOR 70. What does that cost, and what does it
   gain?
3. Why might "rebuild everything every night" make queries faster, even when
   fragmentation isn't the problem?

### Answers

1. Nothing. Seeks don't follow the page chain, and the pages are full. A rebuild costs CPU,
   log and I/O, and gives nothing back.
2. It costs about 30% more pages, so more disk, more memory and more reads, all the time.
   It gains nothing: new rows always go at the end, so there are no mid-page splits to
   prevent.
3. Because a rebuild also updates the statistics on the index with a full scan. Better
   statistics can mean better plans. You can get that much more cheaply with
   `UPDATE STATISTICS` alone.
