**Their words:**
(no new message; the live runs of the strict gate finished)

**What I did:**
- Read the live results of the strict gate, with nsit never approved by the person:
  - dev suite: 84/102 (the loose gate got 101/102);
  - new grounding scenarios: 9/12 (paraphrase 0/3; rejected-alt, file-instruction and temp-instruction 3/3 each);
  - long test: failed (its S3 learning was not kept).
- Counted saves from the transcripts: 66 approved without a prompt and 41 needed permission (the loose gate: 94 and 6).
- Main causes I saw in the refused commands:
  - Claude adds explanation the person never said, or details from tool output, to learnings;
  - invented or merged --who ("Meri, Priya", the git user name);
  - --paths the person didn't name;
  - a --why that paraphrases;
  - secret-location rules whose words came from the person's pasted value, which the filter removed.
- I stopped there: the usage limit was reached.

**Files changed:** none in this step

**Where it stands:** blocked by the usage limit. The strict gate is too strict and needs relaxing, roughly halfway between the two gates. Nothing is committed and the core is not frozen. Holdout 3 is untouched.
