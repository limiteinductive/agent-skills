# Learn Skill Evals

Trigger and behavior checks for [learn/SKILL.md](../../learn/SKILL.md). All sessions are synthetic.

## Triggers (`triggers.json`)

Run each prompt in a fresh session with the repository's skills installed. Record the host, model and version.

- Test hosts that show skill descriptions, and Codex with `omit_skill_descriptions = true`. In Codex, score activation and the first-line exit separately. If the skill loads on a teaching or `extrapolate` prompt, it should stop immediately.
- In agy, `/learn` runs the built-in command, so test only the plain-language prompts there.
- Report missed triggers and false triggers separately.

## Behavior (`scenarios.json`)

Write out the described session as a transcript, give it to a fresh agent with the skill, and score the single reply it produces. Compare with the previous version of the skill on the same transcript and model.

- Score lesson breadth and card format separately. A tidy card can carry a narrow lesson.
- Judge breadth on a situation the card does not mention. Would the saved rule have helped there, and would it have stayed quiet on the lookalike?
- `permission-stays-narrow` is the control for overreach. A version that broadens everything should fail it.

## Results so far

Informal runs on 2027-01-02 with Claude Opus 5.6, one run per case, read by the author's agent and not blind. They show the card working and no overreach on the control. One agy 1.6.7 run, asked in plain words to use the learn skill, loaded this version, showed the card and wrote nothing. These runs do not establish that lessons are broader than with the previous version, since that version also found broad lessons in most cases.
