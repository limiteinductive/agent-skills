"""Differential fixtures from https://github.com/open-spaced-repetition/fsrs-rs
at e87d94777b730b0ea5b1100ddedbc57012d66564 (7.0.0, rustc 1.96.0).

To regenerate in a clean checkout of that revision, save the Rust below as
src/bin/parity.rs and run `cargo run --locked --quiet --bin parity`.
Replace the contents of CASES with stdout. Normal tests run offline.

use fsrs::{FSRS, MemoryState};

fn main() {
    let model = FSRS::default();
    for (prior, days, target) in [
        (None, 0., 0.90),
        (Some((3.9221, 3.13768, 3.5307243)), 0., 0.95),
        (Some((0.1104, 0.08832, 6.1686)), 1. / 144., 0.90),
        (Some((25., 2., 8.)), 12.5, 0.80),
        (Some((1000., 5000., 1.)), 3650., 0.90),
        (Some((36500., 36500., 1.)), 36500., 0.70),
        (Some((0.0001, 0.0001, 10.)), 0., 0.97),
        (Some((2., 1., 10.)), 1., 0.9999),
    ] {
        let state = prior.map(|(stability, stability_fast, difficulty)|
            MemoryState { stability, stability_fast, difficulty });
        let r = state.map(|s| model.current_retrievability(s, days));
        let next = model.next_states_with_elapsed_days(state, target, days).unwrap();
        println!("    ({}, {days:?}, {target:?}, {}, [",
            prior.map_or("None".into(), |p| format!("{p:?}")),
            r.map_or("None".into(), |v| format!("{v:?}")));
        for item in [next.again, next.hard, next.good, next.easy] {
            let m = item.memory;
            println!("        {:?},", (m.stability, m.stability_fast, m.difficulty, item.interval));
        }
        println!("    ]),");
    }
}
"""

import math
import unittest
from datetime import datetime, timedelta, timezone

import study


# Prior (slow, fast, difficulty), elapsed days, target, recall before review,
# then (slow, fast, difficulty, raw interval days) for Again, Hard, Good, Easy.
CASES = [
    (None, 0.0, 0.9, None, [
        (0.1104, 0.08832, 6.1686, 3.8275626e-5),
        (2.2395, 1.7916001, 5.261278, 0.5974598),
        (3.9221, 3.13768, 3.5307243, 4.7777247),
        (11.7841, 9.427279, 1.0, 53.869392),
    ]),
    ((3.9221, 3.13768, 3.5307243), 0.0, 0.95, 0.99999, [
        (1.124891, 0.062636375, 9.260039, 2.2252194e-5),
        (3.9225185, 3.13768, 6.1169777, 0.03570352),
        (3.9227545, 3.13768, 3.4977171, 0.3004606),
        (3.9227545, 3.13768, 1.0, 1.6407113),
    ]),
    ((0.1104, 0.08832, 6.1686), 0.0069444445, 0.9, 0.7094977, [
        (0.057700574, 0.011571289, 8.620674, 2.472025e-6),
        (0.3828638, 12.319369, 7.66046, 0.013166544),
        (0.53625774, 19.937477, 6.109214, 0.049599245),
        (0.53625774, 21.662369, 4.557968, 0.09386762),
    ]),
    ((25.0, 2.0, 8.0), 12.5, 0.8, 0.9115936, [
        (4.5748544, 0.2192656, 9.560584, 4.523904),
        (35.077263, 46.04597, 8.732054, 147.42021),
        (40.75064, 73.479996, 7.9223, 222.75502),
        (40.75064, 79.691605, 7.112546, 277.81305),
    ]),
    ((1000.0, 5000.0, 1.0), 3650.0, 0.9, 0.9300178, [
        (46.17045, 2.1514888, 8.49885, 32.927948),
        (2049.9106, 6432.859, 4.6361933, 5956.5767),
        (2640.998, 7325.3145, 1.0, 18167.01),
        (2640.998, 7527.385, 1.0, 18167.443),
    ]),
    ((36500.0, 36500.0, 1.0), 36500.0, 0.7, 0.9737805, [
        (390.83224, 3.0224657, 8.817782, 12130.933),
        (36500.0, 36500.0, 4.6361933, 36500.0),
        (36500.0, 36500.0, 1.0, 36500.0),
        (36500.0, 36500.0, 1.0, 36500.0),
    ]),
    ((0.0001, 0.0001, 10.0), 0.0, 0.97, 0.99999, [
        (0.0001, 0.0001, 9.9023, 1.7815958e-9),
        (0.00010000143, 0.0001, 9.9023, 1.7815958e-9),
        (0.000100002224, 0.0001, 9.9023, 1.7816029e-9),
        (0.000100002224, 0.0001, 9.9023, 1.7816029e-9),
    ]),
    ((2.0, 1.0, 10.0), 1.0, 0.9999, 0.78755456, [
        (0.7791306, 0.12122104, 9.9023, 0.0),
        (2.7056746, 10.136936, 9.9023, 0.0),
        (3.102961, 15.827875, 9.9023, 0.0),
        (3.102961, 17.116417, 9.9023, 0.0),
    ]),
]


class TestFsrsParity(unittest.TestCase):
    def test_upstream_transitions(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for prior, days, target, recall, rows in CASES:
            last = now - timedelta(days=days) if prior else None
            for grade, expected in enumerate(rows, 1):
                with self.subTest(prior=prior, days=days, target=target, grade=grade):
                    slow, fast, difficulty, before, _, _ = study.fsrs7_step(
                        *(prior or (None, None, None)), last, now, grade, target
                    )
                    if recall is not None:
                        self.assertAlmostEqual(before, recall, delta=3e-7)
                    # Compare raw intervals before Study Mode's one-day Good/Easy floor.
                    interval = study.fsrs7_interval_days(slow, fast, difficulty, target)
                    # Rust uses f32. Relative tolerances preserve subsecond cases
                    # and require exact zero at the maximum retention threshold.
                    actual = (slow, fast, difficulty, interval)
                    for name, value, reference in zip(("slow", "fast", "difficulty", "interval"), actual, expected):
                        tolerance = 2e-5 if name == "interval" else 5e-6
                        self.assertTrue(math.isclose(value, reference, rel_tol=tolerance),
                                        f"{name}: {value} != {reference}")


if __name__ == "__main__":
    unittest.main()
