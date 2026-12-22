# How we stopped paying for the same tests twice

Our test suite used to take 38 minutes, and most of that went to tests whose code hadn't changed. We built a cache called Larder to skip them, and the suite now takes 14 minutes. The caching was easy. Getting it to fail safely took three attempts.

## The basic idea

Every test in our repository reads some files. If none of those files changed since the test last passed, running it again tells us nothing. Larder records the files each test reads and stores a hash of their contents, which is a short fingerprint that changes whenever the file does. On the next run it compares the fingerprints and skips the test if they all match.

This only works for tests whose result depends on files alone. We mark the few that use the network or the clock, and those always run.

## First attempt: two branches

Our first version identified files by path and ignored their contents. It worked for a day. Then two people on different branches got each other's results, because both branches had a file at the same path with different code in it.

We fixed this by comparing contents as well as paths.

## Second attempt: two compilers

A test's result also depends on the compiler that built it, so we added the compiler version to the fingerprint. Each machine worked out its own version. But our machines pick up compiler updates at different times, so in a single run the same test could get two different fingerprints. Tests that should have been skipped ran again, apparently at random, and we lost a week finding out why.

Now one machine reads the compiler version at the start of a run and sends it to the others.

## Third attempt: one outage

One Tuesday in March, the storage service that holds the cache went down for three hours. Larder treated a failed lookup as an error, so every build in the company failed.

It now treats a failed lookup the same way as a missing result: it runs the test. An outage makes builds slow again, but it no longer stops them.

## What we measured

We compared the four weeks before launch with the four weeks after. Before, every test ran every time. After, Larder skipped 88 of every 100 tests.

Backend tests gained the most, because each one reads only a few files. Browser tests gained the least. Nearly all of them load the same bundle of front-end code, so any change to that code means running all of them.

## What we'd do differently

We'd start by listing the ways it could go wrong. Two branches, two compilers and one outage were all things we could have written down on the first day.
