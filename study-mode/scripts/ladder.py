"""Personal milestones derived from current lesson levels, with no points ledger."""

import fcntl

import rubrics
from study import default_home, normalize_text


def track(count):
    """Give small collections close goals, then repeat the 10, 25, 50 pattern."""
    scale = 10
    while count >= 10 * scale:
        scale *= 10
    rungs = [1, 3, 5, scale, 5 * scale // 2, 5 * scale, 10 * scale]
    goal = next(n for n in rungs if n > count)
    return dict(count=count, milestone=max((n for n in rungs if n <= count), default=0),
                next=goal, remaining=goal - count)


def totals():
    """Called with the lesson lock held. Never expose another topic's contents."""
    warnings = []
    independent = mastered = defended = 0
    try:
        for _, data in rubrics.records(warnings=warnings):
            for name, level in data['skills'].items():
                if level in (4, 5):
                    independent += 1
                if level == 5:
                    mastered += 1
                    defended += rubrics.defended(data['rubrics'][name])
    except OSError:
        warnings.append('Unreadable lesson directory')
    if warnings:
        return dict(complete=False, message='Some lessons could not be read. Global score unavailable.')
    four, five = track(independent), track(mastered)
    lines = ['All topics', f"4+  Independent  {independent:>3} · next {four['next']}",
             f" 5  Mastered     {mastered:>3} · next {five['next']}"]
    if mastered:
        lines.append(f'Held in review   {defended:>3} of {mastered}')
    return dict(complete=True, independent=four, mastered=five, defended=defended,
                footer=f'All topics · {independent} at 4+ · {mastered} at 5', display='\n'.join(lines))


def score():
    # Use the same snapshot boundary as saves and reviews, even across projects.
    # Reading an empty home or an old map must not create a file.
    try:
        lock = (default_home() / 'lessons/lessons.lock').open('rb')
    except FileNotFoundError:
        return totals()
    with lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_SH)
        return totals()


def feedback(data, previous=None, attempt=None, *, resume=False):
    """Return teaching cues separately from note permissions and the lesson map."""
    old = (previous or {}).get('skills', {})
    current = data.get('current')
    out = {}
    if current and data.get('phase', 'practice') in ('practice', 'drill') and data['next_exercise'] != 'Complete':
        level = data['skills'][current]
        if level is not None and level < 5:
            reason = None
            if resume:
                reason = 'resume'
            elif (current != (previous or {}).get('current') or old.get(current) != level
                  or previous.get('phase', 'practice') != data.get('phase', 'practice')):
                reason = 'new_target'
            elif attempt == current and data['rubrics'][current].get('attempts_since_checkpoint') == 0:
                reason = 'checkpoint'
            out['target'] = dict(skill=current, level=level, next_level=level + 1, cue=reason)
    if not previous:
        return out
    wins = []
    for name, level in data['skills'].items():
        prior = old.get(name)
        if prior is None or level not in (4, 5) or prior >= level:
            continue
        peak = previous['peaks'].get(normalize_text(name), prior)
        wins.append(dict(skill=name, level=level, kind='regained' if peak >= level else 'earned'))
    if wins:
        out['wins'] = wins
        out['score'] = totals()
    return out
