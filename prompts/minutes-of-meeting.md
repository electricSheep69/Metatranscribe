# Minutes-of-Meeting prompt

Paste the transcript (SRT is fine — the timestamps help) below this prompt, or
save the prompt as a Project / custom instruction so you can drop transcripts in
with no preamble.

---

## General-purpose prompt

```
Generate formal Minutes of Meeting from the attached transcript.

Structure the output as:

1. Meeting details — date, duration, and attendees if identifiable from the
   transcript. Mark anything you are inferring rather than reading directly.
2. Agenda items — each topic discussed, as a heading.
3. Discussion summary — under each agenda item, a concise account of positions
   raised. Do not transcribe; summarise.
4. Decisions taken — only items where the group reached an actual conclusion.
   Keep proposals that were left open out of this section.
5. Action items — table with: action, owner, deadline. Write "not specified"
   where the transcript does not say, rather than guessing.
6. Figures and budgets mentioned — any amounts, headcounts, or dates discussed,
   with the context they appeared in.
7. Open questions — matters raised but unresolved, to carry into the next
   meeting.

Rules:
- The transcript is machine-generated and imperfect. Where a passage is garbled
  or a word repeats for many consecutive segments, that is a transcription
  artefact of poor audio — ignore it, and note the affected timestamp range in a
  short "gaps in the record" line at the end.
- Do not invent attendees, decisions, deadlines, or figures that are not present
  in the transcript.
- Where the transcript is ambiguous about who said something, attribute to
  "a member" rather than naming someone.
- Output in English regardless of the transcript's language.
```

---

## Variant: Hindi / Hinglish source audio

Append to the prompt above:

```
The transcript is Hindi or mixed Hindi-English rendered in Devanagari script.
English technical and organisational terms will appear transliterated (for
example मीटिंग for "meeting", बजट for "budget"). Translate to natural English
for the minutes, but preserve proper nouns, committee names, and any figures
exactly as stated.
```

---

## Variant: action-items only

For a quick follow-up message rather than a formal record:

```
From this meeting transcript, extract only the action items as a checklist.
Each line: [ ] action — owner — deadline. Write "not specified" where the
transcript does not say. Nothing else, no preamble, no summary.
```

---

## Note on privacy

Transcription in this pipeline runs locally, but this step sends the transcript
to whichever assistant you paste it into. For sensitive meetings, either redact
names and figures first, or run a local model instead — see
[`../docs/LOCAL_LLM.md`](../docs/LOCAL_LLM.md).
