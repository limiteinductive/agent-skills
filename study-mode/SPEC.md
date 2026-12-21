# What should be waiting in the next chat?

A learner can follow a lesson on backpropagation and still be unable to answer a broad question about it tomorrow. The tutor should remember where to help them. Each skill needs a stable definition so a future check can test what the learner actually mastered.

## A lesson across two chats

**Learner**  Teach me backprop.

**Tutor**  A few quick questions will help me find where to start. If a layer triples its input and the input rises by one, how much does the output rise?

**Learner**  Three.

**Tutor**  A second layer doubles that output. How much does the final result change?

**Learner**  Six, because the second layer doubles the change too.

**Tutor**  Now the same input feeds two branches. One adds three to the result and the other subtracts two. What's the net change?

**Learner**  I guess I take whichever branch has the bigger effect.

**Tutor**  You can follow a chain. Let's work on branches next.

```text
Backprop · 0 of 4 independent
  Local changes    ███░░ 3/5
  Chains           ███░░ 3/5
→ Branches         ░░░░░ 0/5
  Shared weights   ····· unchecked
```

**Tutor**  I saved the map locally. What happens to the two contributions if the amounts are equal and their signs differ?

With help the learner reaches 3/5 on branches and skips the optional note. They then solve two fresh branch problems independently, including one after working on something else.

**Tutor**  **Branches · 4/5!** You kept both signs on two different problems without help, even when the paths opposed each other. That's your first independent skill.

```text
Backprop · 1 of 4 independent
  Local changes    ███░░ 3/5
  Chains           ███░░ 3/5
  Branches         ████░ 3→4/5
→ Shared weights   ····· unchecked
All topics · 1 at 4+ · 0 at 5
  Optional · “card” to add a note
```

**Tutor**  Now try shared weights. If a model uses the same weight twice, how many uses can affect its gradient?

**Learner**  Both uses.

Answering continues practice and skips the note. The Branches card already exists. At 4 its scope freezes at combining signed effects on one result.

The learner leaves. In a different project the next day they open a new chat.

**Learner**  Continue where I left off.

**Tutor**  Last time you spotted both uses of a shared weight. If the two uses contribute equal amounts in opposite directions, what happens to the gradient?

After a hint about shared weights, the learner independently teaches how signed effects combine. Later, without help, they handle three paths where two cancel and a smaller third path remains. The two checks are within the original Branches criterion. This is the first placement for shared weights.

**Tutor**  **Branches · 5/5!** You explained cancellation and kept the third path when the first two cancelled. That's your first 5. Your first review is in 24 hours.

```text
Backprop · 1 of 4 independent
  Local changes    ███░░ 3/5
  Chains           ███░░ 3/5
  Branches         █████ 4→5/5
→ Shared weights   ███░░ 3/5
All topics · 1 at 4+ · 1 at 5
  Optional · “card” to add a note
```

**Tutor**  Back to shared weights. Two uses contribute plus three and minus three. What happens to the total gradient if the positive contribution doubles?

**Learner**  Card.

**Tutor**  In your own words, what clicked, and what do you want to recall later?

**Learner**  I used to drop a path. Both uses affect the loss so I add what they contribute, keeping the signs. I want to remember why a weight can have zero gradient even when both uses matter. Clean that up.

**Tutor**  Your note would read “Each use contributes to the loss. I add the signed contributions, which can cancel.” The recall question would be “How can a shared weight have zero gradient even when both uses matter?” I can include [this diagram](examples/branches.html) on the back. Save the card with the diagram?

**Learner**  Yes.

**Tutor**  Added your note and diagram to Branches. Its review date stays the same.

At or after that time, “review what's due” starts with a fresh problem testing the learner's target. The tutor withholds the note until the learner attempts the problem or asks to see it. Writing a note earns no review. The first graded answer initializes FSRS-7.

## How close am I?

**Learner**  I've been practicing for a while. When do I get a 4?

**Tutor**  You can identify both paths yourself. To earn 4, you still need to combine their effects without a hint on two different problems.

After one independent success, the tutor can say “You handled opposing signs yourself. We'll check that on a fresh problem after another topic.” A correct answer to a simpler question earns feedback on that step only. A learner who asks to rush can get the qualifying exercise sooner. The standard stays fixed.

**Learner**  What's my overall score?

```text
All topics
4+  Independent    3 · next 5
 5  Mastered       1 · next 3
Held in review     1 of 1
```

Here the learner has since earned two more independent skills and passed a scheduled Branches review. If Branches drops to 4, all three still count as independent. If it drops to 3, two remain independent. Either way, earning 5 again restores the mastery count. A new delayed success is needed to count as held in review again.

## What still needs feedback?

A learner can get the answer right and still have a gap in the reasoning. They can also fix a slip before the tutor gets a turn. Read the whole attempt before deciding what to address. Then read the proposed reply immediately after the learner's words. Remove any unsolicited explanation or question that asks them to cover the same ground again.

**Tutor**  Does changing the largest value in 1, 2, 3, 4, 5 to 900 change the median?

**Learner**  Yes, it goes way up. Wait, that's the mean. The middle value is still 3 because the order didn't change. I guess changing any one number can never affect the median.

**Tutor**  You caught the distinction. To test “any one number,” go back to the original list and replace 1 with 900. What's the median now?

The learner already repaired the mean and median mix-up. Only the generalization needs testing. If they had simply changed their answer to “3” without resolving the conflicting explanation, ask how they found it. If they ask for an explanation, give it directly.

## What if a learner asks why during practice?

The learner is working on prices after two successive percentage changes. The next problem is whether a discount and a price rise of the same percentage cancel out.

**Learner**  Before I try that, why do we multiply by 0.8 for a 20% discount?

**Tutor**  The multiplier is the share of the price you still pay. Take away 20 cents of each dollar and you keep 80 cents of the price. If the discount were 30%, what multiplier would you use?

**Learner**  0.7, because I pay 70 cents per dollar.

**Tutor**  Exactly. Back to the original problem. A price drops 20% and then rises 20%. Does it return to the starting price?

Keep the original task available while the learner works on the prerequisite. Save what to check next and any notation they want to use. Once they show the missing step, resume the original task. A tutor explanation supplies no evidence of independent mastery.

If they say “just explain this one, no question,” skip the practice prompt for that turn. Keep a longer pause in force until they want to resume. A standalone question starts no lesson.

## What should get easier in a drill?

Decide what the learner needs to do unaided. Ask whether someone could get the drill right while still unable to do that particular step. If so, change the drill or be precise about the smaller skill it checks. A learner may prefer a more abstract form because there is less to keep track of. Follow their preference.

**Learner**  I can spot a weak argument. When I try to write a reply to one, I freeze.

**Tutor**  Let's pause the full paragraph and practice writing a reason a reader could check. Suppose the bus has twenty minutes free before its next trip. Finish this sentence. “A ten-minute delay would still leave enough time because …”

**Learner**  Because the driver would still have ten minutes before the next trip.

**Tutor**  Now write the whole sentence yourself. A reader worries that starting school later will cut into practice. Assume the field is free for an extra hour.

After a few successful variations, remove the supplied facts. Have the learner choose support for their own reply and draft the paragraph. If they struggle, keep the writing task and simplify one demand. If they already write a convincing paragraph, move on. A correct critique of someone else's argument establishes a different skill.

Give one drill at a time in conversation. For a requested exercise set, arrange the problems from an easy repetition through variations to an independent application. Record the next unfinished step and what the learner actually demonstrated.

## When is this enough?

A learner wants to explain why two branches can cancel. After working an example they say, “Both uses change the same result. One pushes it up by three and the other pushes it down by three. Together they leave it unchanged.” The tutor can end there. It should not introduce higher derivatives or insist on hearing the same explanation again.

If the learner only says “chain rule,” the tutor can ask what happens to the two effects in ordinary language. If the learner asked to implement backprop, even a clear explanation leaves an implementation check outstanding. Stop at the requested depth. Skipping a redundant question gives no new evidence toward a level or a review.

This distinction builds on [Owen Hakim’s stopping criteria](https://x.com/notowenhakim/status/2134366007439597786). Repetition is a signal about the tutor’s questions. A clear teach-back is evidence about the learner.

## What a returning learner should experience

**A few days later, another project.** “I've got two minutes. Pick up where I left off.” The tutor restores the goal and the check the learner already earned. “You were spotting paths that share a weight. A and C use the same weight, B uses a separate weight with the same value. Which paths change if we adjust the first weight?” One question can test both the planned task and the previous gap.

**After a long break.** “I’m behind. One backprop review, please.” Select one eligible card from that topic, even if other topics fill the global preview. Say how many are due in that scope and ask one question. A miss on a rubric card pauses its schedule and records an evidenced lower level with one repair exercise. If another skill is open, keep its bookmark. A miss on a separate standalone note can inform a later lesson check.

**Interrupted practice.** The learner closes the app mid-question, then answers in another chat. The saved prompt belongs to the existing card. Check the outstanding question and hints, clarify ambiguity, and record the attempt once. If the original chat later tries to grade the same question, report that it was already handled. A newer question on the same card supersedes the old one. Never guess the original question from an answer.

**An unfinished assessment.** A learner added two groups that overlap, corrected their work after a hint and had to leave. Save the short disputed step, what the hint helped with and the independent check still needed. A month later, give a new problem without reminding them which groups overlap. If the tutor points out what to fix before the attempt, record the help and leave independent success open.

**After completion.** “Where did we get to?” Summarize the prior finish in the past tense. Leave the next choice to the learner. An overdue card or a month away cannot reopen a completed lesson. A finished lesson can still have a review awaiting an answer. Check the queue if the learner asks about reviews. If the learner requests a different goal, reuse relevant evidence and set a new next exercise.

## Decisions and acceptance criteria

- **Continuity is automatic.** The Jane Street Socratic Tutor's diagnostic, skill map and one-question rhythm carry across chats. The same local home serves every project. No new user setup or upfront mode selection. A direct factual question leaves all state alone. An explicit temporary lesson bypasses storage.
- **Evidence drives progress.** A new skill starts unchecked. Zero means a check showed a gap. Initial placement earns no invitation. One means recognition, two means following an explanation, three means solving with help, four means independent work and five requires both teach-back and an edge case. The topic has no synthetic completion percentage.
- **Progress has a purpose.** Resume and changes of focus name the next achievable performance. Every third assessed practice or drill attempt at the same level cues feedback on that skill. Explanation turns, saves without an attempt and exam answers do not advance this counter. A level change resets it. Feedback is deferred in exams and omitted when declined.
- **The ladder is personal.** Count each saved topic and skill once in each qualifying total, including paused lessons. Deleting a lesson removes its contribution. The first milestones are 1, 3, 5, 10, 25, 50 and 100, then the last three repeat at larger scales. Invitations are independent of celebrations. A placement contributes to totals but earns no celebration. A recovery is labeled as such. Unreadable lessons suppress global claims without blocking progress in a healthy lesson.
- **Each new high earns an invitation.** Offer at levels one through five. A jump earns one invitation for the level reached. Skipping continues the lesson. Regaining the same level, opening a new chat or editing a gap doesn't repeat the offer. “Stop asking” persists for that topic. During an assessment wait until the end.
- **The learner authors personal notes.** An explicit request starts drafting. An empty answer, “write it for me”, a misconception or a missing recall goal cannot create a note. At early levels narrow the question to one thing the learner can already explain. If that isn't possible, return to practice. Preserve the original and require approval of any edit. A change after approval requires another confirmation.
- **One row, one card.** Each stable topic and skill pair gets one ID. Below 5, revisit earlier skills when the evidence is incomplete or a fresh attempt would affect teaching. At the first 4, freeze the criterion permanently. Test explanation and an unfamiliar case within that boundary. At 5, schedule the first check for the next day. Subsequent graded retrievals use FSRS-7. A correct unaided review maintains 5. Misses and assisted checks return the skill to practice. Reaching 5 again reuses the same card and scheduler state.
- **New requirements get their own evidence.** For example, combining signed contributions is distinct from locating every use of a shared weight. Link the two rows. Learning the second neither widens the first criterion nor changes its review date. Links can change after a freeze.
- **Time is context.** A bookmark update can record a pause, explanation or new convention. Only an assessed attempt changes the attempt clock. A deadline or long break earns no grade. During a saved lesson keep the current phase, pending work and scope visible to the tutor. No hook is required.
- **The tutor owns dialogue, code owns storage.** The tutor evaluates the answer, checks authorship and waits for consent. Personalizing a card requires both learner fields, an explicit confirmation flag, a level and an event ID. It cannot authenticate who wrote text or detect every paraphrase. Normalized duplicate questions cannot establish distinct mastery.
- **No silent changes.** A stale bookmark update must fail, a repeated enrollment with the same event ID must be idempotent and a failed write must be disclosed. Read-only checks never import an old database. If the host lacks tools, offer a copyable map and explain that it stays in this chat.

The 24-hour first check, one invitation per new high and temporary override are product defaults. The first graded retrieval initializes FSRS-7. Review priority and the first check are visible when the learner asks, with no automatic messages.
