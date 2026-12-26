---
name: ui-fundamentals
description: >-
  Reviews, fixes and builds interface screens so they are clear, minimal and
  deliberate, covering layout, visual hierarchy, UI text, clutter, color,
  loading and empty states, interaction details, and consistency. Use when building or changing any
  user-facing screen, page or component, when the user asks to review, polish,
  simplify or redesign a UI, or when they say it looks off, cramped, cluttered,
  generic or AI-made, even if they don't mention design. Not for brand
  identity, choosing product features, or standalone charts and illustrations.
---

# UI fundamentals

Generated screens tend to fail by addition: extra labels, boxes, badges and numbers that compete with the one thing the user came for. Remove first, then arrange what is left.

The user's instructions and the project's design system win over everything here. Use the project's tokens and components for each fix.

## Procedure

1. **Look at the rendered screen** before reading its code. Say what the user came to do, then what the eye hits first, second and third. If those disagree, that is the main fault. If the screen's purpose is unclear, state your assumption. If you have only an image, judge what it shows and don't guess at hover, loading or other widths.
2. **Name the faults** using the principles below. For each, give the place, what it costs the user and the fix. Put faults that hide the main content or action first. If the user asked only for a review, report and stop here.
3. **Fix them.** Try deleting, then moving or grouping, then resizing. Add something only when those fail.
4. **Render again** at narrow and normal width, in each theme, and in the states that change the layout: loading, empty, error, selected, long text. Fix new faults as well as the ones from step 2, and repeat until none are worth fixing.
5. **Delete more.** Look once more for anything the user could act without, remove it, and render a last time before showing the result.

For a new screen, write down what the user comes to do, build a first version, then start at step 1.

For a large redesign, first study how a few good products solve the same problem (Mobbin is one source). Show about three options that differ in structure, not in styling, using the design tool if there is one. Wait for the user to choose before coding.

Removing duplicate or decorative display is in scope. Removing a capability or information someone may rely on is a product decision, so ask. When you remove UI, also remove the code, queries and props that only it used.

Report what was wrong, what changed and which states you could not check. Don't list what passed.

## Principles

### Hierarchy and layout

- **One dominant element per view**, and at most one filled primary button. Make it dominant through size, position and space before weight, color or a box.
- **The anchor is content, not decoration.** Minimal does not mean uniform: quiet the surroundings so the most important thing can be large and high contrast. If everything is equally muted, the screen is bland, and an ornament won't fix it.
- **Spacing shows grouping.** Related items sit close, with clearly larger gaps between groups. Put each control next to the thing it changes.
- **Align exactly.** Measure edges instead of judging by eye. Sibling controls share a size. In a sidebar or list, icons, labels and counts each get one column, shared by headings and rows.
- **Keep matching parts of side-by-side cards level.** Reserve the same number of lines for each title, so prices and buttons line up when one name wraps.
- **Nested corners share a center.** Inner radius is the outer radius minus the padding between them, and never below zero. Otherwise the border looks thicker or thinner at the corners.
- **Panels don't cover what the view is about.** Fit a map or canvas to the area left visible, so a route shows both its start and its end.
- **Main content is visible without scrolling** on a 14-inch laptop.
- **Use the available width.** Use the shared page container, and don't wrap or truncate UI text while there is room. Long-form reading text is the exception: keep it to roughly 60 to 75 characters per line.
- **Nothing shifts.** Reserve space for loading, hover and selected states. Don't change font weight on selection, because it changes the text width.

### Text

- **Delete text the user can act without**, sublabels first. Keep what they need before committing, such as a price or a consequence that can't be undone.
- **Put helpful secondary explanation in a tooltip.** Anything essential stays visible, since tooltips are easy to miss and awkward on touch.
- **State each fact once per page.** A level bar with "level 2" beside it is one fact shown twice. Keep the version that is clear on its own. Before deleting, check that they really match: an empty bar can mean zero or not measured.
- **Use the customer's words**, with one term per concept on every surface. No internal names or jargon.
- **Write literally.** No slogans, cute headings or "X, not Y" phrasing.
- **Buttons name the action**: "Create project" instead of "Submit", "Start timer" instead of "Start".
- **Controls look like controls.** An "Add a task" field with no outline, icon or fill reads as a caption.
- **Inputs get one visible label** and no sublabel except an error. A required format goes in the label.

### Data, borders and color

- **Show data only if the user can act on it.** Counts, timestamps, KPI tiles and share bars are the usual excess.
- **Separate with space before borders**, and never nest bordered boxes. If a card still needs an edge, try a soft shadow first; in dark themes, where shadows barely show, use a slightly lighter surface. An input inside a card is fine; a bordered icon tile inside a bordered row is not.
- **Badge only an exception the user must notice**, never the default case or plain metadata.
- **Color carries meaning.** Start from neutrals and one accent for actions and selection. Other colors mark states such as errors. Check contrast in each theme: at least 4.5:1 for body text and 3:1 for the outlines and marks needed to read a control.
- **Marks show the real values.** A smoothed line must not rise above or dip below the measured points. Rounded line ends extend past a segment, so shorten each end by half the line width to keep the gaps open.
- **Start a time axis where it won't split the event.** Sleep drawn from noon to noon stays one bar; from midnight it breaks in two.
- **Leave four blank modules around a QR code**, a module being one of its small squares, so it scans reliably.
- **Icons match their meaning.** Remove decorative ones, and give icon-only controls an accessible name.

### Behavior

- **Make the whole row clickable** when it opens something, with a cue visible before hover.
- **Summary first.** Cap long lists with "Show more".
- **Use one skeleton that matches the final layout.** Don't chain skeletons or flash an empty state while loading.
- **Hide a section that doesn't apply.** Show an empty state only when the user can add the missing data. Say what they will get once they do, instead of only "Nothing here yet", and give it the button that does so.
- **Never open a modal from a modal.** Use a step in the same modal, an inline edit or a page.
- **On the web, keep tabs and filters in the URL** so a view can be shared and survives a refresh.

### Interaction details

These rarely appear unless someone asks for them. Add the ones the screen's own actions call for, after the structure is right.

- **Pressing a button shows at once**, for example by shrinking it slightly.
- **Show progress where the action happened.** Put "Saving" and "Saved" inside the button, and keep its width fixed.
- **Prefer undo to "Are you sure?"** Keep the confirmation when the action can't be undone, such as sending a payment.
- **Wait until people leave a field before showing an error.** Once it is shown, clear it as soon as the value is right.
- **Accept any reasonable format.** Let people type or paste spaces and dashes, then clean the value up. Display long numbers in groups, such as a card number in fours.
- **Dragged items snap into place** when they get close to a target.
- **Motion starts fast and ends slow**, and its direction has a meaning: forward slides left, back slides right, reversed in right-to-left languages. Respect the reduced motion setting.
- **Objects rotate around their own center**, so a product view spins in place instead of drifting.
- **Images load from blurred to sharp** in space that is already reserved.
- **Fade the edge of a scrolling list** when more lies beyond it, and remove the fade at the end.
- **Center icons by eye** when equal margins look off, as with a play triangle. Crop portraits so the eyes sit at the same height and the faces are the same size. These are the exceptions to measuring edges.
- **Balance headline lines** so no word is left alone (`text-wrap: balance`).
- **In a full-screen app, let a frequent corner button reach the corner itself**, since the screen edge stops the pointer.

### Consistency

Reuse the existing component before making a new one. Apply a change to every sibling page that shares the pattern, or name the ones you left.

## Taste defaults

These are preferences, not faults. Use them when building something new and the project has no convention of its own. In a review, don't report them as errors on a screen that consistently does otherwise.

- No eyebrow labels above headings, zero-padded numbering or all caps.
- No separator characters between words (`word · word`, `a | b`). Use spacing, columns or separate lines.
- No colored left border as an accent, glows, gradients or pulsing dots.
- No sparkles icon, such as `IconSparkles`. Pick one that shows what the feature does.
- Logos instead of names for well-known brands, dependencies and integrations. Keep the name where the logo may not be recognized.
- Monospace only for literal machine text (code, commands, IDs) and in button or badge themes that already use it. Menu options use the body font.
- Charts use straight lines and square marks, and always show isolated points. Smoothing suggests values that were not measured.

## Sources

- Gary Simon's seven fundamentals (white space, alignment, contrast, scale, typography, color, visual hierarchy), from [Learn UI Design Fundamentals](https://www.coursera.org/learn/learn-ui-design-fundamentals).
- [A post by grant (@gwevans6)](https://x.com/gwevans6/status/2135441238375489556) on the UI corrections repeated most across about 4,000 of their Claude Code sessions, and [a shorter follow-up](https://x.com/gwevans6/status/2136563933653688808).
- [A post by Luckforest (@the_luckforest)](https://x.com/the_luckforest/status/2136854435271692576) on UI details AI skips by default, the basis for most of the interaction details.
- [A post by jaimin (@jaimintf)](https://x.com/jaimintf/status/2136486360114659450) with ten before and after videos on alignment, geometry and honest charts.

The merge, wording and procedure are ours.
