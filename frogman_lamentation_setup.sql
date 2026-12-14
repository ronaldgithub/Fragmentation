/*
Fragmentation Demos: Setup

Run this whole file before you start. It takes a few
minutes, mostly for the random inserts and the shrink.

It builds a database called FragmentationDemo with the
same 3 million rows from StackOverflow2013.dbo.Comments
in six tables. The rows are the same in every table.
Only the way the pages are laid out is different:

  table               pages full?   pages in order?
  ------------------  ------------  -----------------
  clean               yes           yes
  empty_space         about 67%     yes
  out_of_order        yes           no, backwards
  random_order        about 67%     no, all over
  clean_page          yes           yes   (PAGE compressed)
  random_order_page   about 68%     no    (PAGE compressed)

Each table gets its own filegroup with one file in it.
That's so sys.dm_io_virtual_file_stats can tell us
exactly how many reads each table did, and how big
they were, without anything else mixed in.

It also creates three procedures the demos use:
  * dbo.scan_test: scans one table and measures it
  * dbo.scan_report: shows the measurements side by side
  * dbo.memory_report: shows how much buffer pool each
    table is using

Needs about 12GB of free disk space.

*/

USE master;
SET NOCOUNT ON;
GO

IF DB_ID(N'FragmentationDemo') IS NOT NULL
BEGIN
    ALTER DATABASE
        FragmentationDemo
    SET
        SINGLE_USER
    WITH
        ROLLBACK IMMEDIATE;

    DROP DATABASE FragmentationDemo;
END;
GO

/*One filegroup and one file per table*/
DECLARE
    @path nvarchar(260) =
        CONVERT(nvarchar(260), SERVERPROPERTY('InstanceDefaultDataPath')),
    @sql nvarchar(max) = N'';

SELECT
    @sql = N'
CREATE DATABASE
    FragmentationDemo
ON PRIMARY
    (NAME = N''FragmentationDemo'', FILENAME = N''' + @path + N'FragmentationDemo.mdf'', SIZE = 1536MB, FILEGROWTH = 256MB),
FILEGROUP clean
    (NAME = N''clean'', FILENAME = N''' + @path + N'FragmentationDemo_clean.ndf'', SIZE = 64MB, FILEGROWTH = 256MB),
FILEGROUP empty_space
    (NAME = N''empty_space'', FILENAME = N''' + @path + N'FragmentationDemo_empty_space.ndf'', SIZE = 64MB, FILEGROWTH = 256MB),
FILEGROUP out_of_order
    (NAME = N''out_of_order'', FILENAME = N''' + @path + N'FragmentationDemo_out_of_order.ndf'', SIZE = 64MB, FILEGROWTH = 256MB),
FILEGROUP random_order
    (NAME = N''random_order'', FILENAME = N''' + @path + N'FragmentationDemo_random_order.ndf'', SIZE = 64MB, FILEGROWTH = 256MB),
FILEGROUP clean_page
    (NAME = N''clean_page'', FILENAME = N''' + @path + N'FragmentationDemo_clean_page.ndf'', SIZE = 64MB, FILEGROWTH = 256MB),
FILEGROUP random_order_page
    (NAME = N''random_order_page'', FILENAME = N''' + @path + N'FragmentationDemo_random_order_page.ndf'', SIZE = 64MB, FILEGROWTH = 256MB)
LOG ON
    (NAME = N''FragmentationDemo_log'', FILENAME = N''' + @path + N'FragmentationDemo_log.ldf'', SIZE = 4096MB, FILEGROWTH = 1024MB);';

EXECUTE sys.sp_executesql
    @sql;
GO

ALTER DATABASE
    FragmentationDemo
SET
    RECOVERY SIMPLE;
GO

USE FragmentationDemo;
GO


/*
The source rows: the first 3 million comments,
renumbered 1 to 3,000,000 so there are no gaps.

*/
CREATE TABLE
    dbo.comments_source
(
    id integer NOT NULL,
    post_id integer NOT NULL,
    user_id integer NULL,
    score integer NULL,
    creation_date datetime NOT NULL,
    text nvarchar(700) NOT NULL,
    CONSTRAINT comments_source_id
        PRIMARY KEY CLUSTERED (id)
);

INSERT INTO
    dbo.comments_source
WITH
    (TABLOCK)
(
    id,
    post_id,
    user_id,
    score,
    creation_date,
    text
)
SELECT TOP (3000000)
    id =
        ROW_NUMBER() OVER
        (
            ORDER BY
                c.Id
        ),
    post_id = c.PostId,
    user_id = c.UserId,
    score = c.Score,
    creation_date = c.CreationDate,
    text = c.Text
FROM StackOverflow2013.dbo.Comments AS c
ORDER BY
    c.Id;
GO


/*
The six tables. Same columns, same clustered primary
key, different filegroups. The two _page tables are
PAGE compressed.

*/
CREATE TABLE
    dbo.clean
(
    id integer NOT NULL,
    post_id integer NOT NULL,
    user_id integer NULL,
    score integer NULL,
    creation_date datetime NOT NULL,
    text nvarchar(700) NOT NULL,
    CONSTRAINT clean_id
        PRIMARY KEY CLUSTERED (id)
) ON clean;

CREATE TABLE
    dbo.empty_space
(
    id integer NOT NULL,
    post_id integer NOT NULL,
    user_id integer NULL,
    score integer NULL,
    creation_date datetime NOT NULL,
    text nvarchar(700) NOT NULL,
    CONSTRAINT empty_space_id
        PRIMARY KEY CLUSTERED (id)
) ON empty_space;

CREATE TABLE
    dbo.out_of_order
(
    id integer NOT NULL,
    post_id integer NOT NULL,
    user_id integer NULL,
    score integer NULL,
    creation_date datetime NOT NULL,
    text nvarchar(700) NOT NULL,
    CONSTRAINT out_of_order_id
        PRIMARY KEY CLUSTERED (id)
) ON out_of_order;

CREATE TABLE
    dbo.random_order
(
    id integer NOT NULL,
    post_id integer NOT NULL,
    user_id integer NULL,
    score integer NULL,
    creation_date datetime NOT NULL,
    text nvarchar(700) NOT NULL,
    CONSTRAINT random_order_id
        PRIMARY KEY CLUSTERED (id)
) ON random_order;

CREATE TABLE
    dbo.clean_page
(
    id integer NOT NULL,
    post_id integer NOT NULL,
    user_id integer NULL,
    score integer NULL,
    creation_date datetime NOT NULL,
    text nvarchar(700) NOT NULL,
    CONSTRAINT clean_page_id
        PRIMARY KEY CLUSTERED (id)
        WITH (DATA_COMPRESSION = PAGE)
) ON clean_page;

CREATE TABLE
    dbo.random_order_page
(
    id integer NOT NULL,
    post_id integer NOT NULL,
    user_id integer NULL,
    score integer NULL,
    creation_date datetime NOT NULL,
    text nvarchar(700) NOT NULL,
    CONSTRAINT random_order_page_id
        PRIMARY KEY CLUSTERED (id)
        WITH (DATA_COMPRESSION = PAGE)
) ON random_order_page;
GO


/*
clean: one sorted insert into an empty table.
Every page fills up, and the pages are allocated
in key order as they fill.

*/
INSERT INTO
    dbo.clean
WITH
    (TABLOCK)
(
    id,
    post_id,
    user_id,
    score,
    creation_date,
    text
)
SELECT
    cs.id,
    cs.post_id,
    cs.user_id,
    cs.score,
    cs.creation_date,
    cs.text
FROM dbo.comments_source AS cs
ORDER BY
    cs.id;
GO

/*
clean_page: the same, then a rebuild to apply PAGE
compression to the whole thing.

*/
INSERT INTO
    dbo.clean_page
WITH
    (TABLOCK)
(
    id,
    post_id,
    user_id,
    score,
    creation_date,
    text
)
SELECT
    cs.id,
    cs.post_id,
    cs.user_id,
    cs.score,
    cs.creation_date,
    cs.text
FROM dbo.comments_source AS cs
ORDER BY
    cs.id;

ALTER INDEX
    clean_page_id
ON dbo.clean_page
REBUILD
WITH
    (DATA_COMPRESSION = PAGE, SORT_IN_TEMPDB = ON, MAXDOP = 1);
GO


/*
random_order and random_order_page: 3,000 inserts of
about 1,000 rows each. Each insert gets a random set
of ids from across the whole table, so most rows land
on a page that's already full, and the page splits.

This is what a GUID key, or any key that doesn't
arrive in order, does to an index over time.

*/
CREATE TABLE
    #batches
(
    batch_id integer NOT NULL,
    id integer NOT NULL
);

INSERT INTO
    #batches
WITH
    (TABLOCK)
(
    batch_id,
    id
)
SELECT
    batch_id = ABS(CHECKSUM(NEWID())) % 3000,
    id = cs.id
FROM dbo.comments_source AS cs;

CREATE CLUSTERED INDEX
    b
ON #batches
    (batch_id, id);

DECLARE
    @batch_id integer = 0;

WHILE @batch_id < 3000
BEGIN
    INSERT INTO
        dbo.random_order
    (
        id,
        post_id,
        user_id,
        score,
        creation_date,
        text
    )
    SELECT
        cs.id,
        cs.post_id,
        cs.user_id,
        cs.score,
        cs.creation_date,
        cs.text
    FROM #batches AS b
    JOIN dbo.comments_source AS cs
      ON cs.id = b.id
    WHERE b.batch_id = @batch_id;

    INSERT INTO
        dbo.random_order_page
    (
        id,
        post_id,
        user_id,
        score,
        creation_date,
        text
    )
    SELECT
        cs.id,
        cs.post_id,
        cs.user_id,
        cs.score,
        cs.creation_date,
        cs.text
    FROM #batches AS b
    JOIN dbo.comments_source AS cs
      ON cs.id = b.id
    WHERE b.batch_id = @batch_id;

    SELECT
        @batch_id += 1;
END;
GO


/*
empty_space: a sorted insert, then a rebuild with
FILLFACTOR 64. The pages stay in perfect order, but
each one ends up about 67% full. That's where
random_order ended up, so these two tables have about
the same number of pages, and differ only in where
those pages are.

MAXDOP 1 and SORT_IN_TEMPDB keep the new pages in one
long run. In testing, a parallel rebuild left the index
in about 7,700 separate chunks of the file, and the
DMV still called it 0% fragmented. Each thread builds
its own piece of the index, and the pieces take turns
getting space in the file.

*/
INSERT INTO
    dbo.empty_space
WITH
    (TABLOCK)
(
    id,
    post_id,
    user_id,
    score,
    creation_date,
    text
)
SELECT
    cs.id,
    cs.post_id,
    cs.user_id,
    cs.score,
    cs.creation_date,
    cs.text
FROM dbo.comments_source AS cs
ORDER BY
    cs.id;

ALTER INDEX
    empty_space_id
ON dbo.empty_space
REBUILD
WITH
    (FILLFACTOR = 64, SORT_IN_TEMPDB = ON, MAXDOP = 1);
GO


/*
out_of_order: the classic way to wreck an index.

First, a spacer table takes up the front of the file.
Then out_of_order loads, sorted, right behind it, so
its pages are full and in order. Then the spacer goes
away, and we shrink the file.

Shrink moves pages from the end of the file into the
free space at the front, one page at a time, last page
first. The pages stay full. They're just in exactly
backwards order now.

*/
CREATE TABLE
    dbo.spacer
(
    id integer NOT NULL,
    filler char(8000) NOT NULL,
    CONSTRAINT spacer_id
        PRIMARY KEY CLUSTERED (id)
) ON out_of_order;

INSERT INTO
    dbo.spacer
WITH
    (TABLOCK)
(
    id,
    filler
)
SELECT TOP (140000)
    cs.id,
    filler = 'x'
FROM dbo.comments_source AS cs
ORDER BY
    cs.id;

INSERT INTO
    dbo.out_of_order
WITH
    (TABLOCK)
(
    id,
    post_id,
    user_id,
    score,
    creation_date,
    text
)
SELECT
    cs.id,
    cs.post_id,
    cs.user_id,
    cs.score,
    cs.creation_date,
    cs.text
FROM dbo.comments_source AS cs
ORDER BY
    cs.id;

DROP TABLE dbo.spacer;

DBCC SHRINKFILE (out_of_order, 1) WITH NO_INFOMSGS;
GO


/*
Statistics on post_id

The demo scans filter on post_id. Without statistics
on it, the first scan of each table stops to create
them, and those reads get counted in the first
measurement.

*/
CREATE STATISTICS post_id ON dbo.clean (post_id);
CREATE STATISTICS post_id ON dbo.out_of_order (post_id);
CREATE STATISTICS post_id ON dbo.empty_space (post_id);
CREATE STATISTICS post_id ON dbo.random_order (post_id);
CREATE STATISTICS post_id ON dbo.clean_page (post_id);
CREATE STATISTICS post_id ON dbo.random_order_page (post_id);
GO


/*
Where the measurements go

*/
CREATE TABLE
    dbo.scan_results
(
    run_id integer IDENTITY NOT NULL,
    run_label varchar(30) NOT NULL,
    table_name sysname NOT NULL,
    scan_type varchar(20) NOT NULL,
    elapsed_ms bigint NOT NULL,
    cpu_ms bigint NOT NULL,
    logical_reads bigint NOT NULL,
    reads_from_disk bigint NOT NULL,
    mb_from_disk decimal(19,1) NOT NULL,
    avg_kb_per_read decimal(19,1) NULL,
    read_stall_ms bigint NOT NULL,
    io_wait_ms bigint NOT NULL,
    CONSTRAINT scan_results_run_id
        PRIMARY KEY CLUSTERED (run_id)
);
GO


/*
dbo.scan_test

Scans one table at MAXDOP 1 and records:
  * elapsed_ms and cpu_ms, from sys.dm_exec_requests
  * logical_reads: pages the scan touched in memory
  * reads_from_disk: read operations against the
    table's file, from sys.dm_io_virtual_file_stats
  * mb_from_disk and avg_kb_per_read: how much it read,
    and how big each read was on average
  * read_stall_ms: total time those reads spent
    waiting on storage. Read-ahead runs many reads at
    once, so this can add up to more than elapsed_ms
  * io_wait_ms: how long the query itself waited for
    reads (PAGEIOLATCH waits), from
    sys.dm_exec_session_wait_stats. When read-ahead
    keeps up, this stays small even when
    read_stall_ms is huge

The WHERE clause is always true. It's there so the
scan has to read a column from every row, which
matters for the PAGE compressed tables, because those
rows have to be decompressed to be read.

@tablock = 1 adds a TABLOCK hint. That lets SQL Server
scan the table in allocation order, which ignores the
page links altogether, instead of index order.

*/
CREATE OR ALTER PROCEDURE
    dbo.scan_test
(
    @table_name sysname, /*a table in this database, like N'dbo.clean'*/
    @run_label varchar(30), /*what to call this run in the results*/
    @tablock bit = 0 /*1 = allocation order scan*/
)
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    DECLARE
        @file_id integer,
        @sql nvarchar(max) = N'',
        @c bigint,
        @start datetime2(7),
        @cpu_ms bigint,
        @logical_reads bigint,
        @reads bigint,
        @bytes bigint,
        @stall_ms bigint,
        @io_wait_ms bigint;

    SELECT
        @file_id = df.file_id
    FROM sys.indexes AS i
    JOIN sys.database_files AS df
      ON df.data_space_id = i.data_space_id
    WHERE i.object_id = OBJECT_ID(@table_name)
    AND   i.index_id = 1;

    IF @file_id IS NULL
    BEGIN
        RAISERROR('%s is not one of the demo tables.', 11, 1, @table_name) WITH NOWAIT;
        RETURN;
    END;

    SELECT
        @reads = vfs.num_of_reads,
        @bytes = vfs.num_of_bytes_read,
        @stall_ms = vfs.io_stall_read_ms
    FROM sys.dm_io_virtual_file_stats(DB_ID(), @file_id) AS vfs;

    SELECT
        @io_wait_ms = ISNULL(SUM(dews.wait_time_ms), 0)
    FROM sys.dm_exec_session_wait_stats AS dews
    WHERE dews.session_id = @@SPID
    AND   dews.wait_type LIKE N'PAGEIOLATCH%';

    SELECT
        @cpu_ms = der.cpu_time,
        @logical_reads = der.logical_reads,
        @start = SYSDATETIME()
    FROM sys.dm_exec_requests AS der
    WHERE der.session_id = @@SPID;

    SELECT
        @sql = N'
SELECT
    @c = COUNT_BIG(*)
FROM ' + QUOTENAME(PARSENAME(@table_name, 2)) + N'.' + QUOTENAME(PARSENAME(@table_name, 1)) + N' AS t' +
        CASE
            WHEN @tablock = 1
            THEN N'
    WITH (TABLOCK)'
            ELSE N''
        END + N'
WHERE t.post_id > 0
OPTION(MAXDOP 1, USE HINT(''DISALLOW_BATCH_MODE''));';

    EXECUTE sys.sp_executesql
        @sql,
        N'@c bigint OUTPUT',
        @c OUTPUT;

    INSERT INTO
        dbo.scan_results
    (
        run_label,
        table_name,
        scan_type,
        elapsed_ms,
        cpu_ms,
        logical_reads,
        reads_from_disk,
        mb_from_disk,
        avg_kb_per_read,
        read_stall_ms,
        io_wait_ms
    )
    SELECT
        run_label = @run_label,
        table_name = PARSENAME(@table_name, 1),
        scan_type =
            CASE
                WHEN @tablock = 1
                THEN 'allocation order'
                ELSE 'index order'
            END,
        elapsed_ms = DATEDIFF(MILLISECOND, @start, SYSDATETIME()),
        cpu_ms = der.cpu_time - @cpu_ms,
        logical_reads = der.logical_reads - @logical_reads,
        reads_from_disk = vfs.num_of_reads - @reads,
        mb_from_disk = (vfs.num_of_bytes_read - @bytes) / 1048576.0,
        avg_kb_per_read =
            (vfs.num_of_bytes_read - @bytes) / 1024.0 /
            NULLIF(vfs.num_of_reads - @reads, 0),
        read_stall_ms = vfs.io_stall_read_ms - @stall_ms,
        io_wait_ms =
            ISNULL
            (
                (
                    SELECT
                        SUM(dews.wait_time_ms)
                    FROM sys.dm_exec_session_wait_stats AS dews
                    WHERE dews.session_id = @@SPID
                    AND   dews.wait_type LIKE N'PAGEIOLATCH%'
                ),
                0
            ) - @io_wait_ms
    FROM sys.dm_exec_requests AS der
    CROSS JOIN sys.dm_io_virtual_file_stats(DB_ID(), @file_id) AS vfs
    WHERE der.session_id = @@SPID;
END;
GO


/*
dbo.scan_report

Shows every run since the last report, then clears
them out so the next report starts fresh.

*/
CREATE OR ALTER PROCEDURE
    dbo.scan_report
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    SELECT
        sr.run_label,
        sr.table_name,
        sr.scan_type,
        elapsed_ms = FORMAT(sr.elapsed_ms, 'N0'),
        cpu_ms = FORMAT(sr.cpu_ms, 'N0'),
        logical_reads = FORMAT(sr.logical_reads, 'N0'),
        reads_from_disk = FORMAT(sr.reads_from_disk, 'N0'),
        mb_from_disk = FORMAT(sr.mb_from_disk, 'N1'),
        avg_kb_per_read = FORMAT(sr.avg_kb_per_read, 'N1'),
        read_stall_ms = FORMAT(sr.read_stall_ms, 'N0'),
        io_wait_ms = FORMAT(sr.io_wait_ms, 'N0')
    FROM dbo.scan_results AS sr
    ORDER BY
        sr.run_id;

    TRUNCATE TABLE dbo.scan_results;
END;
GO


/*
dbo.memory_report

How much of each demo table is in the buffer pool
right now.

*/
CREATE OR ALTER PROCEDURE
    dbo.memory_report
AS
BEGIN
    SET NOCOUNT, XACT_ABORT ON;

    SELECT
        table_name = o.name,
        pages_in_memory = FORMAT(COUNT_BIG(*), 'N0'),
        mb_in_memory = FORMAT(COUNT_BIG(*) / 128.0, 'N1'),
        avg_bytes_free_per_page = FORMAT(AVG(CONVERT(bigint, bd.free_space_in_bytes)), 'N0')
    FROM sys.dm_os_buffer_descriptors AS bd
    JOIN sys.allocation_units AS au
      ON au.allocation_unit_id = bd.allocation_unit_id
    JOIN sys.partitions AS p
      ON p.hobt_id = au.container_id
    JOIN sys.objects AS o
      ON o.object_id = p.object_id
    WHERE bd.database_id = DB_ID()
    AND   o.name IN
          (
              N'clean',
              N'empty_space',
              N'out_of_order',
              N'random_order',
              N'clean_page',
              N'random_order_page'
          )
    GROUP BY
        o.name
    ORDER BY
        COUNT_BIG(*);
END;
GO


/*Quick check that everything loaded*/
SELECT
    table_name = o.name,
    rows_ = FORMAT(SUM(ps.row_count), 'N0'),
    pages = FORMAT(SUM(ps.used_page_count), 'N0')
FROM sys.dm_db_partition_stats AS ps
JOIN sys.objects AS o
  ON o.object_id = ps.object_id
WHERE o.is_ms_shipped = 0
GROUP BY
    o.name
ORDER BY
    o.name;
GO
