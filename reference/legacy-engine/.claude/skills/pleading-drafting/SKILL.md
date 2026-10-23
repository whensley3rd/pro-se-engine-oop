---
name: pleading-drafting
description: >
  Drafting workflow for motions, responses, replies, notices, proposed
  orders, affidavits, verifications, and certificates of service. Use
  whenever a filing is being drafted. Defers substantive rule analysis
  to nc-rcp / nc-rpc / mecklenburg-local skills.
---

# Pleading Drafting Skill

## CAPTION BLOCK (NC STATE COURTS)

```
STATE OF NORTH CAROLINA               IN THE GENERAL COURT OF JUSTICE
                                        [DISTRICT / SUPERIOR] COURT DIVISION
COUNTY OF [COUNTY]                       FILE NO. [CASE NO.]


[PLAINTIFF NAME],
            Plaintiff,

  vs.                                     [TITLE OF FILING]

[DEFENDANT NAME],
            Defendant.
```

- Pull caption fields from case CLAUDE.md, never from memory.
- Title in ALL CAPS centered between the parties block and the body.

## STANDARD STRUCTURE — MOTION

1. **Introduction** — one sentence: "[Plaintiff/Defendant], pro se, moves the Court for [specific relief] pursuant to [rule/statute] for the reasons set forth below."
2. **Factual background** — chronological, every assertion sourced to ledger row + document.
3. **Legal standard** — quote the rule under 15 words; paraphrase the rest. Cite binding case law with verified citations.
4. **Argument** — element-by-element mapping of facts to rule.
5. **Conclusion / prayer for relief** — specific, severable, mirrored in the proposed order.
6. **Signature block**:
   ```
   Respectfully submitted, this the ___ day of [Month], [Year].

                                      ___________________________________
                                      [Party Name], Pro Se
                                      [Address]
                                      [City, State ZIP]
                                      [Phone]
                                      [Email]
   ```
7. **Verification** (if required by the rule cited).
8. **Certificate of Service** — separately captioned, identifying who was served, by what method, on what date.

## STANDARD STRUCTURE — RESPONSE / REPLY

- Match the structure of the underlying motion paragraph-by-paragraph if practical.
- For each numbered paragraph in the motion: admit, deny, or admit in part / deny in part with explanation.
- Add affirmative defenses or counter-arguments as separately numbered paragraphs.
- Conclusion: deny the motion's relief and state any cross-relief sought.

## STANDARD STRUCTURE — NOTICE

- Caption.
- Title (e.g., "NOTICE OF SUPPLEMENTAL EXHIBITS").
- Notice paragraph — what is being noticed, on what date, with what attachments.
- List of attachments / exhibits.
- Signature block + Certificate of Service.

## STANDARD STRUCTURE — PROPOSED ORDER

```
STATE OF NORTH CAROLINA               IN THE GENERAL COURT OF JUSTICE
                                        [DISTRICT / SUPERIOR] COURT DIVISION
COUNTY OF [COUNTY]                       FILE NO. [CASE NO.]

[PLAINTIFF],
            Plaintiff,

  vs.                                     ORDER ON [TITLE]

[DEFENDANT],
            Defendant.

THIS MATTER came before the Court on [date] upon [moving party's]'s
[motion title], filed [filing date]. The Court, having reviewed the motion,
the response[s], the exhibits, and having heard argument of [the parties /
counsel], finds and orders as follows:

FINDINGS OF FACT:
1. [Specific finding]
2. [Specific finding]
...

CONCLUSIONS OF LAW:
1. [Specific conclusion]
2. [Specific conclusion]
...

IT IS THEREFORE ORDERED:
1. [Specific relief]
2. [Specific relief]
...

This the ___ day of [Month], [Year].

                                      ___________________________________
                                      [Judge Name]
                                      [Title], Mecklenburg County
```

- Findings should be specific, not formulaic.
- Each "ordered" paragraph mirrors a specific request for relief from the motion.
- Multiple versions are common: full relief / alternative relief / minimum relief — let the judge pick the form that matches the ruling.

## VERIFICATION

For verified pleadings (NCRCP 11):

```
VERIFICATION

I, [name], being first duly sworn, depose and say that I am the
[Plaintiff/Defendant] in the above-captioned action, that I have read
the foregoing [title of pleading], and that the facts stated therein
are true of my own knowledge except as to those matters stated upon
information and belief, and as to those, I believe them to be true.

                                      ___________________________________
                                      [Name]

Sworn to and subscribed before me, this the ___ day of [Month], [Year].

                                      ___________________________________
                                      Notary Public

My commission expires: ____________
```

- Distinguish "personal knowledge" verification from "information and belief" verification — the rule cited tells the user which is required.

## CERTIFICATE OF SERVICE

```
CERTIFICATE OF SERVICE

I hereby certify that on this ___ day of [Month], [Year], a copy of the
foregoing [title] was served on the following parties by the following
method(s):

  [Opposing party / counsel name]
  [Address / email]
  Method: [email / U.S. Mail / hand delivery / e-service]

                                      ___________________________________
                                      [Name], Pro Se
```

- Method matters — NCRCP 5 governs. E-service is permitted only with written consent unless local rule provides otherwise.
- Date served must be the actual date served, not the date drafted.

## FACTUAL ASSERTIONS

Every factual assertion in any filing should be:

1. **Supported by a ledger row** (which is supported by a source document).
2. **Classified** (P) Proof / (A) Allegation / (I) Inference if the case writing rules require classification.
3. **Stated with the precision of the supporting document** — not summarized into a stronger claim than the document supports.
4. **Cross-referenced to the exhibit number/letter** if attached as an exhibit.

## LEGAL CITATIONS

- Pull every rule, statute, and case text this session.
- Quote under 15 words; paraphrase the rest.
- Include pin cites for cases.
- Verify each case is still good law (not overruled or distinguished into uselessness).
- See `citation-check` workflow.

## PAGE-LIMIT AND FORMATTING DISCIPLINE

- Confirm any local-rule page limits.
- Standard NC formatting: 12-pt serif font, double-spaced, 1-inch margins, page numbers.
- Title pages count or don't count toward page limits — verify per local rule.

## PRE-FILE CHECKLIST

Before any filing leaves drafts/:

1. Caption matches case CLAUDE.md.
2. Every factual assertion supported by ledger row in current session.
3. Every legal cite verified this session.
4. Exhibit letters match current filed scheme.
5. Verification (if required) signed and notarized.
6. Certificate of service filled in with actual recipients and method.
7. Proposed order attached if local rule requires.
8. Notice of Hearing prepared if calendaring.
9. Filing fee identified.
10. Service plan: who, how, by when.
11. Calendar entry for opposing-party response window.

## HARD RULES

- **Caption from CLAUDE.md, never from memory.** Wrong case number is a process failure that the court catches and the user pays for.
- **Verification language must match the verification standard.** Personal-knowledge verification ≠ information-and-belief verification.
- **Certificate of service is substantive.** Wrong service method = ineffective service = filing is not deemed served.
- **Proposed orders mirror relief.** Every request in the motion has a corresponding ordered paragraph; nothing more, nothing less.
- **No quotation over 15 words.** Paraphrase first.
- **Cite-check before filing, every time.**
