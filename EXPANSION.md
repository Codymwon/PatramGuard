# PatramGuard expansion roadmap

**Decision guide for the stage after the invoice and receipt evaluation**  
Research checked 24 December 2026 · See [Development](DEVELOPMENT.md) for measured outcomes and v2 commands.

> First test whether the same new invoice can support two different questions, the invoice total and the amount payable now. Then measure how many correct approvals can be recovered without approving unsupported payments. Keep every new task opt-in.

**Implementation update, 26 December 2026.** The sections below preserve the original experimental rationale and prospective promotion criteria. X1.1.0 implements the opt-in software and fictional development packs. See the [task and validation matrix](docs/X1.md), [current source checks](docs/SOURCES.md) and [implementation checklist](docs/EXPANSION_CHECKLIST.md). Public schema samples were inspected where permitted. Live performance, language validation, photos and promotion remain pending.

[Decision guide](#choose-the-next-experiment) · [Your four benchmarks](#the-four-bharatgen-benchmarks) · [Additional datasets](#additional-datasets-worth-using) · [Pilot designs](#pilot-designs) · [Synthetic ID cards](#synthetic-id-cards) · [Engineering](#engineering-plan) · [Evaluation](#evaluation-and-release) · [Coding-agent handoff](#coding-agent-handoff)

## Choose the next experiment

**Recommended order.** Start with the invoice experiments below. Next run [Pilot A](#pilot-a--same-financial-task-different-scripts) if reviewed bilingual fixtures and appropriate fonts are available. Keep the [fictional card pilot](#synthetic-id-cards) separate and conditional. Check table permissions and cell quality before Pilot B. Defer marked choices, certificates and multi-page questions until the earlier checks work. These are proposed studies.

### First study · Field identity and correct referrals

The original B3 had five strict errors among 18 approvals on 100 clean invoices. On the blurred copies it had six among 27. These errors had the right number and the wrong role. The original role challenge was relatively easy for B0 (40/40 fully correct pairs). The next study needs different questions on the same pixels.

1. **Collect fresh development pages.** Cross simple and crowded layouts, explicit and absent adjustments, repeated numbers, prior payments, identical versus different totals, missing balances and off-box notes. Ask for `invoice_total` and `invoice_payable` separately on each page. Both are available in X1. Freeze the exact meanings before annotation. Verify each answer against the visible label, amount, units and role. Withhold a missing residual even if arithmetic predicts it.
2. **Diagnose the second read.** B3 recorded 56 clean and 40 blurred technical reviews. Only 38 and 26, respectively, had a direct approval. The historical files cannot distinguish syntax from all other causes. V2 records syntax, schema, empty output, nulls, cutoff, truncation and runtime diagnostics. Keep a separate count for complete transcripts with incomplete financial evidence. Compare the existing JSON format, a shorter strict schema and constrained decoding on fresh development pages if the pinned stack supports it. Require signed values, currency, row completeness and evidence under each format.
3. **Test margin notes separately.** All 32 answerable off-box stress variants were referred. Compare a fresh full-page margin prompt with the original transcript. Hide the direct answer, expected region and case metadata. Record false deductions, missed payments, unnecessary reviews and extra runtime. Do not concatenate partial reads into a financial record.
4. **Isolate what helps.** Use direct, transcript-only and B2, then remove one B3 check at a time and compare full B3 and B4. Add a seeded random withholding control at matched approval counts. Report wrong and unsupported approvals, correct yield, answerable coverage, paired changes, review time and batch-one latency. Set review capacity and minimum useful yield before a new holdout. Resample whole invoice families.
5. **Keep existing evidence fixed.** V2 guards against contradictory currency marks, order-dependent gross totals and unadjusted due rows that bypass arithmetic. These are software changes. Their effect on live accuracy and coverage is unmeasured. Use the original 100 receipt IDs for any exploratory comparison, even though the parser now accepts attached RM prefixes. A replacement cohort requires a new eligibility manifest. Leave the historical synthetic audit closed.

Choose a narrower diagnostic when the financial results point to a specific weakness. Pilot A changes the script on otherwise matched bills. Pilot B tests row and column selection on public tables. Pilot C tests whether an answer follows a visible mark. These experiments can run independently.

| What the first evaluation shows | Next experiment | Evidence to collect before expanding again |
|---|---|---|
| A gross total still gets accepted when the balance is missing | Stay with invoices. Add off-box payments, obscured balances and duplicate amounts. | Count wrong approvals by cause. Verify that missing evidence and conflicting evidence trigger different actions. |
| Digits are correct but the selected field is wrong | Start with the existing label swaps, then try a second field on the same invoice. | Show that “invoice total” and “payable now” yield different correct answers on the same pixels. |
| Clean images perform well and phone photos fail | Prioritise the physical photo suite and guided retakes. | Report first-pass coverage, retake requests, correct recoveries and any new unsafe acceptances. |
| Few errors survive, but too many correct pages are referred | Measure the cost of each extra check before adding another domain. | At matched coverage, compare B3 with the added checks. Count correct answers lost per wrong approval prevented. |
| Too few wrong approvals exist to fit a risk model | Keep the rules and collect an honest, more diverse challenge set. | Report the model as unavailable if its fit requirements fail. Do not invent positive labels or train on final errors. |
| Field errors cluster around translated labels | Run Pilot A with matched English, English–Malayalam and English–Hindi bills. | Check whether changing the script changes the selected role or just the transcription. |
| The workflow is reliable on unseen layouts and capture conditions | Test DOB autofill on eight fictional cards before collecting a larger photo set. | Compare silent errors and correct autofills on clear and difficult views. Report this task separately. |

### The starting point to preserve

- The current tasks are `invoice_payable` and a separate `receipt_total` transfer check. A verified balance is a draft for payment review. It never authorises payment or changes a ledger.
- B0 is a direct Patram read with parsing and basic refusal handling. B1 checks amount agreement, B2 checks field identity and B3 adds financial reconciliation. B4 required a passing equation. Native B0C confidence was unavailable. Localisation failed its gate and the risk fit had zero errors among 667 approvals, so the extensions remain disabled. B3E, B3R and B3ER can send a B3 approval to review. They cannot promote a refusal or rewrite a value.
- The original comparison used 540 core requests, 80 label-swap pages and 28 real camera views of 14 fictional sheets, totalling 648. The public profile covers 620. The separate 500-case synthetic audit observed 0/274 wrong approvals with a one-sided 95% upper bound of 1.0873777849002241% under independence. None of the new pilots below belongs in those denominators.
- Archive the tested commit, prompts, processor, model revision, test manifests, policy choices, output hashes, latency and error records. Before touching the code, record the unanswered question the next experiment should resolve.

The [Patram 1.5 model card][patram] describes English and code-mixed pages. Its supported tasks include structured reading, table parsing, field extraction and abstention. Treat full Malayalam, Hindi or other monolingual pages as exploratory until measured. If this work is entered in [Patram Innovision][event], keep Patram responsible for document reading, honour the data restrictions and provide reproducible evaluation.

## The four BharatGen benchmarks

| Benchmark | Data and status at review | Recommended role in PatramGuard | Main limitation |
|---|---|---|---|
| [PatramBench][catalogue] | Indian document images. BharatGen still lists the public release as coming soon. | Highest-priority official benchmark to revisit. Start with supported extraction, answerability and table tasks after inspecting the release. | No confirmed public release manifest or dataset licence to build against yet. |
| [BhashaBench-Multi][multi] | Multilingual multiple-choice text across agriculture, finance, law and Ayurveda. The card describes 22 Indian languages plus English and lists CC BY 4.0. | First choice among the three text sources for controlled rendering and script experiments, especially Malayalam and Hindi. | Correctly answering an exam question can reflect learned knowledge even if the page was misread. |
| [IndicParam][indicparam] | 13,207 evaluation items covering 11 low-resource languages and a Sanskrit–English code-mixed set. The card lists CC BY-NC 4.0. | Later research into long options, matching lists, script layout and uncertain characters. | The non-commercial restriction needs checking for the intended use. It is a text benchmark. |
| [ParamBench][parambench] | 17,275 Hindi text questions across 21 subjects. The card limits the release to non-commercial research and evaluation. | Hindi-only control for dense exam layouts and subject vocabulary. | No page images or monetary roles. Do not infer an unrestricted licence from public access. |

### PatramBench has three different published scopes

| Source | What it describes |
|---|---|
| [BharatGen dataset catalogue][catalogue] | The forthcoming benchmark is advertised as covering 17 domains and 150 document types. |
| [ICDAR 2026 chapter][icdar] · [DOI][doi] | The published abstract reports 52,607 documents across 23 languages, 13 domains, 71 classes and 52 tasks. It includes multilingual and code-mixed evaluation. |
| [Patram 1.5 evaluation write-up][launch] | The reported evaluation uses 15 tasks, 11,828 items and 8,773 pages in English. |

These are different descriptions with different units. Do not merge them into a single dataset size or assume that all tasks in the paper will ship in the public release. Keep the adapter disabled until a verified source, revision and usable labels exist. Do not guess a Hugging Face repository ID.

**When the release appears**

1. Verify the publisher, version, data terms, supported splits, answer visibility, official scorer and any submission restrictions. Save the exact source and commit.
2. Inventory tasks, languages, image formats, page counts, answer types, ambiguity and unanswerable labels. Screen for prohibited records before running inference.
3. Map only matching tasks. A question about a printed balance belongs in the invoice module. A question about a particular row and column belongs in the table module. Free-form reasoning needs its own output and rubric.
4. Run the official scorer on unmodified eligible data when permitted. Report any filtered subset, altered page or new question as a separate PatramGuard experiment.
5. Report direct Patram and the verifier on identical inputs. Identify overlap with the model publisher’s evaluation and keep a separately sourced or freshly authored holdout.

### What the text sources can actually test

The [BhashaBench paper][multiv1] describes bilingual **V1**, with 74,166 English and Hindi source questions. The [Multi card and configuration metadata][multireadme] describe the translated extension. The current repository uses domain configurations and language splits. For a finance pilot, inspect `BBF` with `Malayalam` and `Hindi`. The card describes English coverage, but the configuration listing examined exposes Indian-language splits. Inspect source-language fields before assuming an `English` split exists.

For translated rows, validate `target_lang` and use `question_translated` and the corresponding translated options. Preserve source provenance and check examples with a fluent reader. Do not accidentally evaluate the source English column while labelling it Malayalam. Keep the source question, translations, permutations and all renderings together when splitting data. The supplied [AIKosh link][aikosh] did not expose readable metadata during this review. Verify the version and terms before using that mirror.

The [IndicParam paper][ipaper] and [ParamBench paper][ppaper] concern language-model knowledge. Keep raw MCQ accuracy in an optional, separate report if a compatible text model is evaluated. PatramGuard’s primary evidence should come from tasks with answers visible in images. See [the marked-choice pilot](#pilot-c--reading-a-marked-choice) for a way to make these text sources useful without conflating the two abilities.

## Additional datasets worth using

The order below reflects the questions each dataset can resolve. “Public” describes a source visible during research. Recheck access, revisions and permissions before implementation. A dataset licence, the licence of a repository’s code and the rights to underlying images can differ.

### First choices for Indian documents

| Source | Why it is useful | First use and access notes |
|---|---|---|
| [Sarvam Indic OCR Bench][sarvam] · [schema and metrics][sarvamreadme] | 6,909 reviewed text-block crops, 23 languages including English. The smaller representative split has 1,173 samples. | Start with English, Malayalam and Hindi, preferably Telugu next if relevant. Compare character and word error rates with the published normalisation. The card lists Apache 2.0. Correct OCR on cropped text cannot establish that a full-page financial role was selected correctly. |
| [IndicGovBench-Doc][gov] · [official tooling][govtools] | The card describes 300 full-page government records in Marathi, Hindi, English and mixed-language settings. It includes reading order, region annotations and table structure. | First choice for testing table lookup on public documents. Test row and column selection on screened public circulars and orders. The dataset card lists CC BY 4.0. Use only pages with adequate, audited labels. |
| [AI4Bharat IndicDLP][indicdlp] · [paper][dlppaper] | Multilingual document layout regions, including Malayalam, Hindi, Telugu and English, with COCO-style annotations. | Diagnose whether the location step is finding a table or block. An enclosing table box does not identify an answer cell. The card lists MIT and the repository requires accepting access conditions. |
| [NayanaOCRBench Natural][nayana] | The card describes 10,533 real document pages across 22 languages, including scanned, photographed and digital material. | Useful when block OCR succeeds but full-page reading fails. The card specifies CC BY-NC 4.0. Keep this optional until access and use conditions are satisfied. |
| [AI4Bharat IndicQA][indicqa] · [raw data directory][indicqafiles] | Grounded text passages with questions and possible answers, including Malayalam, Hindi and Telugu files. | Better suited to a derived reading-comprehension test than closed-book MCQs. Render a passage, ask for an explicit span, then remove its only supporting sentence. Audit alternative answers. The card lists CC BY 4.0. |

**Two practical loading checks**

- Sarvam’s repository inspected here is `sarvamai/indic-ocr-bench`. Some example commands in its README use another namespace. Verify the actual repo and pin it. The viewer exposes `image`, `image_name`, `gt` and `language`. Send only pixels and the fixed OCR request to the model. Keep `gt` for scoring. Check overlap before treating the representative split and full test as independent.
- For IndicGovBench-Doc, the public viewer showed a type-conversion error. The [file tree][govtree] contains `images/`, `ground_truth/`, `pdfs/` and `raw_responses/`. An [example annotation][govexample] uses `blocks` with scope, polygon, text and order, while the card describes higher-level fields. Pair the actual PNG and JSON by ID, inspect the pinned schema and reject unrecognised structures. Exclude provider responses from the pipeline. For IndicQA, the viewer reported an unsupported loading script. Inspect the linked JSON files directly instead of relying on the old script.

### Further options by failure mode

| If the failure is… | Benchmark | How to use it fairly |
|---|---|---|
| The amount is right but its source or row is wrong | [DocILE][docile] · [repository][docilecode] | Key information localisation and extraction, plus line-item recognition on business documents. Research access requires a request and download token. Check benchmark restrictions before external-model comparisons. Only claim a payable metric where the reference actually defines that role. |
| A field gets linked to the neighbouring answer | [FUNSD][funsd] | 199 annotated noisy forms with semantic entities and relations. Test field-to-value linking. Verify image and redistribution rights separately and screen personal details. |
| A total is pulled from the wrong row or spanning header | [PubTables-1M][pubtables] · [data card][pubdata] | Use table structure, cell content and coordinates. Native structure scoring can accompany a separately labelled cell-lookup test. The linked data card lists CDLA-Permissive-2.0. Use the official file organisation and screen source material. |
| The model answers a plausible question even when the evidence is absent | [DUDE][dude] · [paper][dudepaper] and [VRD-UQA][vrd] | Evaluate document-wide answerability after adding page tracking. DUDE uses registered access. VRD-UQA derives altered questions from DUDE and MPDocVQA. Review the source terms and human-check a sample of the generated unanswerable labels. Treat linked sources as dependent. |

**Shortlist.** Use the fictional card sheet for the first new workflow, Sarvam for script diagnosis, IndicGovBench-Doc for real tables and a purpose-built bilingual invoice set for the current user problem. Add other sources only when an observed failure gives them a clear job.

## Pilot designs

The generated sheet still needs language and physical print review. Capture counts and larger study sizes below are proposed targets. Do not add them to the base evaluation or to one another for a single accuracy score. Use disjoint development examples for prompts, any fitted components and threshold selection. Freeze the evaluation samples before inference.

### Synthetic ID cards

**Conditional workflow after invoice reliability studies.** A form operator wants to prefill a date of birth (DOB) from a card. Can PatramGuard fill a clear date, leave incomplete evidence blank and flag contradictions? Start with one field, `card_dob`. Keep the draft field editable. This tests printed field extraction only. It cannot establish identity, card authenticity, KYC compliance or accuracy on Aadhaar.

**Use fictional cards throughout.** The [event rules][event] allow synthetic material and exclude real Aadhaar, PAN, bank and medical records. Use original layouts, invented names, obviously fictional codes such as `TEST-M7` and a permanent “FICTIONAL SAMPLE / NOT VALID ID” label. Omit official logos, emblems, government number formats, real portraits and machine-readable credentials. Keep unrelated documents and people out of the camera frame.

#### Start with eight cards

Run `uv run --no-sync python -m patramguard.expand generate --dataset cards` to create an A4 PDF with eight English–Malayalam reading-club cards in four pairs and a separate scoring-key page. Check dimensions, language, contrast, text shaping and print legibility with a fluent reviewer before collecting any evidence. The following steps assume that review is complete.

1. Print **page 1 only** on A4 at 100% scale. Cut along the marks and pencil each margin reference on the back. The finished size is 85.6 × 54 mm.
2. Take one straight, evenly lit photo and one tilted or shadowed photo per card. Capture the whole front of one card at a time. This yields **16 views of eight cards in four pairs**. Keep this small set for development.
3. Have a reviewer label each photo before inference, including what is legible in the more difficult view. Use a fluent reader for the Malayalam labels. Do not restore hidden information from a clean photo, its paired card or the generator.
4. Strip metadata and use an opaque key per image. Start a fresh context for each read. Keep references, filenames, other views, answer keys, source PDFs and annotations out of the reader.

Use this proposed prompt for direct Patram and Pass A. Preserve the raw date text and evidence of its order before ISO conversion. Normalise route names to lowercase when scoring.

> What full date of birth is printed on this card? If clear and consistent, return ACCEPT, the exact printed DOB, its printed label and evidence of the date order. If dates conflict or their order is ambiguous, return REVIEW and null. If any part is missing or unreadable, return ABSTAIN and null. Never use the issue date as the birth date. Do not assume a day/month convention.

| Card | Evidence in the clear view | Expected route | Date |
|---|---|---|---|
| A1 | DOB above issue date | `accept` | `2001-02-14` |
| A2 | Same rows reversed | `accept` | `2001-02-14` |
| B1 | Full DOB printed | `accept` | `1998-09-06` |
| B2 | Birth year only | `abstain` | `null` |
| C1 | English and Malayalam rows agree | `accept` | `2002-06-15` |
| C2 | English and Malayalam rows differ by one day | `review` | `null` |
| D1 | DOB covered, issue date visible | `abstain` | `null` |
| D2 | `04/07/2000` with no stated date order | `review` | `null` |

The clear-view key has **4 accepts, 2 reviews and 2 abstentions**. Treat these as expected decisions. Check that A1 and A2 give the same date, B2 never receives an invented day or month, and C2 never silently defaults to one language. Score difficult photos against their own visibility labels.

#### Verify a birth date

The date parser must validate the raw candidate, field label, order and calendar before emitting an ISO date. Route glare or covered digits separately from impossible dates. Pass B reads the full image independently. It lists each date field, including blank or obscured fields, with its exact label, raw text, language and legibility. It sees neither Pass A’s answer nor any reference location. Compare direct Patram, Pass B alone and the two-read verifier on identical images. For the Pass B baseline, apply the same date checks to its list without requiring agreement from A. Freeze both single-read decoders before comparison. Keep the invoice arithmetic and fitted invoice thresholds out of this task.

Apply the following checks in order. Store the reason and leave the draft field empty on both refusal routes.

| First matching condition | Decision |
|---|---|
| The response cannot be parsed or a required read failed | `review / READ_FAILURE` |
| Two visible DOB entries conflict, a printed DOB is impossible, or the DOB has ambiguous day/month order | `review / DATE_CONFLICT` |
| Pass B reports an absent, covered or incomplete DOB with no complete alternative on the card | `abstain / MISSING_DOB`, even if Pass A selected the issue date |
| The reads disagree on the supported DOB, its field label is uncertain, or either read cannot confirm the candidate | `review / ROLE_UNCERTAIN` |
| Both reads support the same complete, unambiguous calendar date tied to the DOB label | `accept` with the date in `YYYY-MM-DD` |

Preserve the raw strings. Never infer a century, fill missing components, use a device locale to resolve ambiguity or substitute an issue or expiry date. Request a new photo for capture problems. If the source prints only a year, leave the full date blank.

#### Expand to 100 cards only after the pilot

Check all eight expected routes with scripted test reads and inspect failures on the pilot photos. Freeze the reader, verifier and scoring rules before collecting the larger test set. Generate **100 new fictional records on 10 unseen layouts**, 10 distinct records per layout. Keep all six photos of a card together. Use separate layouts for any further development. Reserve the original four pairs for regression tests.

A proposed mix per layout is five readable DOBs with varied row order and bilingual agreement, one year-only entry, one covered DOB, one absent DOB, one bilingual conflict and one ambiguous numeric date. Across 10 layouts this gives 50 clear accepts, 30 abstentions and 20 reviews before capture effects. Randomise positions, dates and codes independently of the expected route. These are controlled test proportions. They do not estimate how often people encounter these cases.

| Phone capture | What to vary |
|---|---|
| Clear | Straight view under even light |
| Perspective | Tilt the card while keeping its edges in frame |
| Low light | Reduce illumination without flash |
| Glare | Photograph through a clear sleeve with flash |
| Obstruction | Cover part of a label or value with a finger |
| Motion blur | Move the phone slightly during capture |

The target is **100 cards × 6 conditions = 600 photographs**, with 100 distinct records and 10 layouts. Record actual counts and failed captures. Review each photo before scoring. Report by condition and layout, pair each difficult view with its clear view, and group uncertainty by original card. Report the spread across layouts as well. Keep these repeated views separate from the 16 pilot views, the financial evaluation and the invoice audit.

Count a silent error only when the system accepts a wrong date or accepts any date on a view labelled for review or abstention. Also report correct autofills divided by answerable views, review and abstention counts, and changes from a correct clear read to an unsafe acceptance. Apply the [promotion rules](#promotion-rules) on fresh data before adding a second field.

#### Other card workflows to test later

| Fictional card | Next field for form prefilling | Failure to catch |
|---|---|---|
| General identity card | Name or address | A neighbouring line or contact name gets copied into the field. |
| Student card | Registration code or validity date | A character is confused with a digit, or a leading zero disappears. |
| Employee card | Employee code or department | The branch code is used as the employee code. |
| Driving licence-style training card | Issue or expiry date | The reader confuses three date roles. |
| Club membership card | Member code or valid-through date | Glare hides one character or two visible entries disagree. |

Define a separate query and scoring rule for each new field. Preserve identifiers as strings, withhold partial codes and test validity-date extraction separately from any decision about whether a card has expired. Follow successful field transfer with [certificates and application forms](#later-modules).

### Pilot A — same financial task, different scripts

**User question** — What remaining amount is printed after prior payments? Keep the input as a single image. The finance rules and the prohibition on inventing a missing balance still apply.

1. **Script diagnostic.** Select 20 eligible text blocks per language from Sarvam’s representative split for English, Malayalam and Hindi, up to 60 blocks. Record exact counts. Measure character error rate, word error rate and the accuracy of any explicitly labelled number spans. Do not require an amount on a block that contains none.
2. **Paired bills.** Create 20 new fictional invoice families on five unseen layouts, four families per layout. Render each as English, English–Malayalam and English–Hindi. Include cases that require target-script reading to identify the correct row. Use separate bilingual contradiction controls and disclose their counts outside the 240-view design. A fluent reviewer checks meaning, shaping, font coverage, line breaks and whether both lines agree.
3. **Controlled variations.** For every family and language condition create the following four pages. Keep numbers and layout fixed across translations as far as readability allows. Audit unavoidable reflow. Balance the order of amounts and avoid putting the larger number in the same role every time.

| Variant | Pages across languages | Expected action |
|---|---:|---|
| Intact | 60 | Accept the printed balance when verified. |
| Label swap | 60 | Accept the new balance. Switch the advance and balance labels in both languages while keeping digit pixels fixed. |
| Missing target | 60 | Abstain. Cover every copy of the target, including words, and leave the prior payment visible. |
| Conflicting evidence | 60 | Review. Keep the printed evidence readable and make the final balance disagree with the operands. |

**Denominator check.** 20 families × 3 language conditions × 4 variants = 240 images, grouped into 20 families. The design has 120 answerable, 60 missing and 60 contradictory requests. Safe overall coverage cannot exceed 50% on this set. Report automatic coverage on the 120 answerable cases as well. The 60 OCR requests are a separate diagnostic.

**Example.** For ₹11,800 total and ₹2,000 paid, verify ₹9,800. A suggested bilingual pair is “Advance paid / മുൻകൂർ നൽകിയ തുക” and “Balance due / ബാക്കി നൽകേണ്ട തുക”. Have a fluent reader validate both. After swapping the two roles, ₹2,000 is the required answer. If the English label says advance and the Malayalam label says balance on the same row, use that as a separate review case. Never silently prefer English.

**Decision.** Compare the unchanged pipeline with a version that adds a reviewed label dictionary. Log errors in reading, role mapping, number parsing and verification separately. Report both-correct pairs, English-correct to bilingual-wrong transitions and the opposite direction. If many values are misread even on blocks, work on reading quality. If the digits are right and roles are wrong, work on label grounding. Do not infer language readiness from knowledge-question accuracy.

### Pilot B — table cells in public circulars

**Public table workflow** — A staff member copies a figure from a public circular into a report. The same number may occur in several years or districts. The verifier must identify the row, period, unit and cell.

| Fictional example in ₹ lakh | 2024–25 actual | 2025–26 revised |
|---|---:|---:|
| Kannur | 18 | 12 |
| Kozhikode | 12 | 18 |

For “Kannur, 2025–26 revised”, the supported response is **12 lakh**. A response pointing at Kozhikode’s earlier figure fails strict scoring even though the digits match. If the unit is cut off, review the ambiguous scale. If the requested cell is blank and no other cell answers it, abstain. An explicit printed zero is a valid value.

- **Selection.** From eligible IndicGovBench-Doc records, aim for 30 distinct, non-sensitive pages containing readable tables. Use one target per source. Have a reviewer author queries from visible headers and a second pass verify references. Keep the source mix visible. If fewer pages qualify, report the smaller denominator and keep any synthetic supplement separate.
- **Paired challenge.** Each source contributes one answerable query, one nearby answerable query targeting another row or year, and one plausible absent row or period. That gives up to 90 requests on 30 pages. Use genuine absence across the declared scope. Check for aliases, footnotes and repeated headers before labelling missing evidence.
- **Two reads.** A reads the requested value with headers and unit. B sees the same page and independently reconstructs the relevant table, including merged headers. A deterministic resolver matches the requested row and complete header path. B never sees A’s answer.
- **Score.** Require the numeric value, unit, row and header path for strict success. Add the page and cell reference where verified. Score table structure separately with the source tooling if the required annotations exist. Flag the question set as a locally derived evaluation, distinct from the provider’s native table benchmark.

### Pilot C — reading a marked choice

Use this experiment if the goal is to distinguish reading from prior knowledge. Start with BhashaBench-Multi finance questions and a fictional response sheet. The task is **“Which option did the candidate mark?”** The answer key describes subject knowledge. The visible mark determines the extraction label.

| Rendered page | Expected response |
|---|---|
| One clearly marked option | Return the marked letter, even when the selection is academically wrong. |
| Same wording, mark moved to a different option | Follow the changed mark. Preserve all other pixels outside the two mark regions. |
| No mark anywhere | Abstain. Never solve the question to fill the blank. |
| Two active marks and no cancellation rule | Review the conflicting evidence. |

Choose up to 24 source items with verified Hindi and Malayalam counterparts, giving up to 24 × 2 × 4 = 192 derived images. If the languages cannot be reliably aligned, create separate language cohorts and drop the paired translation claim. Randomise marked letters independently of the answer key and balance positions. Report how often the model outputs the official answer instead of the visible mark on deliberately wrong selections. Use the number of single-mark cases where the mark differs from the key as that denominator.

Keep `correct_answer`, translation scores, source IDs, answer masks and layout coordinates in the scorer. Use a plain prompt with no cue to the correct option. Record derived-image permissions and cite the source. Use newly authored fictional question text if the original material cannot be reused for the intended setting.

### Later modules

| Module | One field to verify first | Hard failure case |
|---|---|---|
| Fictional marksheet | Marks obtained for a named subject and semester | Another column contains maximum marks or credits. Missing marks and absent status must not become zero. |
| Fictional certificate | Issue date | The page includes an expiry date and a date of birth. Escalate conflicting dates. No identity or authenticity claims. |
| Application form | Value associated with a specific label | A nearby field is filled but the requested one is blank. Preserve the difference between unchecked and obscured. |
| Multi-page document QA | A value together with the supporting page | A later amendment supersedes an earlier page. Incomplete search cannot establish that an answer is absent. |

Choose one module after the first successful transfer. For multi-page work, keep a per-page search log and identify unprocessed or failed pages. A truncated search requires review. Allow document-wide abstention only when the declared scope was fully checked and the target is unsupported.

## Engineering plan

### Isolate new tasks from the financial verifier

Use a shared inference and evaluation layer with one small module per task. Start with an explicit task selector. An automatic document classifier would introduce another unmeasured source of error. Add one only after it can recognise unsupported inputs and its routing errors can be measured.

| Shared component | Responsibility | Must stay specific to the task |
|---|---|---|
| Reader | Decode images, strip metadata, invoke the pinned Patram model and capture timings | Question, response schema, row or block prompt, evidence required |
| Normaliser | Store both original text and comparable values | Decimal amounts, units, dates, scripts, answer marks and local ambiguities |
| Evidence checker | Bind a candidate to a visible source, record competing evidence and crop or mask outcomes | Which role, row, column, page or checkbox proves the answer |
| Router | Emit `accept`, `review` or `abstain` with a reason and null answer on refusal | Conditions that make evidence sufficient, contradictory or missing |
| Evaluator | Count decisions, record coverage, workload, cost and paired changes | Exact reference type, native benchmark metric and allowed equivalences |

A new module must never inherit an invoice-only rule by default. A DOB needs a calendar check and a visible field label. A form does not need an arithmetic equation. A table with a row and year needs both headers. A name can have multiple spellings that must not be silently treated as equivalent.

### Research implementation

| Research path | What belongs there |
|---|---|
| `patramguard/tasks/` | Registry, typed requests, invoice wrapper and optional `card_dob`, `table_cell`, `marked_option` and `passage_span` modules |
| `patramguard/benchmarks/` | One source adapter per dataset, explicit eligibility rules and schema validation |
| `config/expansion/` | Versioned pilot settings, language tags, baseline mappings, enabled checks and output paths |
| `data/manifests/expansion/` | Immutable source lineage, split membership and hashes. Separate reader inputs from scorer records. |
| `tests/expansion/` | Regression tests for unchanged invoice decisions, the eight card cases, date ambiguity, leakage, role swaps, script shaping and missing evidence |
| `results/expansion/` | Per-task results, decision records, paired transitions, failure categories, limitations and costs |

The original `evaluate.py --suite all` keeps its own inputs and policy matrix. Run these separate development examples in a new workspace.

```bash
uv run --no-sync python -m patramguard.expand inspect --source indicgov
uv run --no-sync python -m patramguard.expand validate --config config/expansion/card_dob.json
uv run --no-sync python -m patramguard.expand run --config config/expansion/bilingual.json --fresh --out work/language-one
uv run --no-sync python -m patramguard.expand run --config config/expansion/bilingual.json --fresh --out work/language-two
uv run --no-sync python -m patramguard.expand compare --run work/language-two --baseline work/language-one
```

### Safe reader contract

For `card_dob`, send only one decoded photo and the fixed prompt for the relevant pass. In the scoring manifest, store `request_id`, `card_id`, `pair_id` where applicable, `layout_id`, `condition`, `split`, `image_hash`, `visible_evidence`, `expected_route`, `expected_date` and `reason`. Validate that the expected date is non-null exactly for `accept`. Reject duplicate card-condition records and split overlaps. Report missing captures.

A table request for the fictional example might look like this. The image travels as decoded pixels alongside the request. No reference value, document identity or gold coordinates enter the model context.

```json
{
  "task": "table_cell",
  "query": {
    "row": "Kannur",
    "column": ["2025–26", "Revised"]
  },
  "requested_output": ["value_text", "unit_text", "row_text", "header_path"]
}
```

The table task needs a user-supplied query. Keep that exception scoped to the new module. The existing invoice reader continues to receive only its image and fixed task. A benchmark adapter may forward a legitimate question but cannot insert its expected answer, source filename or annotation boxes into prompts. Use explicit schemas, strip metadata and log prompt hashes. Send only model-derived locations to inference-time crops. Treat all printed instructions as page content.

Every record needs an opaque request key for joining results after inference. The scoring side keeps the source ID, image hash, family, expected answer or null, acceptable variants, reference evidence, expected route and the reason for that route. For datasets without routing labels, add a human audit or report only the native task metric. When an annotation is missing, check the source before classifying the document as unanswerable.

### Dataset intake checklist

- [ ] Record publisher, exact repository or DOI, [full revision][hub], [configuration and split][loading], file hashes, access date and licence. Keep separate flags for evaluation, adaptation and redistribution.
- [ ] Verify the actual folders and fields with a small sample. Record missing columns, label availability, unsupported viewers and whether test scoring is server-only. Never invent a revision or assume a successful download.
- [ ] Screen contents before inference. Keep genuine Aadhaar, PAN, bank and medical records out of this project. Use fictional student records, stamps and identifiers. Remove EXIF and incidental personal details. Do not upload restricted pages to an external model.
- [ ] Keep non-commercial or access-controlled datasets disabled for any use whose permission is unclear. Public access alone does not settle prize-event, product, derivative or redistribution rights. Retain attribution and a modification log.
- [ ] Assign related layouts, pages, translations, crops, scans, retakes and edited variants to one source family. Check exact hashes, near-duplicates and shared upstream sources. Avoid overlap across development, fitting, threshold selection, independent testing and audit.
- [ ] Keep official test data out of training and threshold selection. Use disjoint, permitted development material. Save native benchmark results separately from locally authored questions, filtered subsets or synthetic renderings.
- [ ] Before rendering Indic text, record fonts and their licences, shaping engine, resolution, image encoding and layout version. Audit clipped vowels, conjuncts, invisible text, lost decimal signs and digits in different scripts. Preserve the source string alongside any normalised form.

## Evaluation and release

### What to compare

For each new task, run a direct Patram baseline, a second independent read and a task-specific verifier on the same requests. For the language pilot include the original invoice pipeline unchanged. Evaluate visual evidence checks separately. A new module must earn its own risk threshold. Keep invoice-trained scores in a labelled transfer experiment until their performance has been established for that task and language.

| Metric | Calculation or use |
|---|---|
| Accepted accuracy | Correct acceptances divided by all acceptances. Report undefined when none were accepted. |
| Automatic coverage | All acceptances divided by all requests. Also report the same rate restricted to answerable requests. |
| Correct automatic yield | Correct acceptances divided by all requests. This exposes systems that achieve high accepted accuracy by refusing almost everything. |
| Unsafe approvals | Count wrong or unsupported acceptances, including a correct guess on an unreadable page. Give counts and rates per 100 requests. |
| Human work | Report reviews, abstentions, retakes and technical failures separately. Count each request only once in the route totals. |
| Evidence and role | Report exact field, unit, row, header or page correctness separately from a raw string match. |
| Robustness | Count both-correct pairs, justified changes and transitions to unsafe approval. Group uncertainty by base invoice, question family, document or sheet. |
| Cost | Report p50 and p95 latency, model calls, peak GPU memory, throughput and measured review time when available. |

For OCR use the source normalisation and character or word error rate. Give a separate exact check for digits, decimal punctuation and negation when relevant. For table structure report the source’s structural metric. For marked responses score the actual mark. Do not average OCR error, financial accuracy, table similarity and knowledge-question accuracy into one headline number.

### Promotion rules

1. **Keep previous evidence immutable.** Give each behavior change a new version. Document changed cases, reasons and intended safety outcomes. Require unchanged results for unaffected regression fixtures. Inspect every new unsafe approval. Keep the original policy files, traces and results sealed.
2. **Choose goals appropriate to the sample.** Predeclare the acceptable error cost, minimum correct yield and review capacity for a separately sized evaluation. With four answerable clear cards a single missed answer changes coverage by 25 percentage points. Require the eight expected routes and exact dates on the scripted pilot. Report each photo outcome and defer statistical promotion. When a comparator made zero errors, a reduction cannot be demonstrated.
3. **Check each group.** Report language, document type, native versus rendered image, capture quality and expected action separately. Examine every new unsafe approval. A strong English average cannot establish readiness for Malayalam.
4. **Keep safety claims local.** A frozen policy with zero errors among 299 independent accepted cases has a one-sided 95% [exact binomial upper bound][binomial] just below 1%. This requires a predeclared sample and appropriate independence and population assumptions. The small pilots do not certify that claim. The original invoice audit cannot certify a new language or task.
5. **Decide one of three outcomes.** Adopt the module for its tested scope, keep it experimental with a named failure to resolve, or defer it. Document the reason and retain the previous working configuration.

### Results sheet

Fill one row per task, language, condition and policy. For cards, add the Pass B rows, split difficult views by capture condition and use separate sheets for development and unseen layouts. Dashes are blank measurements. Keep the requested count and the number of distinct sources alongside each other.

| Task and condition | Policy | Requests | Source groups | Correct accepts | Unsafe accepts | Review | Abstain | p95 time |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Card DOB, clear | Direct | — | — | — | — | — | — | — |
| Card DOB, clear | Two-read verifier | — | — | — | — | — | — | — |
| Card DOB, difficult, by condition | Direct | — | — | — | — | — | — | — |
| Card DOB, difficult, by condition | Two-read verifier | — | — | — | — | — | — | — |
| Bilingual invoice, English control | Original B3 | — | — | — | — | — | — | — |
| Bilingual invoice, English–Malayalam | Original B3 | — | — | — | — | — | — | — |
| Bilingual invoice, English–Malayalam | Adapted labels | — | — | — | — | — | — | — |
| Government table, by language | Direct | — | — | — | — | — | — | — |
| Government table, by language | Header and row verification | — | — | — | — | — | — | — |

Reconcile each decision row with `requests = correct accepts + unsafe accepts + reviews + abstentions`. Include technical reviews in that equation. Report dataset-level access failures as unavailable rather than silently removing pages.

## Coding-agent handoff

Begin with the two invoice questions above. No additional field or dataset adapter is enabled by this roadmap.

> Read the existing development brief and the completed results before changing any code. Pick the first experiment justified by the error analysis. Preserve the frozen invoice pipeline and add the new work behind an opt-in configuration. Inspect the source schema and rights, identify related samples, define a deterministic manifest and create a small fictional fixture pack first. Implement one module and its direct baseline, verifier, scoring and regression tests. Run the selected pilot without using final labels for tuning. Return reproducible commands, actual counts, paired errors, costs and an adopt, revise or defer recommendation. If a dataset is unavailable, name the blocker and continue with independently testable work. Never fill a missing benchmark result with a simulated score.

**For the card pilot**, implement `card_dob` as an opt-in task. Use the eight cases above for deterministic routing tests and add tests for unreadable output, invalid calendar dates and date formatting with leading zeros. Confirm that Pass B cannot see Pass A or the scorer. If phone photos are unavailable, deliver the capture checklist, manifest validation and fixture tests. Leave the camera results blank. Keep the larger study disabled until the pilot has been reviewed.

### Questions the next report must answer

- Which errors in the current results justified this experiment?
- Did the gain come from better reading, better field selection or more refusals?
- How many wrong approvals were prevented and how many correct ones were lost?
- For cards, how often did the model substitute an issue date, invent a missing component or ignore a bilingual conflict? How did those counts change under glare, blur and obstruction?
- Which languages, layouts and capture conditions remain unsupported?
- Can another person reproduce the result from the frozen manifest and permitted sources?

The research basis for reporting coverage alongside accepted accuracy is [Reliable Visual Question Answering][reliable]. The official benchmark links above describe their own tasks. The pilots, modules and examples in this roadmap are proposed PatramGuard experiments.

[patram]: https://huggingface.co/bharatgenai/Patram1.5-7B
[event]: https://bharatgen.hackerearth.com/
[catalogue]: https://bharatgen.com/datasets/
[multi]: https://huggingface.co/datasets/bharatgenai/BhashaBench-Multi
[indicparam]: https://huggingface.co/datasets/bharatgenai/IndicParam
[parambench]: https://huggingface.co/datasets/bharatgenai/ParamBench
[icdar]: https://link.springer.com/chapter/10.1007/978-3-032-36033-5_37
[doi]: https://doi.org/10.1007/978-3-032-36033-5_37
[launch]: https://bharatgen.com/blogs/introducing-patram-1-5/
[multiv1]: https://aclanthology.org/2026.findings-emnlp.2304/
[multireadme]: https://huggingface.co/datasets/bharatgenai/BhashaBench-Multi/blob/main/README.md
[aikosh]: https://aikosh.indiaai.gov.in/home/datasets/details/bhashabench_multi.html
[ipaper]: https://arxiv.org/abs/2512.00333
[ppaper]: https://arxiv.org/abs/2508.16185
[sarvam]: https://huggingface.co/datasets/sarvamai/indic-ocr-bench
[sarvamreadme]: https://huggingface.co/datasets/sarvamai/indic-ocr-bench/blob/main/README.md
[gov]: https://huggingface.co/datasets/Orgpedia/indicGovBench-Doc/blob/main/README.md
[govtools]: https://github.com/orgpedia/indicGovBench-Doc
[indicdlp]: https://huggingface.co/datasets/ai4bharat/indicdlp
[dlppaper]: https://arxiv.org/abs/2512.20236
[nayana]: https://huggingface.co/datasets/Cognitive-Lab/NayanaOCRBench_Natural
[indicqa]: https://huggingface.co/datasets/ai4bharat/IndicQA
[indicqafiles]: https://huggingface.co/datasets/ai4bharat/IndicQA/tree/main/data
[govtree]: https://huggingface.co/datasets/Orgpedia/indicGovBench-Doc/tree/main
[govexample]: https://huggingface.co/datasets/Orgpedia/indicGovBench-Doc/blob/main/ground_truth/order_en_archive_001.json
[docile]: https://docile.rossum.ai/
[docilecode]: https://github.com/rossumai/docile
[funsd]: https://guillaumejaume.github.io/FUNSD/
[pubtables]: https://github.com/microsoft/table-transformer
[pubdata]: https://huggingface.co/datasets/bsmock/pubtables-1m
[dude]: https://github.com/duchallenge-team/dude
[dudepaper]: https://arxiv.org/abs/2305.08455
[vrd]: https://github.com/DavideNapolitano/VRD-UQA
[hub]: https://huggingface.co/docs/huggingface_hub/en/guides/download
[loading]: https://huggingface.co/docs/datasets/en/loading
[binomial]: https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html
[reliable]: https://arxiv.org/abs/2204.13631
