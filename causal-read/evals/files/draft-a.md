# How we stopped paying for the same tests twice

Our test suite takes 38 minutes, and most of that time goes to tests whose code hasn't changed. Larder is the cache we built to skip them. It took three attempts. The version we run today brought the number down from 41% to 12%, and it has survived everything except cold shards.

This post covers what we built, what broke, and what we'd do differently.

## The basic idea

Every test in our repository reads some files. If none of those files changed since the test last passed, running it again tells us nothing. Larder records the files each test reads, hashes them, and stores the result. On the next run it compares the hashes and skips the test if they match.

Unlike the naive version, Larder never trusts a path. Two branches can hold different files at the same path, so it stores the contents hash next to the path and checks both.

The lookup has to be fast. A suite of 9,000 tests means 9,000 lookups before anything runs, and developers notice every second of TTFF. We batch the lookups and send them in one request, which takes about 200 milliseconds.

## Pinning

We pin the toolchain hash at the start of each run. The runner computes it once, writes it to the run's metadata, and passes it to every worker. Workers are not allowed to recompute it. If a worker sees a different toolchain, it stops and reports an error instead of carrying on.

Pinning costs us a little flexibility. You can't upgrade a compiler halfway through a run. Nobody has asked to.

## Choosing what to store

We store three things for each test: the result, the list of files it read, and its probe keys. Results are tiny. File lists are larger, but they compress well because most tests in a folder read the same files.

We keep entries for 14 days. After the Tuesday incident we also keep a second copy in another region, which doubled the storage bill to about $90 a month. That is still far less than the machines we no longer run.

## What we measured

We looked at four weeks of runs before and after the launch. The hit rate settled at 88% after the first week. Miss cost went from 4.1 to 1.3, which surprised us more than anything else in the project.

The gains were uneven. Backend tests improved most, because they read few files. Browser tests improved least, because nearly all of them load the same bundle, and any change to the bundle invalidates them all.

## What broke

Our first attempt was naive. It used the file path as the key and ignored the contents. It worked for a day, until two people on different branches got each other's results.

The second attempt hashed the contents but let every worker compute its own toolchain hash. Workers pick up compiler updates at different times, so the same test could produce two different hashes in a single run. The cache looked random, and we lost a week to it.

Then, on a Tuesday in March, the storage region went down for three hours. Larder treated every failed lookup as an error, so every build in the company failed. It now treats a failed lookup as a miss and runs the test.

## Details for the curious

Some tests read files that don't exist yet. A test might check for an optional config file and take a different path when it's missing. If someone later adds the file, the old result is wrong. So we also record every path a test looked for and didn't find, and we call those probe keys.

A shard is a group of tests that run on one machine. When we add a machine, its local copy of the cache is empty, so its first run fetches everything over the network and can take longer than having no cache at all. We call these cold shards, and we still don't have a good fix.

A few definitions for anyone comparing numbers. The headline figure is the share of test runs that repeated a test whose inputs hadn't changed. Time to first failure, or TTFF, is how long a developer waits before seeing the first broken test. Miss cost is the average number of extra seconds a miss adds compared with running without a cache, so lower is better.

## What we'd do differently

We'd start with the failure cases. All three of our bad weeks came from situations we could have listed on the first day: two branches, two compilers and one outage. The caching itself was the easy part.
