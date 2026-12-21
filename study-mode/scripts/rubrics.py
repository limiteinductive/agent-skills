"""One bounded card per lesson skill. Only a level-5 card enters maintenance."""

from datetime import timedelta
import hashlib
import json
import math
import re
import uuid

import study


def identity(topic, name):
    payload = json.dumps([study.normalize_text(topic), study.normalize_text(name)]).encode()
    return 'r_' + hashlib.sha256(payload).hexdigest()[:24]


def is_card(cid):
    return isinstance(cid, str) and re.fullmatch(r'r_[0-9a-f]{24}', cid) is not None


def defended(card):
    """A successful scheduled recall during the current spell at level 5."""
    return card.get('defended', card.get('receipt', {}).get('level') == 5)


def initial(data, *, legacy=False):
    """Read old maps without inventing attempts or rewriting them."""
    cards = {name: {'scope': name, 'links': []} for name in data['skills']}
    for name, level in data['skills'].items():
        if legacy:
            cards[name]['needs_scope'] = True
        if level == 5:
            # A record without a date has no evidence of recent practice.
            origin = data.get('updated_at', '1970-01-01T00:00:00Z')
            cards[name]['due_at'] = study.fmt_ts(study.parse_ts(origin) + timedelta(days=1))
    return cards


def validate(data):
    cards = data['rubrics']
    if not isinstance(cards, dict) or set(cards) != set(data['skills']):
        raise ValueError('Expected one rubric per skill')
    for name, card in cards.items():
        scope = card['scope']
        if not isinstance(scope, str) or not scope.strip() or len(scope) > 240:
            raise ValueError('Give each rubric a short, self-contained scope (240 characters max)')
        links = card['links']
        if (not isinstance(links, list) or not all(isinstance(k, str) for k in links)
                or len(set(links)) != len(links) or set(links) - (cards.keys() - {name})):
            raise ValueError('Link to distinct other skill names on this map')
        level = data['skills'][name]
        if level is not None and data['peaks'].get(study.normalize_text(name), -1) < level:
            raise ValueError('Inconsistent peak level')
        if (level == 5) != ('due_at' in card) or ('pending' in card and level != 5):
            raise ValueError('Only level 5 has scheduled checks')
        counter = card.get('attempts_since_checkpoint', 0)
        if type(counter) is not int or not 0 <= counter < 3:
            raise ValueError('Invalid practice counter')
        if not isinstance(card.get('receipt', {}), dict) or type(card.get('defended', False)) is not bool:
            raise ValueError('Invalid review receipt')
        if card.get('defended') and (level != 5 or card.get('receipt', {}).get('level') != 5):
            raise ValueError('Invalid maintenance result')
        if 'pending' in card:
            q = card['pending']
            if (q['id'] != identity(data['topic'], name) or type(q['hints']) is not int
                    or q['hints'] < 0 or not q['prompt'].strip() or not q['ask_id'].strip()
                    or not q['asked_at'] or not q['eid'].strip()):
                raise ValueError('Invalid outstanding question')
            study.parse_ts(q['asked_at'])
        if 'practice' in card and (level == 5 or not card['practice'].strip()):
            raise ValueError('Invalid return to practice')
        reviews = card.get('reviews', 0)
        lapses = card.get('lapses', 0)
        if (type(reviews) is not int or type(lapses) is not int or not 0 <= lapses <= reviews
                or bool(reviews) != ('last_review_at' in card)):
            raise ValueError('Inconsistent review counts')
        for field in ('last_attempt_at', 'due_at', 'last_review_at'):
            if field in card:
                if not isinstance(card[field], str) or not card[field]:
                    raise ValueError('Missing time')
                study.parse_ts(card[field])
        if 'last_review_at' in card:
            if (card['grade'] not in study.GRADES or card['last_review']['ts'] != card['last_review_at']
                    or card['receipt']['eid'] != card['last_review']['eid']):
                raise ValueError('Invalid review receipt')
            for field in ('stability', 'fast', 'difficulty'):
                if type(card[field]) not in (int, float) or not math.isfinite(card[field]) or card[field] <= 0:
                    raise ValueError('Invalid FSRS state')


def sync(data, previous, scopes, links, attempt, now):
    """Called under the lesson lock. Neither snapshots nor links can set FSRS data."""
    if not isinstance(scopes, dict) or not isinstance(links, dict):
        raise ValueError('scopes and links must be objects')
    if (scopes.keys() | links.keys()) - data['skills'].keys():
        raise ValueError('Unknown rubric name')
    old = previous.get('rubrics', {}) if previous else {}
    added = data['skills'].keys() - old.keys()
    if added and study.default_store_path().exists():
        try:
            events, warnings = study.load_raw_events(study.default_store_path())
            state = study.fold_events(events, warnings)
        except (study.CliError, ValueError, TypeError, KeyError) as exc:
            raise OSError('Cannot check names against damaged card history.') from exc
        titles = {study.normalize_text(c.title) for c in state.concepts.values()
                  if not c.archived and study.normalize_text(c.topic) == study.normalize_text(data['topic'])}
        if titles.intersection(map(study.normalize_text, added)):
            raise ValueError('A standalone card already uses that name. Choose a distinct rubric name.')
    for name in old.keys() - data['skills'].keys():
        if (study.normalize_text(name) in previous['peaks']
                or any(k in old[name] for k in ('note', 'metadata', 'reviews', 'last_attempt_at'))):
            raise ValueError('Keep assessed rubric names. Add a new linked skill for an extension.')
    cards = data['rubrics'] = initial(data)
    for name, level in data['skills'].items():
        card = cards[name] = dict(old.get(name, cards[name]))
        if name in scopes:
            prior_peak = (previous or {}).get('peaks', {}).get(study.normalize_text(name), -1)
            if prior_peak >= 4 and not card.get('needs_scope') and card['scope'] != scopes[name]:
                raise ValueError(f'{name} is frozen. Add a separate linked rubric instead.')
            card['scope'] = scopes[name]
            card.pop('needs_scope', None)
        if name in links:
            card['links'] = links[name]
        if not previous or previous['skills'].get(name) != level:
            card.pop('attempts_since_checkpoint', None)
            # A previous recall cannot defend a newly regained 5.
            if 'receipt' in card:
                card['defended'] = False
        elif name == attempt and data.get('phase', 'practice') in ('practice', 'drill') and level != 5:
            card['attempts_since_checkpoint'] = (card.get('attempts_since_checkpoint', 0) + 1) % 3
        if level == 5:
            # Mastery starts the first retrieval timer. It is not a review grade.
            card.setdefault('due_at', study.fmt_ts(now + timedelta(days=1)))
            card.pop('practice', None)
        else:
            if 'pending' in card:
                raise ValueError('Finish the pending review before changing its level')
            card.pop('due_at', None)
    if attempt is not None:
        evidence = data.get('checks', {}).get(attempt)
        if not evidence or evidence == (previous or {}).get('checks', {}).get(attempt):
            raise ValueError('An assessed attempt requires fresh evidence in checks')
        cards[attempt]['last_attempt_at'] = study.fmt_ts(now)
    validate(data)


def summary(data, now):
    out = {}
    for name, card in data['rubrics'].items():
        level = data['skills'][name]
        out[name] = dict(id=identity(data['topic'], name), level=level, scope=card['scope'],
                         links=card['links'], frozen=data['peaks'].get(study.normalize_text(name), -1) >= 4,
                         due_at=card.get('due_at'), reviews=card.get('reviews', 0),
                         last_attempt_at=card.get('last_attempt_at'))
        if card.get('needs_scope'):
            out[name]['needs_scope'] = True
        if level == 5:
            out[name]['defended'] = defended(card)
        if 'note' in card:
            out[name]['has_note'] = True
        if 'pending' in card:
            out[name]['pending'] = card['pending']['ask_id']
        if 'practice' in card:
            out[name]['practice'] = card['practice']
    due = sorted((k for k, c in out.items() if c['due_at'] and study.parse_ts(c['due_at']) <= now),
                 key=lambda k: out[k]['due_at'])
    attempts = [c['last_attempt_at'] for c in data['rubrics'].values() if 'last_attempt_at' in c]
    return dict(cards=out, due=due, last_attempt_at=max(attempts, default=None), as_of=study.fmt_ts(now))


def records(topic=None, warnings=None):
    """Read only the exact topic when requested. Custom event stores are handled separately."""
    import lesson
    folder = study.default_home() / 'lessons'
    if topic is not None:
        key = study.normalize_text(topic)
        path = folder / (hashlib.sha256(key.encode()).hexdigest() + '.json')
        data = lesson.read_lesson(path, key)
        if data:
            yield path, data
        return
    for path in sorted(folder.glob('*.json')):
        try:
            key = study.normalize_text(json.loads(path.read_bytes())['topic'])
            if path.stem != hashlib.sha256(key.encode()).hexdigest():
                raise ValueError('Invalid lesson file name')
            data = lesson.read_lesson(path, key)
        except (OSError, ValueError, TypeError, KeyError, RecursionError, AttributeError):
            if warnings is None:
                raise OSError('Invalid stored lesson. No changes made.')
            warnings.append(f'Skipped unreadable lesson {path.name}. Counts may be incomplete.')
            continue
        if data:
            yield path, data


def concept(data, name):
    """Project a rubric onto the normal queue without creating a second card."""
    card = data['rubrics'][name]
    topic = data['topic']
    c = study.ConceptState(identity(topic, name), topic, name, study.make_slug(topic, name))
    c.updated_at = study.parse_ts(data['updated_at'])
    c.learner_note = card.get('note')
    c.summary = card['scope']
    c.rubric = dict(level=data['skills'][name], scope=c.summary, links=card['links'])
    c.next_step = card.get('practice', '')
    c.evidence = data.get('checks', {}).get(name, '')
    c.pending = card.get('pending')
    c.metadata = card.get('metadata')
    c.review_count = card.get('reviews', 0)
    c.lapse_count = card.get('lapses', 0)
    if 'due_at' in card:
        c.due_at = study.parse_ts(card['due_at'])
    if 'last_review_at' in card:
        c.last_review_at = study.parse_ts(card['last_review_at'])
        c.stability_days, c.stability_fast_days, c.difficulty = card['stability'], card['fast'], card['difficulty']
        c.last_effective_grade = study.GRADES[card['grade']]
        c.history = [card['last_review']]
        c.passed_prompts = set(card.get('passes', []))
        c.high_depth_windows = {k: tuple(map(study.parse_ts, window))
                                for k, window in card.get('windows', {}).items()}
    return c


def add_to_queue(state, topic=None, *, include_practice=False):
    found = False
    for _, data in records(topic, state.warnings):
        found = True
        for name, level in data['skills'].items():
            if level == 5 or include_practice:
                c = concept(data, name)
                state.concepts[c.cid] = c
    return found


def matches(topic, title):
    return any(study.normalize_text(name) == study.normalize_text(title)
               for _, data in records(topic) for name in data['skills'])


def attach_note(args):
    args.id = identity(args.topic, args.title)
    return mutate(args)


def annotate(card, c, args, now, level):
    """Approved notes and resources never create a second schedule."""
    if not args.confirmed or not args.eid or not args.eid.strip():
        raise study.CliError('CONFIRMATION_REQUIRED', 'An approved edit and event ID are required.', 2)
    metadata = args.metadata_json or getattr(args, 'add_resource', None)
    edit = dict(vars(args))
    if metadata is not None:
        edit['content'] = study._read_metadata(metadata, single_resource=bool(getattr(args, 'add_resource', None)))
    fingerprint = study.payload_fingerprint(edit)
    if card.get('edit_id') == args.eid:
        if card.get('edit_fingerprint') != fingerprint:
            raise study.CliError('EID_CONFLICT', 'Edit ID already used.', 3)
        return dict(ok=True, op=args.cmd, deduplicated=True, concept=c.to_summary(now), scheduled=level == 5)
    if args.cmd == 'enroll':
        if level is None or level == 0:
            raise study.CliError('LESSON_SKILL', 'Establish recognition before adding a personal note. Scheduling begins at 5.', 2)
        if level != args.level or not args.understanding.strip() or not args.recall.strip():
            raise study.CliError('INVALID_ARG', 'Check the current level and both learner fields.', 2)
        if max(map(len, (args.understanding, args.recall, args.summary or ''))) > 1000:
            raise study.CliError('INVALID_ARG', 'Keep each note field within 1000 characters.', 2)
        card['note'] = dict(understanding=args.understanding.strip(), recall=args.recall.strip(), level=level)
        if args.summary:
            card['note']['summary'] = args.summary.strip()
    elif not (args.add_resource or args.metadata_json) or any((
            args.topic, args.title, args.summary, args.archive, args.unarchive, args.slug, args.alias,
            args.activate_topic, args.evidence, args.misconception, args.resolve_misconception, args.next_step)):
        raise study.CliError('INVALID_ARG', 'Only approved resources can be edited here.', 2)
    if args.metadata_json is not None:
        rev = getattr(args, 'revision', None)
        if (c.metadata is not None or rev is not None) and rev != c.metadata_revision:
            raise study.CliError('REVISION_CONFLICT', 'Check existing resources and confirm the revision.', 3)
        card['metadata'] = edit['content']
    elif getattr(args, 'add_resource', None):
        obj = edit['content']['resources'][0]
        if obj in (c.metadata or {}).get('resources', []):
            raise study.CliError('RESOURCE_EXISTS', 'Resource already exists.', 3)
        card['metadata'] = study._with_resource(c.metadata, obj)
    card.update(edit_id=args.eid, edit_fingerprint=fingerprint)
    return dict(ok=True, op=args.cmd, deduplicated=False, concept=c.to_summary(now), scheduled=level == 5)


def checkpoint(c, args, now):
    previous = c.pending or {}
    if not args.eid.strip() or not args.prompt.strip() or len(args.prompt) > 4096 or args.hints < 0:
        raise study.CliError('INVALID_ARG', 'Supply an event ID, a short question and nonnegative hints.', 2)
    if previous.get('eid') == args.eid:
        if (previous['prompt'], previous['hints']) == (args.prompt, args.hints):
            return dict(ok=True, op='ask', ask_id=previous['ask_id'], deduplicated=True)
        raise study.CliError('EID_CONFLICT', 'Question ID already used.', 3)
    if (args.replace != previous.get('ask_id')
            or (previous.get('prompt') == args.prompt and args.hints < previous['hints'])):
        raise study.CliError('QUESTION_CONFLICT', 'Refresh the outstanding question and hints.', 3)
    # A new question gets a unique handle even if a later chat recycles a caller ID.
    c.pending = dict(ask_id=uuid.uuid4().hex, eid=args.eid, id=c.cid, asked_at=study.fmt_ts(now),
                     prompt=args.prompt, hints=args.hints)
    return dict(ok=True, op='ask', ask_id=c.pending['ask_id'], deduplicated=False)


def grade(data, name, c, args, now, retention):
    card = data['rubrics'][name]
    pending = c.pending
    if (not args.ask_id or not pending or pending['ask_id'] != args.ask_id
            or args.prompt is not None and args.prompt != pending['prompt']):
        raise study.CliError('QUESTION_CONFLICT', 'Use the pending rubric question exactly once.', 3)
    if not args.eid or not args.eid.strip() or not args.evidence.strip() or args.hints < 0:
        raise study.CliError('INVALID_ARG', 'Supply an event ID, evidence and nonnegative hints.', 2)
    if args.depth not in ('application', 'transfer', 'explanation'):
        raise study.CliError('INVALID_ARG', 'Use an explanation, application or transfer check for level 5.', 2)
    if args.misconception or args.resolve_misconception:
        raise study.CliError('INVALID_ARG', 'On rubric cards record the specific gap in --evidence.', 2)
    hints = max(args.hints, pending['hints'])
    rating, reason = study.cap_grade(study.GRADES[args.grade], hints, args.depth, args.told)
    needs_practice = rating == 1 or hints > 0
    level = args.level if args.level is not None else 5
    if needs_practice != (level < 5) or ((hints or args.told) and level > 3):
        raise study.CliError('INVALID_ARG', 'A miss needs an evidenced --level below 5, at most 3 with hints. An unaided pass stays at 5.', 2)
    if needs_practice and (not args.next_step or not args.next_step.strip() or args.next_step == 'Complete'):
        raise study.CliError('INVALID_ARG', 'Give a short --next-step for the skill returning to practice.', 2)
    if len(args.evidence) > 240 or len(args.next_step or '') > 120:
        raise study.CliError('INVALID_ARG', 'Keep evidence within 240 characters and the next step within 120.', 2)
    s, fast, d, r, _, due = study.fsrs7_step(c.stability_days, c.stability_fast_days, c.difficulty,
                                            c.last_review_at, now, rating, retention)
    timestamp = study.fmt_ts(now)
    card.pop('pending')
    card.pop('attempts_since_checkpoint', None)
    card['defended'] = not needs_practice
    card.update(stability=s, fast=fast, difficulty=d, last_review_at=timestamp, last_attempt_at=timestamp,
                reviews=c.review_count + 1, lapses=c.lapse_count + int(rating == 1),
                grade=study.GRADE_NAMES[rating], last_review=dict(
                    eid=args.eid, ask_id=args.ask_id, question_eid=pending['eid'], ts=timestamp, prompt=pending['prompt'],
                    evidence=args.evidence, hints=hints, depth=args.depth, effective_grade=study.GRADE_NAMES[rating]))
    # Keep only the distinct prompt evidence needed by the queue's review bands.
    if rating == 1:
        card.pop('passes', None)
        card.pop('windows', None)
    elif rating >= 3:
        key = hashlib.sha256(study.normalize_text(pending['prompt']).encode()).hexdigest()
        passes = card.setdefault('passes', [])
        if key not in passes and len(passes) < 2:
            passes.append(key)
        if args.depth in study.HIGH_DEPTHS:
            windows = card.setdefault('windows', {})
            windows.setdefault(key, [timestamp, timestamp])[1] = timestamp
            # Keep the earliest and latest two distinct prompts for a spaced pair.
            keep = set(sorted(windows, key=lambda k: windows[k][0])[:2])
            keep.update(sorted(windows, key=lambda k: windows[k][1])[-2:])
            card['windows'] = {k: v for k, v in windows.items() if k in keep}
    data.setdefault('checks', {})[name] = args.evidence
    data['skills'][name] = level
    if needs_practice:
        card.pop('due_at')
        card['practice'] = args.next_step
        if data['next_exercise'] == 'Complete' or (data.get('current') == name and data.get('phase') != 'paused'):
            data.update(current=name, phase='practice', next_exercise=args.next_step)
    else:
        card['due_at'] = study.fmt_ts(due)
    return dict(ok=True, op='review', eid=args.eid, deduplicated=False, level=level,
                grading=dict(raw_grade=args.grade, effective_grade=card['grade'], cap_reason=reason,
                             hints=hints, depth=args.depth, told=args.told),
                fsrs=dict(algorithm=study.ALGORITHM_VERSION, retrievability_before=r,
                          due_at=card.get('due_at')), concept=concept(data, name).to_summary(now))


def mutate(args):
    """Commit question, schedule and any return to practice in one atomic lesson write."""
    import lesson
    with study.store_lock(study.default_home() / 'lessons/lessons.lock'):
        now = study.utc_now()
        for path, data in records(getattr(args, 'topic', None)):
            for name, card in data['rubrics'].items():
                if identity(data['topic'], name) != args.id:
                    continue
                events, warnings = study.load_raw_events(study.default_store_path())
                state = study.fold_events(events, warnings)
                if state.warnings:
                    raise study.CliError('STORAGE_ERROR', 'Incomplete review history. No changes made.', 4)
                if state.topic_state(data['topic']) in ('paused', 'archived'):
                    raise study.CliError('NOT_ACTIVE', 'Review unavailable for this topic.', 3)
                c = concept(data, name)
                last = card.get('last_review', {})
                if args.cmd == 'review' and last.get('eid') == args.eid and last:
                    if card.get('fingerprint') != study.payload_fingerprint(vars(args)):
                        raise study.CliError('EID_CONFLICT', 'This review ID already has different evidence.', 3)
                    return dict(card['receipt'], deduplicated=True)
                if args.cmd in ('learn', 'enroll'):
                    out = annotate(card, c, args, now, data['skills'][name])
                    if out['deduplicated']:
                        return out
                elif not c.due_at or c.due_at > now:
                    raise study.CliError('NOT_DUE', 'This rubric is not due.', 3)
                elif args.cmd == 'ask':
                    if last.get('question_eid') == args.eid:
                        raise study.CliError('EID_CONFLICT', 'Question already reviewed.', 3)
                    out = checkpoint(c, args, now)
                    if out['deduplicated']:
                        return out
                    card['pending'] = c.pending
                else:
                    out = grade(data, name, c, args, now, state.desired_retention)
                    card.update(fingerprint=study.payload_fingerprint(vars(args)), receipt=out)
                data.update(revision=uuid.uuid4().hex, updated_at=study.fmt_ts(now))
                validate(data)
                lesson.replace_lesson(path, data)
                return out
    raise study.CliError('CONCEPT_NOT_FOUND', 'No matching rubric card.', 3)
