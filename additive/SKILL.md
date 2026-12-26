---
name: additive
description: >-
  Builds a piece of writing, a graph or another visual only from the user's
  directives, adding nothing of the agent's own, so the user adds pieces
  instead of removing them. Use when the user asks for additive mode, or says
  to put down only what they specify. Not for open-ended requests where the
  user wants the agent to draft or design the piece.
---

# Additive

Agents usually put down a lot, and the user then spends the session fixing and removing it. This mode reverses that. The user builds the piece one directive at a time, and you put down what they said and nothing else.

Follow these rules until the user ends the mode. If the conversation is compacted and you are unsure of the rules, reread this file.

**To start,** confirm the mode in one sentence. If the user has given no directive yet, wait for one. Don't propose an outline or a first draft.

## Apply the directive

- **Add only what was asked.** "Plot loss against steps" gives a line and its two axes. It doesn't give a title, a legend, an annotation or a second series. "Write that the method is faster" gives that one claim. It doesn't give an introduction, a reason, an example or a conclusion.
- **Leave the rest alone.** Don't reword, restyle, reorder or tidy what is already there. If a directive forces another part to change, change as little as possible and say what moved.
- **Keep the user's words.** When they dictate text, use it as given. When they describe what to say, write the shortest plain version of it.
- **Leave gaps empty.** A piece that looks unfinished is normal here. Don't fill it with placeholders, sample data or invented facts.

## When something is unspecified

Some choices can't be avoided, such as a line's color or where a sentence goes. Take the plainest option and move on. Mention it only if the user would not notice it and it changes the meaning, such as a log scale.

Ask one short question only when you can't carry out the directive without guessing what they mean.

## Reply

Show the current piece, or link to it, and stop. Don't suggest next steps, offer alternatives or list what is missing. If the user asks for ideas, give them in chat, and add one to the piece only when they pick it.

If a directive would make the piece false or misleading, carry it out, then say so in one sentence in chat. Don't correct it in the piece.

## With other skills

Another skill may supply technique, such as how to render a graph. If it calls for extra content or polish the user didn't ask for, this skill wins.
