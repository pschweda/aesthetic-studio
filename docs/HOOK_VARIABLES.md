# Hook variable reference

The Hook Library uses shared variables as named placeholders inside hook templates.
Write the exact identifier inside square brackets, such as `[similar artist]`.
Choose **Variables…** to edit the reusable pool, or use the variable picker in
the hook editor to insert a reference at the cursor. Every item in a pool is a
complete text value, not a string separated by commas or other punctuation.

## Built-in identifiers

All built-in pools exist by default, but are initially **empty**. These examples
are illustrative values, not automatically selected artist associations.

| Identifier (use in hook text) | What it represents | Example values | Example hook |
| --- | --- | --- | --- |
| `[similar artist]` | Comparable musical artist | Mac Miller; Tyler, The Creator | You might like my music if you like [similar artist]. |
| `[mood]` | Emotional state, adjective or phrase | nostalgic; reflective | A song for when you're feeling [mood]. |
| `[vibe]` | Sound or atmosphere, adjective | dreamy; laid-back | A [vibe] soundtrack for your day. |
| `[activity]` | Activity, typically an -ing phrase | studying; driving home | Music for when you're [activity]. |
| `[genre]` | Musical genre | hip-hop; lo-fi | If [genre] is your comfort music, this one's for you. |
| `[subgenre]` | Narrower music style | jazz rap; chillhop | Made for listeners who love [subgenre]. |
| `[instrument]` | Instrument or musical element | piano; electric guitar | If you're into [instrument], try this. |
| `[time of day]` | Time or part of the day | early morning; late night | A soundtrack for [time of day]. |
| `[setting]` | Location or situation | a rainy city; your bedroom | Imagine listening to this in [setting]. |
| `[season]` | Season or recurring period | autumn; summer | A soundtrack for [season]. |
| `[occasion]` | Event or situation | Sunday morning; a road trip | A song for [occasion]. |
| `[listener type]` | Audience, generally a plural noun | night owls; introverts | For [listener type] who love discovering new music. |
| `[song title]` | Title of the song being promoted | Your song title | Discover [song title]. |
| `[artist name]` | Your own artist/project name | VirtueXII | Discover music by [artist name]. |

The semicolons in the examples above separate examples for documentation only.
In the app, enter **one** complete value and click **Add value** (or press Enter).
For instance, `Tyler, The Creator` is one value, not two. Click **Save** to commit
your confirmed entries. In JSON, each value is one string in an array.

## Choosing active values

Each confirmed value has an independent checkbox. Only checked values are chosen
during previews and renders. Unchecked values remain in the library and can be
reactivated later. The variable list shows the number checked out of the total.

- Pick a hook in the Hook Library and check just one value per referenced
  variable to keep its resolved text identical across every render.
- Check several values to randomize only among those values.
- **Only highlighted** quickly restricts the current pool to the highlighted
  row. **Deselect all** checks none, and **Select all** enables the entire pool
  (including newly added values).
- Confirmed values added/imported into an explicitly restricted pool remain
  unchecked. This preserves a fixed choice while growing the library. Existing
  libraries from versions 1 and 2 start with all confirmed values checked.
- If a selected hook references a pool with no checked values, it cannot render
  until you check one or deselect that hook. Other unreferenced pools are irrelevant.
- Click **Save** to persist the checkboxes together with the variable values.
  Cancel discards unsaved edits.

For example, the following saved library puts only Tyler, The Creator into the
active artist pool while keeping the other artist stored:

```json
{
  "version": 3,
  "hooks": [],
  "variables": {
    "similar artist": ["Mac Miller", "Tyler, The Creator"]
  },
  "variable_selections": {
    "similar artist": ["Tyler, The Creator"]
  }
}
```

A missing key in `variable_selections` means all values in that pool participate;
an explicit empty array means none. Opening a full library restores these
selections. Importing JSON merges its values but preserves the active library's
own selection restrictions.

## Identifier rules

- Names begin with a letter or underscore and can contain letters, numbers,
  spaces, underscores and hyphens. Names are case-insensitive, and surrounding
  and repeated whitespace is normalized. `[similar artist]` and
  `[Similar Artist]` resolve to the same pool.
- Create custom pools with **Create variable**, or reference a new name in a
  hook and its empty pool is created automatically. For example, `[playlist name]`.
- A repeated reference within one rendered hook uses the same chosen value.
  Separate identifiers are independently randomized. Inserted values are not
  interpreted as additional placeholders.
- Hook metadata such as category, mood, platform and tags is for sorting/filtering
  only. The metadata field **mood** does not populate the `[mood]` variable.
- Empty pools are allowed when writing hooks. Selected variable hooks need
  checked values before rendering. Use the **Ready to render only** filter
  to browse hooks with no unresolved references.
- Use values with compatible grammar: e.g. `[activity]` = "studying", rather
  than "study", for a template containing "you're [activity]".
- All custom pools and values are stored in the library JSON with its hooks.
  Switching hook libraries also switches the active variable pools.

## Import files

Open **Hooks → Import…** to merge a file into the active library without
changing its existing selection, enabled state or appearance. Duplicate hook
entries are skipped (same template and metadata). JSON imports can also merge
unique variable values. The user explicitly confirms this bulk import by
selecting the file.

### CSV

Save a UTF-8 CSV with a header. The required column is `template` (the aliases
`hook` and `text` are accepted). Optional columns are `category`, `mood`,
`platform`, `tags` and `hook_id`. Header case and surrounding whitespace are
ignored. Comma-delimited and semicolon-delimited CSV are supported, including
UTF-8 files with a byte-order mark. Quote cells containing delimiters, and
escape literal double quotes by doubling them according to CSV rules.

```csv
template,category,mood,platform,tags
"You might like my music if you like [similar artist].",Discovery,,TikTok,"discovery, artist"
"Something to listen to while you're [activity].",Activity,Calm,,
"An example, with a comma.",Curiosity,,,
```

A CSV can contain just the `template` column. Each row represents one complete
hook. CSV imports hook templates and metadata, not variable candidates; add
candidate values via **Variables…** or use JSON. Tags are preserved as text.

### JSON

A simple list of hooks is supported:

```json
[
  "A little space to breathe.",
  {
    "template": "You might like my music if you like [similar artist].",
    "category": "Discovery",
    "mood": "Calm",
    "platform": "TikTok",
    "tags": "discovery, artist"
  }
]
```

For shared values, import an object containing a `hooks` array and a
`variables` object:

```json
{
  "hooks": [
    {
      "template": "Music for [activity] and fans of [similar artist].",
      "category": "Discovery"
    }
  ],
  "variables": {
    "activity": ["studying", "driving, windows down"],
    "similar artist": ["Mac Miller", "Tyler, The Creator", "Anderson .Paak"]
  }
}
```

Saved version-2 and version-3 library JSON files are also supported. Use **Open library** rather
than Import if you want to restore the complete file, including its appearance,
selected hooks and enabled state. Legacy v1 JSON is migrated on import/open.

### Plain text

A UTF-8 TXT file is also supported (one complete hook per non-empty line);
it imports no metadata or variable values.

## Starter library

New installations with no saved default hook library receive 48 original,
editable starter hooks when the Hook Library first opens. Half are plain text
and immediately ready; the other half reference variable pools, which are left
empty for you to populate. No hooks are initially selected or enabled.

For an existing library, select **Add starter hooks** to merge in the same
collection, without changing your confirmed variables or existing selections.
Repeated imports skip duplicates. The starter collection contains discovery,
mood and vibe, activity, relatable, curiosity and engagement hooks aimed at
independent music promotion. They are starting points, not performance-tested
claims or guarantees. The bundled source can also be inspected or imported
directly: [starter_hooks.json](../src/aesthetic_studio/text/starter_hooks.json).

## Hook-linked captions and hashtags

The hook list stays focused on selecting hooks. Open **New hook** or **Edit**
to add an optional social caption template and hook-specific hashtags. Caption
templates support the same shared variables as hooks; both resolve against the
same sampled values for each video. A blank caption gets an offline, editable
suggestion based on the hook and its category. Caption-only variables also need
checked values. The **Random sample** action previews the matched pair.

Use **General hashtags…** to choose broad music tags and/or enter custom tags.
The library saves the pool and a maximum of 0–5 hashtags per caption. Inline
caption hashtags and hook-specific tags have priority, duplicates are removed
case-insensitively, and general tags fill remaining slots in seeded random order.
Zero disables hashtags. Existing libraries still load without changes; JSON
libraries persist the new fields and CSV hook imports accept optional `caption`
and `hashtags` columns.

Final GUI renders are named `name-001-seed-123.mp4`, `name-002-seed-456.mp4`,
and so on. The single-video render preserves the existing visuals and its
seed is used for hook/caption assignment. Each output folder has one companion
UTF-8 `hooks-captions.csv` (or its existing legacy caption filename). Subsequent
render jobs append to that file regardless of their output filenames. The CSV
shows batch number, within-batch queue number (starting at 1 for every job),
actual filename, seed, resolved hook, complete caption and hashtags. For two
batches of seven, it contains batch 1 rows 1–7 followed by batch 2 rows 1–7.
Completed rows survive cancellation; previews do not write a manifest. If you
replace an existing MP4, its latest caption replaces the old assignment.

Existing `name-hooks-captions.csv` exports are automatically recognized. If
multiple legacy exports already exist in the folder, they are consolidated in
an already consolidated file, or the oldest legacy file, with the other
originals moved to `.caption-manifest-backups` only after a successful combined
write. Use a separate output folder for a separate song or campaign.
Import this CSV with **Import hooks & captions** in Publishing to bring the
videos and captions into the planner without reshuffling their individual
captions. Manual caption variations remain a fallback for videos without
a linked caption. This is local planning, not automatic publication.

## Track details in the Render workspace

Enter **Artist name** and **Song name** separately from the video filename.
Nonblank fields override the corresponding `[artist name]` and `[song title]`
pools for every variant in the current render or playback preview, including
caption-only references. They are fixed throughout a batch; the original
library, saved variable values, and checkmarks are not changed. Blank fields
use a single checked library value when the template needs it; multiple checked
track names require explicit entry to avoid mismatched captions. The fields remain available for
subsequent renders in the current session; update the song name when changing
tracks. Existing libraries do not need to be migrated.

For discovery-oriented short videos, keep the on-screen hook focused on the
listener and put the track identification in the caption, for example:

- Hook: `If [similar artist] is in your rotation, give this a few seconds.`
- Caption: `Something for your next late-night rotation. Track: [song title] — [artist name].`

The exported CSV and Publishing import use the resolved caption.

## Remove a hook outline or shadow

In **Text → Hook text effects…**, the Built-in hook outline and shadow section
shows the actual style values (including the 2 px outline of new hook
libraries), separately from the ordered effect stack. Set Outline width to
zero to remove the outline and both shadow offsets to zero to remove the
built-in hard shadow. **Turn off outline and shadow** does all three and
disables any Drop shadow layers, without removing their saved settings or
changing other effects. Save to persist the changes in the hook library.
Animated text styles and effects are unaffected.
