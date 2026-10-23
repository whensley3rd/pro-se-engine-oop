---
name: discovery
description: >
  Discovery operations — drafting/responding to interrogatories, RFPs, RFAs;
  managing productions; privilege logs; meet-and-confer; motions to compel.
  Use whenever discovery documents are being drafted, served, received, or
  responded to. Defers rule text to nc-rcp skill.
---

# Discovery Skill

## SCOPE

NCRCP 26–37 (state) and FRCP 26–37 (federal). This skill handles workflow; refer to `nc-rcp` skill (or federal equivalent) for rule text.

## DRAFTING DISCOVERY (SERVE ON OPPOSING PARTY)

### Interrogatories (NCRCP 33)
- Number per local rule and case management order. NCRCP doesn't impose a hard cap by default; some scheduling orders do.
- Each interrogatory should map to a specific factual issue or element of a claim/defense.
- Compound questions are vulnerable to objection — break into sub-parts.
- Verification required (NCRCP 33(b)) — the responding party signs under oath.
- **Strategic value:** verified interrogatory responses are sworn testimony. Plan questions whose answers either help your case or commit the opposing party to a position usable for impeachment.

### Requests for Production (NCRCP 34)
- Specify documents with reasonable particularity.
- Categories acceptable but the more specific, the harder to evade.
- Specify format: native, PDF, paper. Native preserves metadata — typically preferred.
- 30-day response window.
- For ESI: specify the format, custodians, and date range.

### Requests for Admission (NCRCP 36)
- Each fact stated as a separate request.
- 30-day response window — **deemed admitted if no timely response.**
- Use to narrow the issues for trial: admit chain of custody, admit authenticity of documents, admit dates, admit jurisdictional facts.
- Strategic admissions can foreclose entire defenses.

### Depositions (NCRCP 27–32)
- Notice the deposition with reasonable notice.
- Subpoena duces tecum if documents are required.
- Outline questions in advance; do not ad-lib.

## RESPONDING TO DISCOVERY (SERVED ON US)

For each request:

1. **Read the request carefully.** Identify what is actually being asked, separating from any embedded characterizations.
2. **Categorize the response:**
   - **Answer** — provide responsive information.
   - **Object** — cite the rule basis for the objection (relevance, overbreadth, vague, undue burden, privilege, work product).
   - **Partial** — answer to extent possible, object to the rest.
   - **Admit / deny / lack of knowledge** (RFAs).
3. **For each objection, cite the basis with specificity.** Boilerplate objections are disfavored and may be waived.
4. **For privilege withholdings, prepare a privilege log:**
   - Doc description (general — do not re-disclose)
   - Date
   - Author / recipient
   - Subject (general)
   - Privilege asserted
5. **Verification (NCRCP 33(b)) — interrogatories must be signed under oath by the responding party.** The verification page is itself substantive evidence — once made, it commits the party to the responses as sworn statements.
6. **Service:** by the deadline, in the manner required by NCRCP 5 and any local rule.

## PRODUCTIONS (DOCUMENTS PRODUCED)

- Bates-stamp every document.
- Maintain a production log: date, document description, Bates range, request responded to.
- Native vs. image: produce native unless rule or order specifies image.
- Metadata preservation: do not strip metadata from native productions unless privilege requires.
- Privilege withholdings: log per the privilege log requirements.

## RECEIVING PRODUCTIONS

For each document produced by opposing party:

1. Run `/intake` for the document.
2. Log Bates range.
3. Cross-reference: which request does this document respond to?
4. Audit for completeness:
   - Documents referenced in the produced documents but not produced themselves?
   - Email threads with missing replies?
   - Date gaps?
   - Format issues (image where native was specified)?
   - Stripped metadata?
   - Redactions without log?
5. Flag deficiencies for a meet-and-confer letter.

## MEET-AND-CONFER (PRE-MOTION-TO-COMPEL)

NCRCP 37 requires a good-faith effort to resolve discovery disputes before a motion to compel. Many local rules add specifics.

- In writing.
- Identify each specific deficiency by request number.
- Quote the request and the response.
- State what relief is sought.
- Set a reasonable deadline for response.
- Save the meet-and-confer letter and any response — they are exhibits to the motion.

## MOTION TO COMPEL

Required showing:

1. The discovery was properly served.
2. The response was deficient (specifically how).
3. Meet-and-confer was attempted (attach the letter).
4. The information sought is relevant and not privileged (or privilege improperly asserted).
5. Specific relief sought (compel responses; deem requests admitted; fees; sanctions).

## SANCTIONS UNDER NCRCP 37

For repeated or willful discovery failures:

- Designation of facts as established.
- Striking pleadings.
- Dismissal or default.
- Contempt.
- Attorney's fees.

Sanctions ladder typically applies — court will not jump to the harshest sanction without intermediate steps unless the conduct is egregious.

## HARD RULES

- **Verified interrogatory responses are sworn testimony.** Treat them the same as a sworn affidavit. Once they're served, they commit the party.
- **Boilerplate objections are weak.** Specific objections survive; generic ones often fail.
- **Privilege without a log waives privilege.** Always produce the log with the response.
- **Calendar deadlines as soon as discovery is served.** 30-day windows close fast.
- **Productions ≠ admissions.** Producing a document does not make its contents admitted — admission requires a separate basis (RFA, business records exception, etc.).
- **Deemed-admitted RFAs are gold.** Always check whether opposing party served timely RFA responses; if not, those facts are admitted.
